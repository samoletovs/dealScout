"""Buy, wait or watch: an explainable recommendation for one judged product (roadmap 2.4).

The hunt answers "is this a deal?". This answers the next question: **buy it now, or is
there a reason to expect a better moment?** It is a short list of rules, not a model, so
every answer can say why, and every reason says what it rests on and how sure it is.

The output is one of three actions:

* **BUY**: buy now.
* **WAIT** (until an event): something dated or already under way should make it
  cheaper, such as a sale window with a recorded depth or the clearance that follows a
  successor's arrival. It carries the price to act at when one is known.
* **WATCH** (alert at €X): not a buy at this price, and nothing dated to wait for.

The rules are seeded from our own price log (``docs/agent-roadmap.md`` §3.1) and the boots
chapter (``docs/market/03-football-boots.md``):

1. **A price at the can't-miss or good rung is a buy**, even with Black Friday ahead.
   In 2026, 68% of 556 boots were already at their earlier low on Black Friday, and the
   chapter's ladder says to buy at "good" rather than wait for a further cut.
2. **Superseded generations cleared far lower**: a previous generation's median sat 36–60%
   below the current one's. Once a successor has been seen at a shop, a price above the
   superseded ladder's good rung means WAIT for the clearance.
3. **Local listed prices did not move**, even on Black Friday. A listing that has held one
   price for weeks is not waited on for a sale. If the wanted size is one of the last few,
   waiting is a stock risk, and an acceptable price becomes a buy.
4. **A deadline overrides WAIT**: a sale that starts too late to arrive in time, or a
   clearance with no date, is not something to wait for. The other rules then decide, so
   a deadline never makes a dear price a buy until the last two weeks, and one that has
   passed decides nothing.
5. **The household budget still decides.** A price over the ceiling is never a buy.

Unknown stays unknown. A missing ladder, history, size list or delivery cost reads "not
enough data" in its reason, and no rule turns it into a number. An alert price is only
ever a ladder rung or the household's own threshold.

Pure: the caller gathers the signals (``dealscout.ask`` does, for the ``ask`` command and
for the emails), and this module only reads them.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from .catalogue import ADULT_FLAGSHIP, JUNIOR_FLAGSHIP, TAKEDOWN, Catalogue
from .discount import FAKE, MATERIAL_PCT, DiscountReading
from .ladder import (
    CANT_MISS,
    GOOD,
    HIGH as ABOVE_MEDIAN,
    NORMAL,
    NOT_ENOUGH_DATA,
    Ladder,
    LadderClass,
    Rung,
    classes_of,
)
from .landedcost import LandedCost
from .marketdata import EVIDENCE
from .marketlog import LISTING, SIZE
from .models import Hunt, Product
from .pricehistory import PriceMemory
from .salecalendar import Entry, Window, next_weeks
from .spec import normalise_size, normalise_sizes

BUY, WAIT, WATCH = "buy", "wait", "watch"
ACTIONS: tuple[str, ...] = (BUY, WAIT, WATCH)

#: How sure a reason is. ``none`` is "not enough data": the reason says what is missing.
HIGH, MEDIUM, LOW, NONE = "high", "medium", "low", "none"
CONFIDENCES: tuple[str, ...] = (HIGH, MEDIUM, LOW, NONE)

#: Household budget bands for a price (see :meth:`Budget.band`).
MUST_BUY, GOOD_OFFER, WITHIN, ABOVE_GOOD, OVER = "must-buy", "good", "within", "regular", "over"

# A size grid with this few sizes left, and fewer than it lists, is a broken run: the
# clearance end of a boot, where the next size to go may be the wanted one.
SCARCE_SIZES = 3
# How far ahead a sale may be and still be worth waiting for without a deadline. The
# clearance after a successor arrives is expected two to three months on (boots chapter
# §5), so a deadline inside this window also overrides waiting for that.
HORIZON_WEEKS = 8
# Delivery time inside the EU is two to five days (channel map). A week keeps a sale that
# starts just before the deadline from being one the boots cannot arrive in time for.
DEADLINE_MARGIN_DAYS = 7
# A deadline this close leaves no time to watch for a price, only to buy.
DEADLINE_SOON_DAYS = 14
# A listing seen at one price for this long has been held, not merely not cut yet.
HELD_MIN_DAYS = 28

_CENT = 0.005
_BRANDS = {"adidas": "adidas", "new balance": "New Balance"}
_NORDICS = frozenset({"DK", "SE", "NO", "FI", "IS"})
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

_ROADMAP = "https://github.com/samoletovs/dealScout/blob/main/docs/agent-roadmap.md"
_BOOTS = "https://github.com/samoletovs/dealScout/blob/main/docs/market/03-football-boots.md"


@dataclass(frozen=True)
class Lesson:
    """A measured market lesson a rule leans on, with where it was measured.

    Each comes from one season of our own log, so it is cited as a lesson rather than a
    law (``LOW`` confidence) and applies only to the categories it was measured on.
    """

    id: str
    says: str
    source: str
    categories: frozenset[str] = frozenset({"football_boots"})
    calendar_ids: frozenset[str] = frozenset()  # sale windows it is about, if any


BLACK_FRIDAY = Lesson(
    "black-friday",
    "Black Friday rarely beats this: in 2026, 68% of 556 boots were already at their earlier low",
    f"{_ROADMAP}#31-first-market-lessons-from-our-own-price-log",
    calendar_ids=frozenset({"black-friday", "cyber-monday"}),
)
GENERATION = Lesson(
    "generation",
    "a superseded generation's median price sat 36–60% below the current one's "
    "(our log, Aug–Nov 2026)",
    f"{_BOOTS}#1-bottom-line",
)
HELD_PRICES = Lesson(
    "held-price",
    "komanda.lv, sportland.lv and futbola-apavi.lv held all 113 tracked listed prices "
    "through Black Friday 2026",
    f"{_ROADMAP}#31-first-market-lessons-from-our-own-price-log",
)


@dataclass(frozen=True)
class Reason:
    """One reason, in a sentence, with what it rests on and how sure it is.

    ``says`` is short enough for an email line and carries its evidence in brackets.
    ``evidence`` is the longer citation, ``source`` a URL when there is one. ``leans`` is
    the action the reason argues for on its own, or "" when it is only a fact.
    """

    code: str
    says: str
    confidence: str = NONE
    evidence: str = ""
    source: str = ""
    leans: str = ""

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "says": self.says,
            "confidence": self.confidence,
            "evidence": self.evidence,
            "source": self.source,
            "leans": self.leans,
        }


@dataclass(frozen=True)
class Budget:
    """The household's own price thresholds, from a hunt or from whoever asks.

    The market ladder says where a price sits; this says what this household pays. It is
    affordability, the third price question (``dealscout.discount``), and it is never
    inferred: a threshold nobody set is None.
    """

    must_buy: float | None = None
    good_offer: float | None = None
    never_above: float | None = None

    @classmethod
    def from_hunt(cls, hunt: Hunt) -> Budget | None:
        """A hunt's bands, or None when it sets none. An open (infinite) band is no band."""

        def edge(value: float | None) -> float | None:
            return value if value is not None and math.isfinite(value) and value > 0 else None

        budget = cls(edge(hunt.must_buy), edge(hunt.good_offer), edge(hunt.never_above))
        return budget if budget.known else None

    @property
    def known(self) -> bool:
        return any(v is not None for v in (self.must_buy, self.good_offer, self.never_above))

    def band(self, price: float) -> str:
        """``must-buy``, ``good``, ``within`` (under a bare ceiling), ``regular`` or ``over``."""
        if self.never_above is not None and price > self.never_above + _CENT:
            return OVER
        if self.must_buy is not None and price <= self.must_buy + _CENT:
            return MUST_BUY
        if self.good_offer is not None and price <= self.good_offer + _CENT:
            return GOOD_OFFER
        if self.must_buy is None and self.good_offer is None:
            return WITHIN
        return ABOVE_GOOD

    def alert_for(self, band: str) -> float | None:
        """The household's next threshold below a price in ``band``, or None.

    A bare ceiling is a limit, not a price to wait for, so a price within it has none.
    """
        if band == GOOD_OFFER:
            return self.must_buy
        if band == ABOVE_GOOD:
            return self.good_offer if self.good_offer is not None else self.must_buy
        if band == OVER:
            return self.good_offer if self.good_offer is not None else self.never_above
        return None


