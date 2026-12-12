"""What a find costs delivered to Latvia, including customs from outside the EU.

``shortlist.landed_cost`` adds delivery to the shelf price. Inside the EU that is the
whole story: there is no customs, and the shop charges the VAT. From the UK, the US,
Switzerland or China it is not. Since 2026 every non-EU parcel owes Latvian VAT, a duty
and an EU handling fee, and which duty applies turns on conditions that are easy to drop:

* the €3 flat duty per tariff line applies **only** to a consignment worth ≤ €150, sent
  via IOSS or by post, and imported from 1 Jul 2026 until 1 Jul 2028;
* above €150, and for a courier parcel outside IOSS, the normal tariff applies (footwear
  8% leather to 16.9% textile sports shoes; apparel rates are not recorded);
* a €2 EU handling fee per declaration line applies from 1 Nov 2026;
* 21% Latvian VAT applies to goods + transport + duty + fees;
* a courier's clearance fee is unknown unless the carrier states it.

So a quote returns its parts, the assumptions it used and what it could not know. An
unknown import route is answered with "unknown", never with the cheaper of two guesses,
because the gap between €3 and 16.9% of the parcel can be the whole decision.

Pure: the rules arrive as data (``data/market/customs.yaml`` by default) and the import
date is an argument, so a quote is reproducible. The boots shortlist and the private
wardrobe runs both call :func:`quote`.
"""

from __future__ import annotations

import functools
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .marketdata import (
    UNKNOWN,
    Provenance,
    amount,
    is_amount,
    load_yaml,
    parse_day,
    provenance,
    provenance_problems,
    stale_entries,
)

logger = logging.getLogger(__name__)

CUSTOMS_FILE = "customs.yaml"
MAX_AGE_DAYS = 183  # laws change in any year; re-check customs facts at least twice a year

ZONES = ("EU", "non-EU", UNKNOWN)
ROUTES = ("ioss", "postal", "courier", "ddp", UNKNOWN)
_RULES = ("vat", "low_value", "duty_relief", "flat_duty", "handling_fee", "clearance_fee")


@dataclass(frozen=True)
class CustomsRules:
    """The amounts, dates and rates from ``customs.yaml``; the conditions live in :func:`quote`."""

    vat_rate: float
    low_value_max: float
    relief_until: date
    flat_duty: float
    flat_duty_routes: frozenset[str]
    flat_duty_from: date
    flat_duty_until: date
    handling_fee: float
    handling_fee_from: date
    duty_rates: dict[str, float | None]
    sources: dict[str, Provenance] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict) -> CustomsRules:
        problems = validate(data)
        if problems:
            raise ValueError("customs rules are invalid:\n  " + "\n  ".join(problems))
        rules = data["rules"]
        rates = data.get("duty_rates") or {}
        sources = {name: provenance(rules[name]) for name in _RULES}
        sources.update({f"duty:{k}": provenance(v) for k, v in rates.items()})
        return cls(
            vat_rate=float(rules["vat"]["rate"]),
            low_value_max=float(rules["low_value"]["max_value"]),
            relief_until=_day(rules["duty_relief"]["until"]),
            flat_duty=float(rules["flat_duty"]["amount"]),
            flat_duty_routes=frozenset(str(r).lower() for r in rules["flat_duty"]["routes"]),
            flat_duty_from=_day(rules["flat_duty"]["from"]),
            flat_duty_until=_day(rules["flat_duty"]["until"]),
            handling_fee=float(rules["handling_fee"]["amount"]),
            handling_fee_from=_day(rules["handling_fee"]["from"]),
            duty_rates={str(k): amount(v.get("rate")) for k, v in rates.items()},
            sources=sources,
        )


def _says(day: date) -> str:
    """A date as a reader writes it, e.g. "1 Jul 2026". Built by hand: strftime's
    no-padding day flag is glibc-only and fails on Windows."""
    return f"{day.day} {day:%b %Y}"


def _times(count: int) -> str:
    return f" × {count}" if count != 1 else ""


def _day(value: object) -> date:
    day = parse_day(value)
    if day is None:  # pragma: no cover - guarded by validate
        raise ValueError(f"not a date: {value!r}")
    return day


