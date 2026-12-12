"""Price ladder: what counts as normal, good and can't-miss, read from our own prices.

The research chapter on boots (docs/market/03-football-boots.md §4) sets its ladder by
hand. It says "good" for an adult Elite is €135–165 and "can't-miss" is ≤ €120. Those
numbers are informed guesses from snapshots. This module derives the same rungs from what
the shops we watch actually charged:

* **can't-miss**: at or below the 10th percentile. Nine prices in ten were higher.
* **good**: at or below the 25th percentile.
* **normal**: at or below the median. A typical sale price, nothing more.
* anything above the median is **high**.

Every rung cites its evidence, e.g. "p10 of 1,156 daily listing prices over 94 days".
Below a minimum count, day span or number of distinct boots, the answer is **not enough
data**, never a guess and never a silent fall-back to a broader class. The caller decides
whether a broader ladder is acceptable, and says so.

What the ladder is not:

* **Not a budget.** A household's ceilings (``price.never_above`` in config) still decide.
  The ladder says where a price sits in the market. The config says what this family pays.
* **Not two kinds of price at once.** A ladder is built on one price basis
  (:data:`~dealscout.marketlog.BASES`). The default, ``listing``, is the lowest price a
  listing showed that day, which for a shop that prices sizes separately is its cheapest
  size and may belong to a size nobody here wears. ``size`` is the own price of a size
  the logging hunt asked for (roadmap 0.5). Pooling them would let one kind pass for the
  other, so :attr:`Ladder.basis_note` says on every ladder which one it is.

It is pure. It reads :class:`~dealscout.marketlog.Rollup` histograms, which merge exactly
across months, shops and boot identities, and it touches no file except through
:func:`load_book`.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

from . import catalogue as catalogue_module
from .catalogue import ADULT_FLAGSHIP, JUNIOR_FLAGSHIP, TAKEDOWN, Catalogue
from .marketlog import (
    LISTING,
    SIZE,
    UNKNOWN,
    Rollup,
    generation_status,
    key_attrs,
    load_rollups,
)

CANT_MISS = "cant-miss"
GOOD = "good"
NORMAL = "normal"
HIGH = "high"
NOT_ENOUGH_DATA = "not-enough-data"

#: Rung name and the percentile that is its ceiling, cheapest first.
RUNG_PERCENTILES: tuple[tuple[str, int], ...] = ((CANT_MISS, 10), (GOOD, 25), (NORMAL, 50))

#: The pooled class: every generation status of a tier together.
ANY = "any"
#: ``LadderClass.brand`` for a class pooling every brand.
ALL_BRANDS = ""

# Floors below which a ladder says "not enough data". A 10th percentile needs enough
# prices beneath it to mean something: with 50 daily prices, p10 is the 5th cheapest.
# A month is the shortest span that cannot be a single sale weekend. Two distinct boot
# models stop one boot's price from passing for a whole class's, and two shops stop one
# shop's price list from passing for a market.
MIN_OBSERVATIONS = 50
MIN_SPAN_DAYS = 28
MIN_MODELS = 2
MIN_SHOPS = 2
DEFAULT_MONTHS = 6

#: What each price basis means, printed with every ladder built on it.
BASIS_NOTES: dict[str, str] = {
    LISTING: (
        "listing price: the lowest price a listing showed that day, one price per listing "
        "per day, pooled across shops and colourways. Where a shop prices sizes separately "
        "this is its cheapest size, which may be a size nobody here wears."
    ),
    SIZE: (
        "own-size price: the price of a size the logging hunt asked for, read with that "
        "size's own stock (roadmap 0.5), one price per listing per day. Which sizes is not "
        "published."
    ),
}
_BASIS_WORDS = {LISTING: "listing", SIZE: "own-size"}

_CENT = 0.005
_TIER_WORDS = {ADULT_FLAGSHIP: "adult flagship", JUNIOR_FLAGSHIP: "junior flagship"}
_BRAND_WORDS = {"adidas": "adidas", "new balance": "New Balance"}


@dataclass(frozen=True, order=True)
class LadderClass:
    """Which boots are priced together: brand × tier × generation status × audience.

    Takedowns also carry their rung, because a Club boot at €60 and a Pro boot at €180 are
    not one market. ``status`` is :data:`ANY` for every generation of a tier together.
    ``brand`` is :data:`ALL_BRANDS` for every brand together. Brand matters: a Puma
    Ultimate (RRP €200–240) clears at prices a Nike Elite (RRP €250–320) never reaches, so
    pooling them would make a Nike price look worse than it is.
    """

    brand: str
    tier: str
    status: str
    audience: str = ""
    rung: str = ""

    @property
    def label(self) -> str:
        if self.tier == TAKEDOWN:
            rung = self.rung if self.rung and self.rung != UNKNOWN else "unknown-rung"
            tier = f"{rung} takedown"
            if self.audience:
                tier = f"{self.audience} {tier}"
        else:
            tier = _TIER_WORDS.get(self.tier, self.tier)
        status = {ANY: "all generations", UNKNOWN: "generation unknown"}.get(
            self.status, f"{self.status} generation"
        )
        brand = _BRAND_WORDS.get(self.brand, self.brand.title()) if self.brand else "all brands"
        return f"{brand} · {tier} · {status}"


def classes_of(key: str, catalogue: Catalogue | None) -> tuple[LadderClass, ...]:
    """Every class a boot identity prices into, most specific first. Empty if unclassified.

    Brand and generation status, then brand and every generation, then every brand with
    the status, then every brand and every generation.
    """
    attrs = key_attrs(key)
    tier = attrs.get("tier", "")
    if tier not in (ADULT_FLAGSHIP, JUNIOR_FLAGSHIP, TAKEDOWN):
        return ()
    if tier == TAKEDOWN:
        audience = attrs.get("audience", "")
        rung = attrs.get("rung") or UNKNOWN
    else:
        audience = "junior" if tier == JUNIOR_FLAGSHIP else "adult"
        rung = ""
    brand = attrs.get("brand", "")
    status = generation_status(catalogue, brand, attrs.get("silo", ""), attrs.get("generation", ""))
    specific = LadderClass(brand=brand, tier=tier, status=status, audience=audience, rung=rung)
    return (
        specific,
        replace(specific, status=ANY),
        replace(specific, brand=ALL_BRANDS),
        replace(specific, brand=ALL_BRANDS, status=ANY),
    )


@dataclass(frozen=True)
class Rung:
    """One rung: its name, the percentile it sits at, the price, and the evidence."""

    name: str
    percentile: int
    ceiling: float
    evidence: str


@dataclass(frozen=True)
class Placement:
    """Where one price sits on a ladder, and why."""

    rung: str  # CANT_MISS | GOOD | NORMAL | HIGH | NOT_ENOUGH_DATA
    evidence: str


@dataclass(frozen=True)
class Ladder:
    """The rungs for one class, or the reason there are none.

    ``rungs`` is empty exactly when ``enough_data`` is False, so a caller cannot read a
    ceiling the data does not support.
    """

    cls: LadderClass
    observations: int  # daily prices: one per listing per day
    span_days: int
    first_day: date | None
    last_day: date | None
    shops: int
    models: int  # distinct boot models: brand · line · generation · tier
    months: tuple[str, ...]
    enough_data: bool
    reason: str = ""
    rungs: tuple[Rung, ...] = ()
    basis: str = LISTING

    @property
    def basis_note(self) -> str:
        """What this ladder's prices are, in words."""
        return BASIS_NOTES.get(self.basis, self.basis)

    def rung(self, name: str) -> Rung | None:
        """The named rung, or None when the ladder has no rungs."""
        return next((r for r in self.rungs if r.name == name), None)

    def place(self, price: float) -> Placement:
        """Which rung a price reaches. The cheapest rung it qualifies for wins."""
        if not self.enough_data:
            return Placement(NOT_ENOUGH_DATA, self.reason)
        for rung in self.rungs:
            if price <= rung.ceiling + _CENT:
                return Placement(
                    rung.name,
                    f"{_eur(price)} is at or below {_eur(rung.ceiling)}, the {rung.evidence}",
                )
        top = self.rungs[-1]
        return Placement(HIGH, f"{_eur(price)} is above {_eur(top.ceiling)}, the {top.evidence}")