@dataclass(frozen=True)
class StockDepth:
    """How much of the size grid is left, and whether the wanted size is in it.

    Carries counts only, never a size: the size a person asked for is theirs, and this is
    what an email, the ``ask`` JSON and a log line may say about it.
    """

    asked: bool = False  # a size was asked for
    wanted: bool | None = None  # the asked size is in stock; None when the shop does not say
    in_stock: int | None = None  # sizes the shop lists in stock
    listed: int | None = None  # sizes it lists at all, when it lists the sold-out ones too

    @classmethod
    def of(cls, product: Product, wanted: Iterable[str] = ()) -> StockDepth:
        wanted_sizes = normalise_sizes(wanted)
        asked = bool(wanted_sizes)
        if not product.sizes_known:
            return cls(asked=asked)
        stocked = normalise_sizes(product.sizes)
        listed = {normalise_size(o.size) for o in product.size_offers} - {""}
        return cls(
            asked=asked,
            wanted=bool(wanted_sizes & stocked) if asked else None,
            in_stock=len(stocked),
            listed=len(listed | stocked) if listed else None,
        )

    @property
    def scarce(self) -> bool:
        """The wanted size is in stock and one of the last few in a broken size run.

        At most :data:`SCARCE_SIZES` left and, where the shop lists its sold-out sizes too,
        at least half the grid gone. A shop that lists only what it has, and has this few,
        is taken at its word.
        """
        if self.wanted is not True or self.in_stock is None or self.in_stock > SCARCE_SIZES:
            return False
        return self.listed is None or self.in_stock * 2 <= self.listed