def validate(data: dict, today: date | None = None) -> list[str]:
    """Everything wrong with a customs file: missing rules, values, sources or dates."""
    problems: list[str] = []
    rules = data.get("rules")
    if not isinstance(rules, dict):
        return ["customs: no rules mapping"]
    needs: dict[str, tuple[str, ...]] = {
        "vat": ("rate",),
        "low_value": ("max_value",),
        "duty_relief": ("until",),
        "flat_duty": ("amount", "routes", "from", "until"),
        "handling_fee": ("amount", "from"),
        "clearance_fee": ("amount",),
    }
    for name, keys in needs.items():
        rule = rules.get(name)
        if not isinstance(rule, dict):
            problems.append(f"customs.{name}: missing")
            continue
        problems.extend(provenance_problems(rule, f"customs.{name}", today))
        for key in keys:
            if key not in rule:
                problems.append(f"customs.{name}: no {key}")
            elif key in ("from", "until") and parse_day(rule[key]) is None:
                problems.append(f"customs.{name}.{key}: not a date ({rule[key]!r})")
            elif key in ("rate", "amount", "max_value") and not is_amount(rule[key]):
                problems.append(f"customs.{name}.{key}: not a number or 'unknown'")
        if name in ("vat", "low_value", "flat_duty", "handling_fee"):
            value = rule.get(keys[0])
            if isinstance(value, str):
                problems.append(f"customs.{name}.{keys[0]}: must be known for a quote to work")
        if name == "flat_duty":
            routes = rule.get("routes") or []
            bad = [r for r in routes if str(r).lower() not in ROUTES or r == UNKNOWN]
            if not routes or bad:
                problems.append(f"customs.flat_duty.routes: expected some of {ROUTES[:-1]}")

    rates = data.get("duty_rates")
    if not isinstance(rates, dict) or not rates:
        problems.append("customs: no duty_rates")
    else:
        for name, entry in rates.items():
            where = f"customs.duty_rates.{name}"
            if not isinstance(entry, dict):
                problems.append(f"{where}: expected a mapping")
                continue
            problems.extend(provenance_problems(entry, where, today))
            if "rate" not in entry or not is_amount(entry["rate"]):
                problems.append(f"{where}: rate must be a number or 'unknown'")
    return problems


def stale(data: dict, today: date, max_age_days: int = MAX_AGE_DAYS) -> list[tuple[str, date]]:
    """The rules not re-checked within ``max_age_days``, as ``(where, last_verified)``."""
    entries = {f"customs.rules.{k}": v for k, v in (data.get("rules") or {}).items()}
    entries.update({f"customs.duty_rates.{k}": v for k, v in (data.get("duty_rates") or {}).items()})
    return stale_entries(entries.items(), today, max_age_days)


@functools.lru_cache(maxsize=4)
def load(data_dir: Path | None = None) -> CustomsRules:
    """The shipped customs rules. Raises if the file is unsourced or malformed."""
    return CustomsRules.from_dict(load_yaml(CUSTOMS_FILE, data_dir))


@dataclass(frozen=True)
class ImportTerms:
    """How a parcel reaches Latvia: the facts a quote needs beyond price and delivery.

    ``zone`` and ``route`` default to unknown on purpose. A shop nobody has looked into is
    not "inside the EU" by default; it is unknown, and the quote says so.
    """

    zone: str = UNKNOWN  # "EU" | "non-EU" | "unknown"
    route: str = UNKNOWN  # "ioss" | "postal" | "courier" | "ddp" | "unknown"
    # VAT included in the shown price that a delivery to Latvia does not pay: UK VAT a
    # shop removes on export, or German VAT an EU shop replaces with Latvia's under OSS.
    price_vat: float = 0.0
    goods: str = ""  # duty class in customs.yaml, e.g. "footwear-textile-sport"; "" = not stated
    clearance_fee: float | None = None  # only when the carrier states it
    tariff_lines: int = 1
    declaration_lines: int = 1
    origin: str = ""  # where it ships from, for the reader, e.g. "UK"


@dataclass(frozen=True)
class LandedCost:
    """A delivered price with its working: parts, assumptions, and what is not known.

    ``floor`` is the sum of the known parts and is always a lower bound. ``total`` is set
    only when nothing is unknown. ``undetermined`` names the reason no delivered price can
    be given at all (an unknown import route, an unrecorded duty rate). The floor is then
    price plus delivery, or, when the parcel certainly pays VAT and the EU fee and only
    its duty is unknown, ``at_least``: those included.

    Rank by :attr:`rank_key`, not by the floor alone. A quote whose delivered price is
    undetermined sorts after every quote that has one, so what is not known never makes a
    find look cheaper; the floor orders quotes only within each of those two groups.
    """

    floor: float
    total: float | None
    parts: tuple[tuple[str, float], ...]
    unknowns: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()
    undetermined: str = ""
    sources: tuple[str, ...] = ()
    at_least: float | None = None  # a floor above price + delivery, when one is certain

    @property
    def known(self) -> bool:
        return self.total is not None

    @property
    def rank_key(self) -> tuple[bool, float]:
        """``(delivered price unknown, floor)``: sort ascending to rank finds by this quote."""
        return bool(self.undetermined), self.floor

    def phrase(self) -> str:
        """The delivered price as a reader should see it: a figure, a floor, or unknown."""
        if self.undetermined:
            if self.at_least is not None:
                return f"delivered price unknown, at least €{self.at_least:.0f}"
            return "delivered price unknown"
        if self.total is not None:
            return f"€{self.total:.0f}"
        return f"≈€{self.floor:.0f} + " + " + ".join(self.unknowns)

    def breakdown(self) -> str:
        """How the figure was reached: "€83 + €15 delivery + €3 duty + …", or why not."""
        first, *rest = self.parts
        text = " + ".join([f"€{first[1]:.0f}", *(f"€{v:.0f} {label}" for label, v in rest)])
        if self.undetermined:
            text += f"; {self.undetermined}"
        return text