def percentile(histogram: Sequence[tuple[float, int]], p: float) -> float:
    """The nearest-rank percentile of a ``(price, count)`` histogram.

    Nearest rank returns a price that was actually observed. An interpolated "€121.37"
    would be a price nobody charged.
    """
    total = sum(count for _, count in histogram)
    if total <= 0:
        raise ValueError("percentile of an empty histogram")
    rank = max(1, math.ceil(p / 100.0 * total))
    seen = 0
    for price, count in sorted(histogram):
        seen += count
        if seen >= rank:
            return price
    return max(price for price, _ in histogram)


def merge(histograms: Iterable[Iterable[tuple[float, int]]]) -> tuple[tuple[float, int], ...]:
    """Add histograms together. Exact, because each is a count of observed prices."""
    merged: dict[float, int] = {}
    for histogram in histograms:
        for price, count in histogram:
            merged[price] = merged.get(price, 0) + count
    return tuple(sorted(merged.items()))


def trailing_months(as_of: str, count: int = DEFAULT_MONTHS) -> tuple[str, ...]:
    """The ``count`` months ending at ``as_of`` (``YYYY-MM``), oldest first."""
    year, month = (int(part) for part in as_of.split("-"))
    months = []
    for _ in range(max(1, count)):
        months.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return tuple(reversed(months))