@dataclass(frozen=True)
class LadderReading:
    """Where one price sits on one class's ladder, or why it cannot be placed.

    ``price_basis`` is what the price is (a listing's price or one size's own), ``basis``
    what the ladder was built on. They differ only when a size's own price is placed on
    listing prices because own-size prices are too few yet: each listing price is that
    listing's cheapest size, so the comparison tends to understate a deal, and the
    evidence says so.
    """

    label: str
    rung: str  # CANT_MISS | GOOD | NORMAL | HIGH | NOT_ENOUGH_DATA
    placement: str = ""
    rungs: tuple[Rung, ...] = ()
    basis: str = LISTING
    price_basis: str = LISTING
    reason: str = ""  # why there is no placement
    cls: LadderClass | None = None
    observations: int = 0  # daily prices behind the rungs
    span_days: int = 0

    @property
    def enough(self) -> bool:
        return self.rung != NOT_ENOUGH_DATA

    def rung_named(self, name: str) -> Rung | None:
        return next((r for r in self.rungs if r.name == name), None)

    def ceiling(self, name: str) -> float | None:
        rung = self.rung_named(name)
        return rung.ceiling if rung else None

    def cite(self, name: str) -> str:
        """A rung's evidence, short enough for an email line: "p10 of 2,240 daily prices over 92 days"."""
        rung = self.rung_named(name)
        if rung is None:
            return ""
        return f"p{rung.percentile} of {self.observations:,} daily prices over {self.span_days} days"

    @property
    def noun(self) -> str:
        """The boots this ladder prices, in the plural: "Nike adult flagships"."""
        if self.cls is None:
            return "boots of its class"
        brand = _BRANDS.get(self.cls.brand, self.cls.brand.title()) if self.cls.brand else ""
        if self.cls.tier == TAKEDOWN:
            rung = self.cls.rung if self.cls.rung and self.cls.rung != "unknown" else ""
            kind = f"{rung.title()} takedowns" if rung else "takedowns"
        else:
            kind = {ADULT_FLAGSHIP: "adult flagships", JUNIOR_FLAGSHIP: "junior flagships"}.get(
                self.cls.tier, "boots"
            )
        return " ".join(part for part in (brand, kind) if part)

    @property
    def basis_note(self) -> str:
        if self.basis == self.price_basis:
            return ""
        return (
            "the size's own price, placed on listing prices (each listing's cheapest size) "
            "because own-size prices are not enough data yet; that tends to understate a deal"
        )

    def to_dict(self) -> dict:
        return {
            "class": self.label,
            "rung": self.rung,
            "placement": self.placement,
            "basis": self.basis,
            "price_basis": self.price_basis,
            "reason": self.reason,
            "rungs": [
                {"name": r.name, "percentile": r.percentile, "ceiling": r.ceiling, "evidence": r.evidence}
                for r in self.rungs
            ],
        }


def read_ladder(
    price: float,
    price_basis: str,
    books: Mapping[str, Mapping[LadderClass, Ladder]],
    key: str,
    catalogue: Catalogue | None,
    *,
    status: str = "",
) -> LadderReading:
    """Place ``price`` on the ladder of the boot identity ``key``'s most specific class.

    ``books`` maps a price basis to its ladder book (``ladder.build``). Like with like
    first. A size's own price falls back to the listing ladder, labelled as such, only
    when own-size prices are not enough data; a listing price never borrows the own-size
    ladder. ``status`` replaces the generation status, e.g. ``superseded`` to read the
    ladder an older boot clears on. No broader class is ever used in silence.
    """
    classes = classes_of(key, catalogue)
    if not classes:
        return LadderReading(
            label="",
            rung=NOT_ENOUGH_DATA,
            reason="not enough data: the boot's tier is not known",
            basis=price_basis,
            price_basis=price_basis,
        )
    cls = replace(classes[0], status=status) if status else classes[0]
    own = (books.get(price_basis) or {}).get(cls)
    if own is not None and own.enough_data:
        return _checked(own, price, price_basis, catalogue)
    if price_basis == SIZE:
        listing = (books.get(LISTING) or {}).get(cls)
        if listing is not None and listing.enough_data:
            return _checked(listing, price, SIZE, catalogue)
    words = "own-size" if price_basis == SIZE else "listing"
    reason = own.reason if own is not None else f"not enough data: no {words} prices for {cls.label} yet"
    return LadderReading(
        label=cls.label,
        rung=NOT_ENOUGH_DATA,
        reason=reason,
        basis=price_basis,
        price_basis=price_basis,
        cls=cls,
    )


def _checked(ladder: Ladder, price: float, price_basis: str, catalogue: Catalogue | None) -> LadderReading:
    """The reading, unless the ladder contradicts the catalogue's list prices for its tier.

    A class whose usual (p50) price sits above the top of its tier's whole RRP band
    cannot be what it says: boots on sale do not sell above their list price. It holds
    boots logged under the wrong identity, such as adult "Vini Jr" Elites keyed as junior
    before the catalogue learned that name, and is read as not enough data.
    """
    band = _rrp_band(catalogue, ladder.cls)
    usual = ladder.rung(NORMAL)
    if band is not None and usual is not None and usual.ceiling > band[1] + _CENT:
        tier = {ADULT_FLAGSHIP: "an adult flagship", JUNIOR_FLAGSHIP: "a junior flagship"}.get(
            ladder.cls.tier, "its tier"
        )
        return LadderReading(
            label=ladder.cls.label,
            rung=NOT_ENOUGH_DATA,
            reason=(
                f"not enough data: its usual price ({_eur(usual.ceiling)}) is above {tier}'s "
                f"whole RRP band ({_eur(band[0])}–{_eur(band[1])}), so the class holds boots "
                "logged under the wrong identity"
            ),
            basis=ladder.basis,
            price_basis=price_basis,
            cls=ladder.cls,
            observations=ladder.observations,
            span_days=ladder.span_days,
        )
    return _reading(ladder, price, price_basis)


def _rrp_band(catalogue: Catalogue | None, cls: LadderClass) -> tuple[float, float] | None:
    if catalogue is None or not cls.brand:
        return None
    band = ((catalogue.brands.get(cls.brand) or {}).get("rrp_bands") or {}).get(cls.tier)
    if not isinstance(band, (list, tuple)) or len(band) != 2:
        return None
    return float(band[0]), float(band[1])


