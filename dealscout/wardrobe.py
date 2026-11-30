"""The wardrobe judge: one person's view of one garment.

The boots hunt asks its question of one config. A household asks it per person: the same
jumper is a find for him in M and nothing for her. So this judge takes one person's own
preferences (favourite and avoided brands, a size per category, needs) and the household's
shared quality bar and price bands from config, and says whether to show that person the
garment, how high to rank it, and why.

In order:

1. **Currency.** Bands and needs are in euros; a price in another or an unknown currency
   cannot be judged and is not shown.
2. **Avoided brands** are never shown.
3. **The quality bar** (config ``filters``): a big logo, wordmark or monogram rejects
   (``reject_big_wordmarks``). A stated composition below ``natural_fibre_min`` rejects; an
   unstated one is "verify fabric on click", never a silent reject.
4. **Relevance.** The person has a size for the garment's category, or one of their needs
   names it. When the page states sizes, theirs must be in stock; when it does not, the
   size is verified on click.
5. **Price.** Menswear categories use the config's bands (``deal.must_buy``, ``good_offer``,
   ``never_above``). A need's max price is that person's own limit for that item, against
   the delivered price when it is known. Women's categories (dress, skirt, top) have no
   bands: they are shown only when they match a need ("no band, shown only if it matches a
   need").
6. **Unknowns cap the band.** An unverified fabric or size never reads as must-buy, as on
   the boots side.

The score ranks a person's finds the way the boots hunt does: how far under the category's
ceiling the price sits, the band, and the markdown an honest benchmark shows
(``dealscout.discount``). The shop's "was" price is its own claim: shown, never scored.
On top come the person's own signals: a need (more as its deadline nears) and a favourite
brand.

Pure and user-agnostic: people arrive as arguments, never from code.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date

from .apparel import matching_offers, price_for_size, size_matches
from .composition import FAIL, PASS, UNKNOWN, fabric_check, fibres_named, fold, from_materials
from .discount import DiscountReading, read_discount
from .landedcost import LandedCost
from .models import Product
from .pricehistory import PriceMemory

BANDLESS = ("dress", "skirt", "top")  # no bands in config: shown only for a matching need
FABRIC_EXEMPT = ("shoes",)  # leather and rubber: the fibre rule is about textiles

# Why a garment is not shown, as stable codes a chat can translate.
CURRENCY, AVOIDED, LOGO, FABRIC, CATEGORY = "currency", "avoided", "logo", "fabric", "category"
NOT_YOURS, SIZE, PRICE, NO_BAND, OVER_NEED = "not-yours", "size", "price", "no-band", "over-need"

_BAND_BONUS = {"must-buy": 25.0, "good": 10.0, "need": 5.0}
_FAVOURITE_BONUS = 24.0
_NEED_BONUS = 30.0
_FABRIC_BONUS = 5.0
_UNKNOWN_PENALTY = 5.0


@dataclass(frozen=True)
class Need:
    """Something a person needs: an item in a category, maybe a size, a limit and a date."""

    item: str
    category: str = ""  # the caller resolves it from the item's words
    size: str = ""
    max_price: float | None = None
    deadline: date | None = None


@dataclass(frozen=True)
class Person:
    favourites: tuple[str, ...] = ()
    avoid: tuple[str, ...] = ()
    sizes: Mapping[str, str] = field(default_factory=dict)
    needs: tuple[Need, ...] = ()


def _amounts(section: object) -> dict[str, float]:
    if not isinstance(section, dict):
        return {}
    out: dict[str, float] = {}
    for key, value in section.items():
        try:
            out[str(key)] = float(value)
        except (TypeError, ValueError):
            continue
    return out


@dataclass(frozen=True)
class Rules:
    """The household's shared quality bar and price bands, from config."""

    natural_fibre_min: float = 0.0
    reject_big_logos: bool = True
    must_buy: Mapping[str, float] = field(default_factory=dict)
    good_offer: Mapping[str, float] = field(default_factory=dict)
    never_above: Mapping[str, float] = field(default_factory=dict)

    @classmethod
    def from_config(cls, config: dict) -> Rules:
        filters = config.get("filters") or {}
        deal = config.get("deal") or {}
        return cls(
            natural_fibre_min=float(filters.get("natural_fibre_min") or 0.0),
            reject_big_logos=bool(filters.get("reject_big_wordmarks", True)),
            must_buy=_amounts(deal.get("must_buy")),
            good_offer=_amounts(deal.get("good_offer")),
            never_above=_amounts(deal.get("never_above")),
        )

    def has_bands(self, category: str) -> bool:
        return category not in BANDLESS and (
            category in self.must_buy or category in self.good_offer
        )