def _undetermined(
    price: float,
    shipping: float | None,
    reason: str,
    assumptions: list[str],
    at_least: float | None = None,
) -> LandedCost:
    """A quote with no delivered price. Its floor is ``at_least`` when that is certain,
    and it still ranks after every quote with a price (:attr:`LandedCost.rank_key`)."""
    parts: list[tuple[str, float]] = [("goods", price)]
    if shipping is not None:
        parts.append(("delivery", shipping))
    return LandedCost(
        floor=at_least if at_least is not None else price + (shipping or 0.0),
        total=None,
        parts=tuple(parts),
        assumptions=tuple(assumptions),
        undetermined=reason,
        at_least=at_least,
    )


def quote(
    price: float,
    *,
    shipping: float | None,
    terms: ImportTerms,
    on: date,
    currency: str = "EUR",
    rules: CustomsRules | None = None,
) -> LandedCost:
    """The delivered cost of one consignment to Latvia, imported on ``on``.

    ``price`` is what the shop shows for the goods, in euros. ``shipping`` is what it
    charges to deliver, or None when that is not known. Every rule a quote relies on is
    listed in ``assumptions``, so the reader can see the conditions rather than trust them.
    """
    if terms.zone not in ZONES or terms.route not in ROUTES:
        raise ValueError(f"unknown customs zone {terms.zone!r} or import route {terms.route!r}")
    rules = rules or load()
    if currency.strip().upper() != "EUR":
        return _undetermined(price, shipping, f"price is in {currency}, no exchange rate", [])
    if terms.zone == "EU":
        return _inside_eu(price, shipping, terms, rules.vat_rate)
    if terms.route == "ddp":
        # Duties paid by the shop: the checkout price already carries duty and VAT.
        return _plain(price, shipping, ["duties and VAT paid by the shop (DDP), so the checkout price is final"])
    if terms.zone == UNKNOWN:
        return _undetermined(price, shipping, "not known whether it ships from inside the EU", [])
    return _outside_eu(price, shipping, terms, on, rules)


def _plain(price: float, shipping: float | None, assumptions: list[str]) -> LandedCost:
    parts: list[tuple[str, float]] = [("goods", price)]
    unknowns: list[str] = []
    if shipping is None:
        unknowns.append("delivery")
    else:
        parts.append(("delivery", shipping))
    floor = sum(v for _, v in parts)
    return LandedCost(
        floor=floor,
        total=None if unknowns else floor,
        parts=tuple(parts),
        unknowns=tuple(unknowns),
        assumptions=tuple(assumptions),
    )


def _inside_eu(price: float, shipping: float | None, terms: ImportTerms, vat: float) -> LandedCost:
    """No customs. Under OSS the shop charges Latvian VAT, so a stated foreign VAT is swapped."""
    if not terms.price_vat:
        return _plain(price, shipping, ["inside the EU: no customs; the price is taken as charged"])
    goods = price / (1 + terms.price_vat) * (1 + vat)
    note = (
        f"inside the EU: no customs; the shop's {terms.price_vat:.0%} VAT is replaced by "
        f"Latvia's {vat:.0%} (OSS)"
    )
    return _plain(goods, shipping, [note])