def _reading(ladder: Ladder, price: float, price_basis: str) -> LadderReading:
    placed = ladder.place(price)
    return LadderReading(
        label=ladder.cls.label,
        rung=placed.rung,
        placement=placed.evidence,
        rungs=ladder.rungs,
        basis=ladder.basis,
        price_basis=price_basis,
        cls=ladder.cls,
        observations=ladder.observations,
        span_days=ladder.span_days,
    )


@dataclass(frozen=True)
class SuccessorNews:
    """The successor of this boot's generation, seen at a tracked shop."""

    name: str  # e.g. "Predator 27"
    replaces: str  # e.g. "Predator 26"
    seen: date | None
    evidence: str = ""  # what the catalogue called it before: confirmed | rumoured | inferred
    source: str = ""  # the catalogue's source for the expected successor

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "replaces": self.replaces,
            "seen": self.seen.isoformat() if self.seen else None,
            "evidence": self.evidence,
            "source": self.source,
        }


def markets_for(country: str) -> frozenset[str]:
    """The calendar markets whose sales reach a shop in ``country`` ("" when unknown)."""
    markets = {"EU", "global"}
    code = country.strip().upper()
    if code:
        markets.add(code)
        if code in _NORDICS:
            markets.add("Nordics")
    return frozenset(markets)


def relevant_windows(
    entries: Iterable[Entry],
    today: date,
    category: str,
    country: str = "",
    weeks: int = HORIZON_WEEKS,
) -> tuple[Window, ...]:
    """Sale windows running or starting in the next ``weeks`` that reach this shop.

    A French soldes says nothing about a Latvian shop's prices, so a window counts only
    for the EU as a whole, globally, or for the shop's own country.
    """
    markets = markets_for(country)
    return tuple(
        w for w in next_weeks(tuple(entries), today, category, weeks) if w.entry.market in markets
    )


@dataclass(frozen=True)
class Signals:
    """Everything the rules read about one product. Every field but the price may be absent.

    ``price`` is the price being judged: the wanted size's own where the shop prices sizes
    separately (``price_basis`` = ``size``), otherwise the listing's. ``windows`` are the
    calendar windows already filtered to this category and shop (:func:`relevant_windows`).
    """

    price: float
    today: date
    category: str = ""
    price_basis: str = LISTING
    budget: Budget | None = None
    ladder: LadderReading | None = None
    superseded: LadderReading | None = None
    successor: SuccessorNews | None = None
    discount: DiscountReading | None = None
    memory: PriceMemory | None = None
    windows: tuple[Window, ...] = ()
    delivered: LandedCost | None = None
    stock: StockDepth = field(default_factory=StockDepth)
    deadline: date | None = None
    country: str = ""  # where the shop ships from, e.g. "LV"
    horizon_weeks: int = HORIZON_WEEKS


@dataclass(frozen=True)
class Recommendation:
    """BUY, WAIT or WATCH, with its reasons in order: the deciding ones first."""

    action: str
    reasons: tuple[Reason, ...]
    until: str = ""  # WAIT: what to wait for
    until_date: date | None = None  # WAIT: when it starts, if dated
    alert_at: float | None = None  # WAIT/WATCH: the price to act at; None = not enough data
    decided_by: int = 1  # how many leading reasons decided it

    @property
    def confidence(self) -> str:
        """The deciding reason's confidence."""
        return self.reasons[0].confidence if self.reasons else NONE

    @property
    def headline(self) -> str:
        if self.action == BUY:
            return "Buy now"
        if self.action == WAIT:
            return f"Wait until {self.until}" if self.until else "Wait"
        if self.alert_at is not None:
            return f"Watch, alert at {_eur(self.alert_at)}"
        return "Watch"

    def line(self, reasons: int = 2) -> str:
        """One line for an email row: the headline and the reasons that decided it."""
        said = "; ".join(r.says for r in self.reasons[: max(1, min(reasons, self.decided_by))])
        return f"{self.headline}: {said}" if said else self.headline

    def to_dict(self) -> dict:
        return {
            "action": self.action,
            "headline": self.headline,
            "line": self.line(),
            "confidence": self.confidence,
            "until": self.until,
            "until_date": self.until_date.isoformat() if self.until_date else None,
            "alert_at": self.alert_at,
            "decided_by": self.decided_by,
            "reasons": [r.to_dict() for r in self.reasons],
        }


# Facts are listed in this order after the deciding reasons.
ORDER: tuple[str, ...] = (
    "stock",
    "deadline",
    "successor",
    "superseded",
    "generation",
    "ladder",
    "budget",
    "memory",
    "next-sale",
    "sale-now",
    "black-friday",
    "held-price",
    "prior-price",
    "discount",
    "delivered",
)