def build(
    rows: Iterable[Rollup],
    catalogue: Catalogue | None,
    *,
    months: Iterable[str] | None = None,
    basis: str = LISTING,
    min_observations: int = MIN_OBSERVATIONS,
    min_span_days: int = MIN_SPAN_DAYS,
    min_models: int = MIN_MODELS,
    min_shops: int = MIN_SHOPS,
) -> dict[LadderClass, Ladder]:
    """A ladder for every class the rollups reach, on one price ``basis``.

    Restricted to ``months`` if given. Rollups on any other basis are left out, never
    pooled in. Each rollup feeds all four of its classes (see :func:`classes_of`).
    """
    wanted = frozenset(months) if months is not None else None
    grouped: dict[LadderClass, list[Rollup]] = {}
    for row in rows:
        if row.basis != basis or (wanted is not None and row.month not in wanted):
            continue
        for cls in classes_of(row.key, catalogue):
            grouped.setdefault(cls, []).append(row)
    return {
        cls: _ladder(cls, members, basis, min_observations, min_span_days, min_models, min_shops)
        for cls, members in sorted(grouped.items())
    }


def _ladder(
    cls: LadderClass,
    rows: Sequence[Rollup],
    basis: str,
    min_observations: int,
    min_span_days: int,
    min_models: int,
    min_shops: int,
) -> Ladder:
    histogram = merge(row.prices for row in rows)
    observations = sum(count for _, count in histogram)
    first_day = min(row.first_day for row in rows)
    last_day = max(row.last_day for row in rows)
    span_days = (last_day - first_day).days
    models = len({model_of(row.key) for row in rows})
    shops = len({row.shop for row in rows})
    base = Ladder(
        cls=cls,
        observations=observations,
        span_days=span_days,
        first_day=first_day,
        last_day=last_day,
        shops=shops,
        models=models,
        months=tuple(sorted({row.month for row in rows})),
        enough_data=False,
        basis=basis,
    )

    shortfalls = []
    if observations < min_observations:
        shortfalls.append(f"{observations:,} daily prices (needs {min_observations:,})")
    if span_days < min_span_days:
        shortfalls.append(f"{span_days} days of data (needs {min_span_days})")
    if models < min_models:
        shortfalls.append(f"{models} boot model{'' if models == 1 else 's'} (needs {min_models})")
    if shops < min_shops:
        shortfalls.append(f"{shops} shop{'' if shops == 1 else 's'} (needs {min_shops})")
    if shortfalls:
        return replace(base, reason="not enough data: " + "; ".join(shortfalls))

    unit = f"daily {_BASIS_WORDS.get(basis, basis)} prices"
    rungs = tuple(
        Rung(
            name=name,
            percentile=p,
            ceiling=percentile(histogram, p),
            evidence=f"p{p} of {observations:,} {unit} over {span_days} days",
        )
        for name, p in RUNG_PERCENTILES
    )
    return replace(base, enough_data=True, rungs=rungs)


def model_of(key: str) -> tuple[str, str, str, str]:
    """The boot model a key belongs to: brand · line · generation · tier.

    The floor counts models, not key strings. One boot can be logged under its legacy
    six-field key and its current nine-field key, or as FG and AG, and none of those may
    pass for a second boot. Counting coarsely can only make the floor stricter.
    """
    attrs = key_attrs(key)
    return (
        attrs.get("brand", ""),
        attrs.get("silo", ""),
        attrs.get("generation", ""),
        attrs.get("tier", ""),
    )


def ladder_for(
    book: Mapping[LadderClass, Ladder], key: str, catalogue: Catalogue | None
) -> Ladder | None:
    """The ladder of a boot identity's *most specific* class, or None if the book has none.

    Deliberately no fall-back to a pooled class. A superseded Nike boot measured against
    every generation's prices, or every brand's, is a different question. A caller who
    wants that answer takes the broader class from :func:`classes_of` and labels it.
    """
    classes = classes_of(key, catalogue)
    return book.get(classes[0]) if classes else None


def load_book(
    journal_dir: Path,
    catalogue: Catalogue | None = None,
    *,
    as_of: str | None = None,
    months: int = DEFAULT_MONTHS,
    basis: str = LISTING,
) -> dict[LadderClass, Ladder]:
    """The ladder book from the journal's stored rollups, over the trailing ``months``.

    One price ``basis`` per book. ``as_of`` defaults to the newest month the rollups hold.
    ``catalogue`` defaults to the football-boot catalogue, which is the only category the
    log observes today.
    """
    rows = load_rollups(journal_dir / "rollups")
    if not rows:
        return {}
    catalogue = catalogue if catalogue is not None else catalogue_module.load("football_boots")
    as_of = as_of or max(row.month for row in rows)
    return build(rows, catalogue, months=trailing_months(as_of, months), basis=basis)


def _eur(value: float) -> str:
    return f"€{value:,.0f}" if abs(value - round(value)) < _CENT else f"€{value:,.2f}"