@dataclass(frozen=True)
class Finding:
    """The judge's answer for one person and one garment."""

    keep: bool
    reason: str = ""  # why it is not shown (one of the codes above); "" when kept
    product: Product | None = None  # priced for this person's size
    band: str = ""  # must-buy | good | need
    score: float = 0.0
    need: Need | None = None
    sizes: tuple[str, ...] = ()  # the shop's labels of this person's size, in stock
    size_state: str = ""  # in-stock | unknown | unchecked
    fabric: str = ""  # pass | unknown | n/a
    favourite: bool = False
    reading: DiscountReading | None = None
    reasons: tuple[str, ...] = ()

    @property
    def unknowns(self) -> tuple[str, ...]:
        return tuple(
            name for name, open_ in (("fabric", self.fabric == UNKNOWN), ("size", self.size_state == "unknown"))
            if open_
        )


def _reject(reason: str, why: str) -> Finding:
    return Finding(False, reason, reasons=(why,))


def _words(text: str) -> str:
    """Folded, with dots and apostrophes dropped: "A.P.C." and "APC" read the same."""
    return " ".join(re.sub(r"[^\w]+", " ", re.sub(r"[.'’`´]", "", fold(text))).split())


def names_brand(names: tuple[str, ...], product: Product) -> str:
    """The first of ``names`` that is this product's brand (or named in its title), or ""."""
    haystack = f" {_words(product.brand)} {_words(product.title)} "
    for name in names:
        needle = _words(name)
        if needle and f" {needle} " in haystack:
            return name
    return ""


def _in_stock(product: Product, wanted: str) -> tuple[str, ...]:
    """The shop's labels of ``wanted`` that are in stock (offers first, then the size set)."""
    offers = matching_offers(product, wanted)
    if offers:
        return tuple(sorted({o.size for o in offers if o.available}))
    return tuple(sorted(s for s in product.sizes if size_matches(wanted, s, product.category)))


def _size_state(product: Product, wanted: str) -> tuple[str, tuple[str, ...]]:
    """("in-stock" | "out" | "unknown" | "unchecked", labels in stock)."""
    if not wanted:
        return "unchecked", ()
    if not product.sizes_known:
        return "unknown", ()
    labels = _in_stock(product, wanted)
    return ("in-stock", labels) if labels else ("out", ())


def _need_fits(need: Need, product: Product) -> bool:
    """A need names the garment's fibre ("wool jumper"): a stated other fabric is not it."""
    wanted = fibres_named(need.item)
    if not wanted or not product.materials:
        return True
    return bool(wanted & set(product.materials))


def _urgency(need: Need, today: date) -> float:
    if need.deadline is None:
        return 0.0
    days = (need.deadline - today).days
    return 20.0 if days <= 7 else 12.0 if days <= 21 else 6.0 if days <= 60 else 0.0


def _band(price: float, rules: Rules, category: str) -> str:
    must = rules.must_buy.get(category)
    good = rules.good_offer.get(category)
    if must is not None and price <= must:
        return "must-buy"
    if good is not None and price <= good:
        return "good"
    return "regular"