def recommend(s: Signals) -> Recommendation:
    """BUY, WAIT or WATCH for one product, with the reasons that decided it. Pure."""
    facts = _facts(s)
    band = s.budget.band(s.price) if s.budget is not None and s.budget.known else ""
    rung = s.ladder.rung if s.ladder is not None else NOT_ENOUGH_DATA
    alert = _alert(s, band)
    deadline = _live_deadline(s)
    # A deadline takes a wait off the table; it does not decide the price. Once it has,
    # the remaining rules decide: an acceptable price is a buy, a deadline days away is a
    # buy, and anything else is watched at the alert price.
    ruled_out = False

    if s.stock.wanted is False:
        return _made(WATCH, facts, ["stock"])
    if band == OVER:
        return _made(WATCH, facts, ["budget", "ladder"], alert_at=alert)

    market_ok = rung in (CANT_MISS, GOOD)
    household_ok = band == MUST_BUY
    memory_ok = rung == NOT_ENOUGH_DATA and band != ABOVE_GOOD and _at_memory_low(s)
    acceptable = market_ok or household_ok or memory_ok
    why_ok = "ladder" if market_ok else "budget" if household_ok else "memory"

    if s.successor is not None:
        superseded = s.superseded
        if superseded is not None and superseded.rung in (CANT_MISS, GOOD):
            # Already at the price the clearance usually brings: nothing to wait for.
            acceptable, why_ok = True, "superseded"
        elif deadline is not None and _days_to(deadline, s.today) <= s.horizon_weeks * 7:
            # The clearance has no date, so a deadline inside the horizon rules it out.
            facts["deadline"] = _deadline_reason(s, "no time to wait for the clearance")
            ruled_out = True
        else:
            good = superseded.ceiling(GOOD) if superseded is not None else None
            wait_alert = _below(_cap(good, s.budget), s.price)
            if s.stock.scarce and acceptable:
                return _made(BUY, facts, ["stock", why_ok, "successor"])
            _at_risk(facts, s.stock)
            return _made(
                WAIT,
                facts,
                ["successor", "superseded" if "superseded" in facts else "generation", *_risk(s)],
                until=f"{s.successor.replaces} clears",
                alert_at=wait_alert,
            )

    if acceptable:
        lead = ["deadline", why_ok] if ruled_out else [why_ok]
        if s.stock.scarce or (s.stock.asked and s.stock.wanted is None):
            lead.append("stock")
        if "black-friday" in facts:
            lead.append("black-friday")
        return _made(BUY, facts, lead)

    priced_by = "ladder" if rung != NOT_ENOUGH_DATA or band == "" else "budget"
    if band == GOOD_OFFER and rung == NOT_ENOUGH_DATA and s.stock.scarce:
        return _made(BUY, facts, ["budget", "stock"])
    if deadline is not None and _days_to(deadline, s.today) <= DEADLINE_SOON_DAYS:
        facts["deadline"] = _deadline_reason(s, "no time to watch for a lower price")
        return _made(BUY, facts, ["deadline", priced_by])

    target = None if "held-price" in facts else _next_sale(s, alert)
    if target is not None:
        if deadline is not None and target.start + timedelta(days=DEADLINE_MARGIN_DAYS) > deadline:
            facts["deadline"] = _deadline_reason(s, f"{target.entry.name} starts too late")
            ruled_out = True
        else:
            facts["next-sale"] = _sale_reason(target, s.today, target=True)
            _at_risk(facts, s.stock)
            return _made(
                WAIT,
                facts,
                [priced_by, "next-sale", *_risk(s)],
                until=f"{target.entry.name} ({target.when(s.today)})",
                until_date=target.start,
                alert_at=alert,
            )
    elif _upcoming_sale(s) is not None and "held-price" not in facts and alert is not None:
        facts["next-sale"] = replace(
            facts["next-sale"],
            says=f"{facts['next-sale'].says}, not enough to reach {_eur(alert)}",
            leans=WATCH,
        )
    why_not_wait = "deadline" if ruled_out else "held-price" if "held-price" in facts else "next-sale"
    return _made(WATCH, facts, [priced_by, why_not_wait], alert_at=alert)


def _live_deadline(s: Signals) -> date | None:
    """The deadline, unless it has passed: a stale deadline in config decides nothing."""
    return s.deadline if s.deadline is not None and s.deadline >= s.today else None


def _risk(s: Signals) -> list[str]:
    """The stock reason, when the wanted size may sell out before the wait is over."""
    return ["stock"] if s.stock.scarce else []


def _at_risk(facts: dict[str, Reason], stock: StockDepth) -> None:
    """Word a scarce wanted size as the risk of waiting."""
    if stock.scarce and "stock" in facts:
        facts["stock"] = replace(
            facts["stock"], says=f"{facts['stock'].says}: it may sell out first", leans=BUY
        )


def _made(
    action: str,
    facts: dict[str, Reason],
    lead: list[str],
    *,
    until: str = "",
    until_date: date | None = None,
    alert_at: float | None = None,
) -> Recommendation:
    """The recommendation: the deciding reasons first, then every other fact in order."""
    chosen = [code for code in dict.fromkeys(lead) if code in facts]
    rest = [code for code in ORDER if code in facts and code not in chosen]
    return Recommendation(
        action=action,
        reasons=tuple(facts[code] for code in [*chosen, *rest]),
        until=until,
        until_date=until_date,
        alert_at=alert_at,
        decided_by=max(1, len(chosen)),
    )


def _alert(s: Signals, band: str) -> float | None:
    """The price to act at: the ladder's good rung, else the household's next threshold.

    Capped at the household ceiling, and only ever below today's price. None when neither
    is known: an alert price is never computed from a percentage or a guess, and the
    ceiling alone is a limit, not a price worth waiting for.
    """
    if s.ladder is not None and s.ladder.enough:
        price = s.ladder.ceiling(GOOD)
    elif s.budget is not None:
        price = s.budget.alert_for(band)
    else:
        price = None
    return _below(_cap(price, s.budget), s.price)