def _outside_eu(
    price: float, shipping: float | None, terms: ImportTerms, on: date, rules: CustomsRules
) -> LandedCost:
    if terms.route == UNKNOWN:
        # Before any value or date rule: a duties-paid shop's price is final, IOSS or post
        # pays the flat duty, a courier the normal tariff. Nothing is known to be owed.
        reason = (
            f"import route not stated: duties paid, IOSS or post (€{rules.flat_duty:.0f} flat "
            f"duty up to €{rules.low_value_max:.0f}) and courier are each priced differently"
        )
        return _undetermined(price, shipping, reason, [])
    origin = terms.origin or "foreign"
    assumptions: list[str] = []
    sources: list[str] = []
    goods = price
    if terms.price_vat:
        goods = price / (1 + terms.price_vat)
        assumptions.append(f"{origin} VAT ({terms.price_vat:.0%}) taken off the shown price on export")

    limit = rules.low_value_max
    low_value = goods <= limit
    if low_value and (shipping is None or goods + shipping > limit):
        # Only here does it matter whether delivery counts towards the €150 line.
        assumptions.append(f"the €{limit:.0f} line is measured on the goods, excluding delivery")
        sources.append("low_value")
    customs_value = goods + (shipping or 0.0)
    rate = rules.duty_rates.get(terms.goods) if terms.goods else None
    rate_name = f"the normal tariff for {terms.goods}" if terms.goods else "the normal tariff"
    fee = rules.handling_fee * terms.declaration_lines if on >= rules.handling_fee_from else 0.0

    def duty_unknown(reason: str) -> LandedCost:
        # The route is known and is not duties-paid, so VAT and the EU fee are certain
        # and only the duty is open: the floor is what is certain, not the bare price.
        at_least = (customs_value + fee) * (1 + rules.vat_rate)
        return _undetermined(price, shipping, reason, assumptions, at_least)

    def unknown_rate(why: str) -> LandedCost:
        known = "footwear 8–16.9%; apparel not recorded"
        return duty_unknown(
            f"{why} pays the normal tariff, and the rate for these goods is not recorded ({known})"
        )

    if low_value and on < rules.relief_until:
        duty = 0.0
        assumptions.append(f"no duty: up to €{limit:.0f} before {_says(rules.relief_until)} (relief)")
        sources.append("duty_relief")
    elif low_value and rules.flat_duty_from <= on < rules.flat_duty_until:
        if terms.route in rules.flat_duty_routes:
            duty = rules.flat_duty * terms.tariff_lines
            assumptions.append(
                f"€{rules.flat_duty:.0f} flat duty per tariff line{_times(terms.tariff_lines)}: up to "
                f"€{limit:.0f}, sent via {terms.route.upper() if terms.route == 'ioss' else 'post'}, "
                f"{_says(rules.flat_duty_from)} – {_says(rules.flat_duty_until)}"
            )
            sources.append("flat_duty")
        else:  # a courier parcel outside IOSS: the route is known by now
            if rate is None:
                return unknown_rate("a courier parcel outside IOSS")
            duty = rate * customs_value
            assumptions.append(
                f"{rate:.1%} duty on goods + delivery: a courier parcel outside IOSS pays "
                f"{rate_name}, not the €{rules.flat_duty:.0f} flat duty (ask the carrier)"
            )
            sources.append(f"duty:{terms.goods}")
    elif low_value:
        return duty_unknown(
            f"no duty rule recorded for a parcel up to €{limit:.0f} from {_says(rules.flat_duty_until)}"
        )
    else:
        if rate is None:
            return unknown_rate(f"a consignment above €{limit:.0f}")
        duty = rate * customs_value
        assumptions.append(f"{rate:.1%} duty on goods + delivery: above €{limit:.0f}, {rate_name}")
        sources.append(f"duty:{terms.goods}")

    if fee:
        assumptions.append(
            f"€{rules.handling_fee:.0f} EU handling fee per declaration line"
            f"{_times(terms.declaration_lines)} (from {_says(rules.handling_fee_from)})"
        )
        sources.append("handling_fee")

    vat = rules.vat_rate * (customs_value + duty + fee)
    assumptions.append(f"{rules.vat_rate:.0%} Latvian VAT on goods + delivery + duty + fee")
    sources.append("vat")

    parts: list[tuple[str, float]] = [("goods", goods)]
    unknowns: list[str] = []
    if shipping is None:
        unknowns.append("delivery (and its duty and VAT)")
    else:
        parts.append(("delivery", shipping))
    if duty:
        parts.append(("duty", duty))
    if fee:
        parts.append(("EU fee", fee))
    parts.append(("VAT", vat))
    if terms.clearance_fee is None:
        unknowns.append("clearance fee")
        assumptions.append("courier clearance fee unknown unless the carrier states it")
        sources.append("clearance_fee")
    else:
        parts.append(("clearance fee", terms.clearance_fee))

    floor = sum(v for _, v in parts)
    return LandedCost(
        floor=floor,
        total=None if unknowns else floor,
        parts=tuple(parts),
        unknowns=tuple(unknowns),
        assumptions=tuple(assumptions),
        sources=tuple(dict.fromkeys(rules.sources[s].source for s in sources if s in rules.sources)),
    )