def judge(
    product: Product,
    person: Person,
    rules: Rules,
    *,
    today: date,
    memory: PriceMemory | None = None,
    delivered: Callable[[Product], LandedCost] | None = None,
) -> Finding:
    """Whether to show ``person`` this garment, ranked how, and why. Pure.

    ``delivered`` quotes a garment's delivered cost. It is asked about the garment as priced
    for this person's size: a shop that prices sizes separately lists its cheapest size, and
    a need's limit is about the size the person would actually buy.
    """
    if (product.currency or "").upper() != "EUR":
        return _reject(CURRENCY, f"price in {product.currency or 'an unknown currency'}, not euros")
    avoided = names_brand(person.avoid, product)
    if avoided:
        return _reject(AVOIDED, f"you avoid {avoided}")
    if rules.reject_big_logos and product.has_big_logo:
        return _reject(LOGO, "big logo, wordmark or monogram")
    category = product.category
    if not category:
        return _reject(CATEGORY, "not a garment the wardrobe knows")

    composition = from_materials(product.materials)
    if category in FABRIC_EXEMPT or not rules.natural_fibre_min:
        fabric = "n/a"
    else:
        fabric = fabric_check(composition, rules.natural_fibre_min)
        if fabric == FAIL and composition is not None:
            low, _ = composition.natural_range()
            return _reject(
                FABRIC, f"{composition.describe()}: natural fibre {low:.0%} < {rules.natural_fibre_min:.0%}"
            )

    own_size = person.sizes.get(category, "")
    needs = sorted(
        (
            n for n in person.needs
            if n.category == category and (n.deadline is None or n.deadline >= today)
            and _need_fits(n, product)
        ),
        key=lambda n: (n.deadline or date.max, n.item),
    )
    if not needs and not own_size:
        return _reject(NOT_YOURS, f"no size or need of yours for {category}")

    need: Need | None = None
    state, labels = "", ()
    for candidate in needs:
        state, labels = _size_state(product, candidate.size or own_size)
        if state != "out":
            need = candidate
            break
    wanted = (need.size or own_size) if need else own_size
    if need is None:
        if not own_size:
            return _reject(SIZE, f"your size for {category} is not in stock")
        state, labels = _size_state(product, own_size)
        if state == "out":
            return _reject(SIZE, f"size {own_size} not in stock")

    priced = price_for_size(product, wanted) if wanted else product
    price = priced.price
    landed = delivered(priced) if delivered is not None else None
    paid = landed.total if landed is not None and landed.total is not None else price
    has_bands = rules.has_bands(category)
    cap = rules.never_above.get(category) if has_bands else None
    reasons: list[str] = []

    if need is not None and need.max_price is not None:
        if paid > need.max_price + 0.005:
            return _reject(OVER_NEED, f"€{paid:.0f} is over your €{need.max_price:.0f} for {need.item}")
        band = _band(price, rules, category) if has_bands else "need"
        band = "need" if band == "regular" else band
        ceiling = need.max_price
    elif need is not None:
        if cap is not None and price > cap:
            return _reject(PRICE, f"€{price:.0f} over never-above €{cap:.0f}")
        band = _band(price, rules, category) if has_bands else "need"
        band = "need" if band == "regular" else band
        ceiling = cap
    else:
        if not has_bands:
            return _reject(NO_BAND, "no band, shown only if it matches a need")
        if cap is not None and price > cap:
            return _reject(PRICE, f"€{price:.0f} over never-above €{cap:.0f}")
        band = _band(price, rules, category)
        if band == "regular":
            return _reject(PRICE, f"€{price:.0f} is a regular price for {category}")
        ceiling = cap if cap is not None else rules.good_offer.get(category)

    unknown = [n for n, open_ in (("fabric", fabric == UNKNOWN), ("size", state == "unknown")) if open_]
    if unknown and band == "must-buy":
        band = "good"

    reading = read_discount(priced, memory)
    favourite = bool(names_brand(person.favourites, product))
    score = _BAND_BONUS.get(band, 0.0) + (reading.markdown_pct or 0.0)
    if ceiling:
        score += max(0.0, (ceiling - paid) / ceiling * 100.0)
    if need is not None:
        score += _NEED_BONUS + _urgency(need, today)
        reasons.append(f"matches your need: {need.item}")
    if favourite:
        score += _FAVOURITE_BONUS
        reasons.append("favourite brand")
    if fabric == PASS and composition is not None:
        score += _FABRIC_BONUS
        reasons.append(composition.describe())
    reasons.append(f"€{price:.0f} → {band}")
    if unknown:
        score -= _UNKNOWN_PENALTY * len(unknown)
        reasons.append("verify on click: " + ", ".join(unknown))
    return Finding(
        True,
        product=priced,
        band=band,
        score=round(score, 1),
        need=need,
        sizes=labels,
        size_state=state,
        fabric=fabric,
        favourite=favourite,
        reading=reading,
        reasons=tuple(reasons),
    )