def _cap(price: float | None, budget: Budget | None) -> float | None:
    """``price`` capped at the household ceiling; None stays None."""
    if price is None:
        return None
    ceiling = budget.never_above if budget is not None else None
    return min(price, ceiling) if ceiling is not None else price


def _below(alert: float | None, price: float) -> float | None:
    """An alert at or above today's price would fire at once, so it is no alert."""
    return alert if alert is not None and alert < price - _CENT else None


def _days_to(day: date, today: date) -> int:
    return (day - today).days


def _upcoming_sale(s: Signals) -> Window | None:
    """The first sale ahead with a recorded depth that our log does not rule out."""
    return next(iter(_sales_ahead(s)), None)


def _sales_ahead(s: Signals) -> list[Window]:
    last = s.today + timedelta(weeks=s.horizon_weeks)
    return [
        w
        for w in sorted(s.windows, key=lambda w: w.start)
        if s.today < w.start <= last
        and not _excluded(w, s.category)
        and w.entry.depth.high is not None
    ]


def _next_sale(s: Signals, alert: float | None) -> Window | None:
    """The first sale ahead worth waiting for, or None.

    It must start after today and within the horizon, have a recorded depth, not be an
    event our log found not worth waiting for (Black Friday for boots), and its deepest
    usual cut must be able to bring the price to the alert price. Without an alert price
    there is nothing to wait for.
    """
    if alert is None:
        return None
    for window in _sales_ahead(s):
        deepest = window.entry.depth.high
        if deepest is not None and s.price * (1 - deepest / 100.0) <= alert + _CENT:
            return window
    return None


def _excluded(window: Window, category: str) -> bool:
    return window.entry.id in BLACK_FRIDAY.calendar_ids and category in BLACK_FRIDAY.categories


def _at_memory_low(s: Signals) -> bool:
    """At this boot's lowest price across shops for weeks, and below its usual price."""
    memory = s.memory
    return bool(
        memory is not None
        and memory.enough_history
        and memory.span_days >= HELD_MIN_DAYS
        and memory.is_lowest
        and memory.above_median is not None
        and memory.above_median < -_CENT
    )


def _held(s: Signals) -> tuple[float, int] | None:
    """``(price, days)`` when this listing has shown only today's price for weeks."""
    listing = s.memory.listing if s.memory is not None else None
    if (
        listing is None
        or not listing.enough_history
        or listing.low is None
        or listing.high is None
        or listing.span_days < HELD_MIN_DAYS
    ):
        return None
    if listing.high - listing.low > _CENT or abs(s.price - listing.low) > _CENT:
        return None
    return s.price, int(listing.span_days)


# ------------------------------------------------------------------------------ facts


def _facts(s: Signals) -> dict[str, Reason]:
    """Every reason the signals support, keyed by code, before any is chosen to decide."""
    facts: dict[str, Reason] = {}
    for reason in (
        _stock_reason(s.stock),
        _deadline_fact(s),
        _successor_reason(s.successor),
        *_superseded_reasons(s),
        _ladder_reason(s.ladder),
        _budget_reason(s),
        _memory_reason(s.memory),
        _no_sale_reason(s),
        _sale_now_reason(s),
        _black_friday_reason(s),
        _held_reason(s),
        *_discount_reasons(s.discount),
        _delivered_reason(s.price, s.delivered),
    ):
        if reason is not None:
            facts[reason.code] = reason
    return facts


def _stock_reason(stock: StockDepth) -> Reason | None:
    left = stock.in_stock
    of = f" of {stock.listed}" if stock.listed is not None else ""
    plural = "" if left == 1 and not of else "s"
    page = "read from the shop's own size list"
    if not stock.asked:
        if left is None:
            return None
        return Reason("stock", f"{left}{of} size{plural} in stock", HIGH, page)
    if stock.wanted is None:
        return Reason(
            "stock",
            "your size: not published here, so check it on the page",
            NONE,
            "the page states no per-size stock",
        )
    if stock.wanted is False:
        return Reason("stock", "your size is sold out here", HIGH, page, leans=WATCH)
    if stock.scarce:
        return Reason(
            "stock", f"only {left}{of} size{plural} left, yours among them", HIGH, page, leans=BUY
        )
    return Reason("stock", f"your size is in stock ({left}{of} sizes left)", HIGH, page)


def _deadline_fact(s: Signals) -> Reason | None:
    if s.deadline is None:
        return None
    days = _days_to(s.deadline, s.today)
    when = "has passed" if days < 0 else "is today" if days == 0 else f"is in {days} days"
    return Reason("deadline", f"needed by {_day(s.deadline)}, which {when}", HIGH, "your deadline")


def _deadline_reason(s: Signals, why: str) -> Reason:
    assert s.deadline is not None
    return Reason(
        "deadline",
        f"needed by {_day(s.deadline)}: {why}",
        HIGH,
        f"your deadline, with {DEADLINE_MARGIN_DAYS} days allowed for delivery",
        leans=BUY,
    )


def _successor_reason(news: SuccessorNews | None) -> Reason | None:
    if news is None:
        return None
    seen = f" {_day(news.seen)}" if news.seen else ""
    before = f" The catalogue had it as {news.evidence}." if news.evidence else ""
    return Reason(
        "successor",
        f"successor {news.name} seen{seen}",
        HIGH,
        f"first listed at a tracked shop{seen}: {news.replaces} will now clear.{before}",
        news.source,
        leans=WAIT,
    )


def _superseded_reasons(s: Signals) -> list[Reason]:
    if s.successor is None:
        return []
    ladder = s.superseded
    if ladder is not None and ladder.enough:
        low, good = ladder.rung_named(CANT_MISS), ladder.rung_named(GOOD)
        assert low is not None and good is not None
        at_good = ladder.rung in (CANT_MISS, GOOD)
        says = (
            f"already where superseded {ladder.noun} clear (≤ {_eur(good.ceiling)}, p25)"
            if at_good
            else f"superseded {ladder.noun} cleared at ≤ {_eur(low.ceiling)} (p10)"
        )
        note = f"; {ladder.basis_note}" if ladder.basis_note else ""
        return [
            Reason(
                "superseded",
                says,
                MEDIUM,
                f"{ladder.label}: {low.evidence} ≤ {_eur(low.ceiling)}, {good.evidence} "
                f"≤ {_eur(good.ceiling)}; {ladder.placement}{note}",
                leans=BUY if at_good else WAIT,
            )
        ]
    missing = ladder.reason if ladder is not None else "not enough data"
    return [
        Reason(
            "generation",
            GENERATION.says,
            LOW,
            f"a lesson from one season; the superseded ladder for its class: {missing}",
            GENERATION.source,
            leans=WAIT,
        )
    ]


_RUNG_SAYS = {
    CANT_MISS: ("can't-miss rung", BUY),
    GOOD: ("good rung", BUY),
    NORMAL: ("a normal sale price, not a deal", WATCH),
    ABOVE_MEDIAN: ("above the usual", WATCH),
}


def _ladder_reason(ladder: LadderReading | None) -> Reason:
    if ladder is None:
        return Reason("ladder", "price ladder: not enough data (no market data)", NONE)
    if not ladder.enough:
        reason = ladder.reason or "not enough data"
        return Reason("ladder", f"price ladder: {reason}", NONE, ladder.label)
    words, leans = _RUNG_SAYS[ladder.rung]
    cited = ladder.rung_named(ladder.rung) or ladder.rung_named(NORMAL)
    assert cited is not None
    if ladder.rung == ABOVE_MEDIAN:
        says = f"{words} {_eur(cited.ceiling)} ({ladder.cite(cited.name)})"
    else:
        says = f"{words} ({ladder.cite(cited.name)})"
    note = f"; {ladder.basis_note}" if ladder.basis_note else ""
    return Reason(
        "ladder", says, MEDIUM, f"{ladder.placement}; {ladder.label}{note}", leans=leans
    )


_BAND_SAYS = {
    MUST_BUY: ("within your must-buy price", "must_buy", BUY),
    GOOD_OFFER: ("within your good-offer price", "good_offer", ""),
    WITHIN: ("within your budget", "never_above", ""),
    ABOVE_GOOD: ("above your good-offer price", "good_offer", WATCH),
    OVER: ("over your ceiling", "never_above", WATCH),
}


def _budget_reason(s: Signals) -> Reason | None:
    if s.budget is None or not s.budget.known:
        return None
    band = s.budget.band(s.price)
    words, attr, leans = _BAND_SAYS[band]
    edge = getattr(s.budget, attr)
    if edge is None and band == ABOVE_GOOD:
        edge = s.budget.must_buy
        words = "above your must-buy price"
    says = f"{words} ({_eur(edge)})"
    if band == GOOD_OFFER and s.budget.must_buy is not None:
        says += f", not yet your must-buy ({_eur(s.budget.must_buy)})"
    return Reason("budget", says, HIGH, "your own price thresholds", leans=leans)


def _memory_reason(memory: PriceMemory | None) -> Reason | None:
    if memory is None:
        return None
    if not memory.enough_history:
        return Reason(
            "memory",
            "price memory: not enough history yet",
            NONE,
            f"{memory.observations} sighting(s) over {int(memory.span_days)} day(s) of this boot",
        )
    days = int(memory.span_days)
    evidence = f"{memory.observations} sightings of this boot at every tracked shop over {days} days"
    if memory.median is not None:
        evidence += f"; usual {_eur(memory.median)}"
    if memory.is_lowest:
        below = ""
        if memory.median is not None and (memory.above_median or 0.0) < -_CENT:
            below = f", below its usual {_eur(memory.median)}"
        return Reason(
            "memory",
            f"cheapest this boot has been in {days} days, all shops{below}",
            MEDIUM,
            evidence,
            leans=BUY,
        )
    gap = memory.above_low or 0.0
    if gap >= 1 and memory.low is not None:
        return Reason(
            "memory",
            f"{_eur(round(gap))} above this boot's {days}-day low ({_eur(memory.low)})",
            MEDIUM,
            evidence,
            leans=WATCH,
        )
    return None


def _no_sale_reason(s: Signals) -> Reason:
    """The calendar's next sale for this shop, as a fact; the decision may cite it."""
    upcoming = _upcoming_sale(s)
    if upcoming is not None:
        return _sale_reason(upcoming, s.today)
    return Reason(
        "next-sale",
        f"no dated sale ahead for this shop in {s.horizon_weeks} weeks",
        NONE,
        "data/market/calendar.yaml: no window with a recorded depth for this category and "
        "the shop's market",
    )


def _sale_reason(window: Window, today: date, *, target: bool = False) -> Reason:
    """A sale window as a reason. As the thing to wait for, the headline already names it."""
    entry = window.entry
    prov = entry.provenance
    where = f"{entry.name}, {window.when(today)}"
    says = _usually(entry) if target else f"next: {where}, {_usually(entry)}"
    return Reason(
        "next-sale",
        says,
        _confidence(prov.evidence),
        f"{where}: {entry.depth.says}; sale calendar ({prov.evidence_word}, last verified "
        f"{prov.last_verified.isoformat()})",
        prov.source,
        leans=WAIT if target else "",
    )


def _usually(entry: Entry) -> str:
    """A window's recorded depth as a short range: "usually −20…50%"."""
    low, high = entry.depth.low, entry.depth.high
    if high is None:
        return entry.depth.says
    if low is None or abs(high - low) < _CENT:
        return f"usually −{high:g}%"
    return f"usually −{low:g}…{high:g}%"


def _sale_now_reason(s: Signals) -> Reason | None:
    running = [
        w
        for w in s.windows
        if w.start <= s.today <= (w.end or w.start)
        and w.entry.depth.high is not None
        and not _excluded(w, s.category)
    ]
    if not running:
        return None
    window = running[0]
    entry, prov = window.entry, window.entry.provenance
    return Reason(
        "sale-now",
        f"now: {entry.name}, {entry.depth.says}",
        _confidence(prov.evidence),
        f"sale calendar ({prov.evidence_word}, {window.when(s.today)})",
        prov.source,
    )


def _black_friday_reason(s: Signals) -> Reason | None:
    last = s.today + timedelta(weeks=s.horizon_weeks)
    ahead = any(_excluded(w, s.category) and s.today < w.start <= last for w in s.windows)
    if not ahead:
        return None
    return Reason(
        "black-friday",
        BLACK_FRIDAY.says,
        LOW,
        "a lesson from one season of our own log: 21% of those boots set a new low; the low "
        "usually came in October or mid-November, and the log shows whether it already has",
        BLACK_FRIDAY.source,
        leans=BUY,
    )


def _held_reason(s: Signals) -> Reason | None:
    held = _held(s)
    if held is None:
        return None
    price, days = held
    local = f"; {HELD_PRICES.says}" if s.country.upper() == "LV" else ""
    return Reason(
        "held-price",
        f"{_eur(price)} here for {days} days: this shop has not moved the price",
        MEDIUM,
        f"this listing's own prices in our log{local}",
        HELD_PRICES.source if local else "",
        leans=WATCH,
    )


def _discount_reasons(reading: DiscountReading | None) -> list[Reason]:
    if reading is None:
        return []
    found: list[Reason] = []
    if reading.prior_low is not None:
        low = _eur(reading.prior_low)
        label = f"the shop's own words: “{reading.prior_label}”" if reading.prior_label else "printed by the shop"
        if reading.no_lawful_reduction:
            says = f"not a reduction: not below the shop's 30-day low {low}"
        else:
            says = f"−{reading.legal_pct:.0f}% vs the shop's 30-day low {low}"
        found.append(Reason("prior-price", says, HIGH, label))
    if reading.usual is not None and (reading.observed_pct or 0.0) >= MATERIAL_PCT:
        found.append(
            Reason(
                "discount",
                f"−{reading.observed_pct:.0f}% vs its usual {_eur(reading.usual)} here",
                MEDIUM,
                f"this listing's median in our log over {int(reading.usual_days or 0)} days",
            )
        )
    elif reading.claimed_was is not None:
        claim = f"the shop says “was {_eur(reading.claimed_was)}”"
        if reading.verdict == FAKE:
            checked = HIGH if reading.prior_low is not None else MEDIUM
            found.append(
                Reason("discount", f"{claim}: not a real markdown", checked, "checked against its own prices")
            )
        else:
            found.append(Reason("discount", f"{claim}: unverified", NONE, "nothing we hold can check it"))
    return found


def _delivered_reason(price: float, cost: LandedCost | None) -> Reason | None:
    if cost is None:
        return None
    if cost.undetermined or cost.total is None:
        phrase = cost.phrase()
        return Reason(
            "delivered",
            phrase if phrase.startswith("delivered") else f"delivered: {phrase}",
            NONE,
            cost.breakdown() + (f"; unknown: {', '.join(cost.unknowns)}" if cost.unknowns else ""),
        )
    if abs(cost.total - price) <= _CENT:
        return Reason("delivered", f"{_eur(cost.total)} delivered", HIGH, cost.breakdown())
    return Reason(
        "delivered", f"{_eur(cost.total)} delivered ({cost.breakdown()})", HIGH, "; ".join(cost.assumptions)
    )


def _confidence(evidence: str) -> str:
    """A calendar evidence tag as a confidence: the weakest of its parts decides."""
    ranks = {"T": HIGH, "V": HIGH, "P": HIGH, "calc": HIGH, "S": MEDIUM, "Own": MEDIUM}
    order = (HIGH, MEDIUM, LOW)
    parts = [ranks.get(tag, LOW) for tag in evidence.split("/") if tag in EVIDENCE] or [LOW]
    return max(parts, key=order.index)


def _day(day: date) -> str:
    return f"{day.day} {_MONTHS[day.month - 1]} {day.year}"


def _eur(value: float | None) -> str:
    if value is None:
        return "unknown"
    return f"€{value:,.0f}" if abs(value - round(value)) < _CENT else f"€{value:,.2f}"
