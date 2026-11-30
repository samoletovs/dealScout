"""Market journal: what the market did, week by week, and a monthly lesson.

Roadmap 2.1. The first issue of this journal was written by hand (roadmap §3.1, 29 Nov
2026). This module turns that analysis into code so that it repeats every week and every
month, and so that next year's calendar can say "last year Pro:Direct started 15 days
early" from a record rather than from memory.

Weekly events, derived from the daily table (:mod:`dealscout.marketlog`):

* **markdown waves**: per shop per day, how many listings were cut by more than the
  tolerance, by what median depth, and whether that amounts to a wave;
* **new lows**: a boot identity priced below its lowest earlier price, anywhere;
* **in-size stock**: a listing going out of stock, or coming back, in the sizes the
  logging hunt watches. The sizes themselves are never written: they belong to a person;
* **first sightings**: the first time a numbered generation appears in the record.

Every event is causal. It is computed only from data up to its own day, so recomputing a
past week with more history gives the same answer. Every price comparison is like with
like: a listing's series and a boot's lows are kept per price basis
(:data:`~dealscout.marketlog.BASES`), so the day a shop starts logging a size's own price
is never read as a price change.

The monthly lesson renders those events for one closed month. When the month holds a sale
window (Black Friday by default), it adds that window against the earlier lows, plus the
generation effect, the price ladder (:mod:`dealscout.ladder`) and the same month last year
when the record reaches back that far. Like §3.1, every lesson ends with its method and
caveats. A number without them would be the confident claim this project refuses.
"""

from __future__ import annotations

import json
import logging
from bisect import bisect_left
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from statistics import median

from .catalogue import ADULT_FLAGSHIP, JUNIOR_FLAGSHIP, Catalogue
from .ladder import (
    ALL_BRANDS,
    ANY,
    BASIS_NOTES,
    DEFAULT_MONTHS,
    Ladder,
    LadderClass,
    classes_of,
    merge,
    percentile,
    trailing_months,
)
from .ladder import build as build_ladder
from .marketlog import (
    BASES,
    LISTING,
    SIZE,
    UNKNOWN,
    Coverage,
    DailyPrice,
    Rollup,
    current_generations,
    generation_name,
    generation_status,
    generation_year,
    key_attrs,
    label,
    merge_stock,
    write_atomic,
)

logger = logging.getLogger(__name__)

#: "Same price" means within ±2%. A smaller move is rounding, a currency wobble or a
#: shipping-fee shuffle, not a decision by the shop.
TOLERANCE = 0.02
#: A wave is a shop-day on which the shop cut at least 10% of the listings it usually
#: shows, and at least 10 listings, and cut at least twice as many prices as it raised.
#: The share keeps a 40-listing shop comparable with a 500-listing one, and the count keeps
#: two cuts at a tiny shop from being called a wave.
WAVE_SHARE = 0.10
WAVE_MIN_CUTS = 10
#: "Usually" is the median listing count of the shop's previous seven observed days, or
#: the day's own count if that is higher. A partial read must not inflate the share: on
#: 11 Oct 2026 Pro:Direct was read at 116 of its usual ~413 listings, and its 18 cuts
#: were 16% of what was read but 4% of the shop.
USUAL_DAYS = 7
#: A day on which a shop also raised at least half as many prices as it cut is a
#: repricing, not a markdown wave. On 2 Sep 2026 Pro:Direct cut 62 prices and raised 34.
WAVE_CUTS_PER_RAISE = 2
#: The history a price must have before "new low" or "same as earlier low" means anything.
MIN_HISTORY_DAYS = 10
#: Everything is "first seen" on the record's first day. A generation counts as a first
#: sighting only once the record has been running this long.
WARMUP_DAYS = 14
#: Daily prices a generation needs before its median is quoted in the generation effect.
GENERATION_MIN_COUNT = 20

_EPSILON = 1e-9


def _moved(before: float, after: float, tolerance: float) -> bool:
    return abs(after - before) > tolerance * before + _EPSILON


def _series(daily: Iterable[DailyPrice]) -> dict[tuple[str, str], list[DailyPrice]]:
    """Each listing's daily prices on one price basis, oldest first.

    A listing whose shop starts pricing sizes separately (roadmap 0.5) begins a second
    series rather than continuing the first. A size's own price and the listing's
    cheapest-size price are different measurements, and comparing them would invent a
    price change on the day the basis changed.
    """
    grouped: dict[tuple[str, str], list[DailyPrice]] = {}
    for row in daily:
        grouped.setdefault((row.url, row.basis), []).append(row)
    for rows in grouped.values():
        rows.sort(key=lambda r: r.day)
    return grouped


def _by_listing(daily: Iterable[DailyPrice]) -> dict[str, list[DailyPrice]]:
    """Each listing's days, one row per day whatever its price basis, oldest first.

    For stock, which does not depend on how a price was read. A day held on both bases
    keeps its listing-price row, with the two days' stock statements merged.
    """
    days: dict[tuple[str, date], DailyPrice] = {}
    for row in daily:
        held = days.get((row.url, row.day))
        if held is not None:
            kept = held if held.basis == LISTING else row
            row = replace(kept, in_stock=merge_stock(held.in_stock, row.in_stock))
        days[(row.url, row.day)] = row
    grouped: dict[str, list[DailyPrice]] = {}
    for (url, _), row in sorted(days.items()):
        grouped.setdefault(url, []).append(row)
    return grouped


def _moves(daily: Iterable[DailyPrice], tolerance: float) -> list[tuple[DailyPrice, float]]:
    """Each day a listing's price moved, as ``(row, change)``; a cut's change is negative.

    A listing counts at most once a day, and one move once, whatever its price basis. A
    shop that publishes per-size prices only on its product pages gives a listing a
    size's own price on the runs that re-read the page and its listing price on the
    others, so the two series interleave. A series whose previous read is older than a
    move already counted for the listing would only catch up on that move, so it is not
    read that day. Each day's move is read on the listing price when that series has a
    usable previous read, otherwise on the own-size price, and always against the same
    series' previous read.
    """
    by_url: dict[str, dict[date, dict[str, DailyPrice]]] = {}
    for row in daily:
        by_url.setdefault(row.url, {}).setdefault(row.day, {})[row.basis] = row
    moves = []
    for days in by_url.values():
        last: dict[str, DailyPrice] = {}
        counted: date | None = None
        for day in sorted(days):
            today = days[day]
            basis = next(
                (
                    b
                    for b in BASES
                    if b in today and b in last and (counted is None or counted <= last[b].day)
                ),
                None,
            )
            if basis is not None:
                before, now = last[basis], today[basis]
                if _moved(before.price, now.price, tolerance):
                    moves.append((now, (now.price - before.price) / before.price))
                    counted = day
            last.update(today)
    return moves


# --------------------------------------------------------------------- markdown waves


@dataclass(frozen=True)
class ShopDay:
    """One shop on one day: what it listed, and what it cut or raised.

    ``since`` is the shop's previous observed day. When it is more than a day back, the
    cuts were *first seen* on ``day`` and may have happened on any day in between.
    """

    shop: str
    day: date
    listed: int
    cuts: int
    raises: int
    median_cut_pct: float | None
    wave: bool
    usual: int = 0  # the listings the shop usually shows: the wave's denominator
    since: date | None = None


def shop_days(
    daily: Iterable[DailyPrice],
    *,
    tolerance: float = TOLERANCE,
    wave_share: float = WAVE_SHARE,
    wave_min_cuts: int = WAVE_MIN_CUTS,
    usual_days: int = USUAL_DAYS,
    cuts_per_raise: int = WAVE_CUTS_PER_RAISE,
) -> list[ShopDay]:
    """Every shop-day with at least one cut or raise, sorted by ``(day, shop)``.

    A cut is a listing whose daily price fell by more than ``tolerance`` against the same
    listing's previous observed day, on the same price basis, and each listing is counted
    at most once a day (see :func:`_moves`). Raises are counted too, because a raise
    shortly before a sale is how a "was" price gets inflated, and because a day of many
    raises is a repricing rather than a markdown wave.
    """
    listed: dict[tuple[str, date], set[str]] = {}
    for row in daily:
        listed.setdefault((row.source, row.day), set()).add(row.url)
    cuts: dict[tuple[str, date], list[float]] = {}
    raises: dict[tuple[str, date], int] = {}
    for row, change in _moves(daily, tolerance):
        slot = (row.source, row.day)
        if change < 0:
            cuts.setdefault(slot, []).append(-change)
        else:
            raises[slot] = raises.get(slot, 0) + 1

    observed: dict[str, list[date]] = {}
    for shop, day in listed:
        observed.setdefault(shop, []).append(day)
    for days in observed.values():
        days.sort()

    result = []
    for slot in sorted(set(cuts) | set(raises), key=lambda s: (s[1], s[0])):
        shop, day = slot
        days = observed[shop]
        index = bisect_left(days, day)
        before = [len(listed[(shop, d)]) for d in days[max(0, index - usual_days) : index]]
        count_listed = len(listed[slot])
        usual = max(count_listed, round(median(before))) if before else count_listed
        depths = cuts.get(slot, [])
        count = len(depths)
        raised = raises.get(slot, 0)
        result.append(
            ShopDay(
                shop=shop,
                day=day,
                listed=count_listed,
                cuts=count,
                raises=raised,
                median_cut_pct=round(float(median(depths)) * 100, 1) if depths else None,
                wave=(
                    count >= wave_min_cuts
                    and count >= wave_share * usual
                    and count >= cuts_per_raise * raised
                ),
                usual=usual,
                since=days[index - 1] if index else None,
            )
        )
    return result


# --------------------------------------------------------------------------- new lows


@dataclass(frozen=True)
class NewLow:
    """A boot identity priced below its lowest earlier price, at any shop, on one basis."""

    key: str
    day: date
    price: float
    shop: str
    url: str
    previous_low: float
    previous_low_day: date | None  # None when the earlier low comes from an older rollup
    history_days: int
    basis: str = LISTING

    @property
    def drop_pct(self) -> float:
        return (self.previous_low - self.price) / self.previous_low * 100.0


def identity_days(
    daily: Iterable[DailyPrice],
) -> dict[tuple[str, str], dict[date, DailyPrice]]:
    """The cheapest listing of each boot identity on each day, per price basis, any shop."""
    result: dict[tuple[str, str], dict[date, DailyPrice]] = {}
    for row in daily:
        if not row.key:
            continue
        days = result.setdefault((row.key, row.basis), {})
        best = days.get(row.day)
        if best is None or (row.price, row.url) < (best.price, best.url):
            days[row.day] = row
    return result


def new_lows(
    daily: Iterable[DailyPrice],
    *,
    prior: Mapping[tuple[str, str], tuple[float, int]] | None = None,
    min_history_days: int = MIN_HISTORY_DAYS,
    tolerance: float = TOLERANCE,
) -> list[NewLow]:
    """Every day a boot identity went more than ``tolerance`` below its earlier low.

    Lows are kept per price basis: a listing price below an earlier own-size price may only
    be a cheaper size. ``prior`` carries ``(low, days)`` per ``(identity, basis)`` from
    rollups older than the daily table, so a low that predates the harvest still counts as
    the low to beat.
    """
    prior = prior or {}
    result = []
    for (key, basis), days in identity_days(daily).items():
        earlier = prior.get((key, basis))
        low, low_day = (earlier[0], None) if earlier else (None, None)
        history = earlier[1] if earlier else 0
        for day in sorted(days):
            row = days[day]
            if (
                low is not None
                and history >= min_history_days
                and row.price < low
                and _moved(low, row.price, tolerance)
            ):
                result.append(
                    NewLow(
                        key=key,
                        day=day,
                        price=row.price,
                        shop=row.source,
                        url=row.url,
                        previous_low=low,
                        previous_low_day=low_day,
                        history_days=history,
                        basis=basis,
                    )
                )
            if low is None or row.price < low:
                low, low_day = row.price, day
            history += 1
    return sorted(result, key=lambda n: (n.day, -n.drop_pct, n.key, n.basis))


def prior_from_rollups(
    rows: Iterable[Rollup], before: date | None
) -> dict[tuple[str, str], tuple[float, int]]:
    """``(low, days)`` per ``(identity, basis)`` from rollup months that end before ``before``.

    Only whole months older than the daily table are used. Those are the months the
    harvest no longer covers, for example after the data branch's history was squashed.
    A rollup is per shop, and the same day at five shops is still one day, so ``days`` is a
    lower bound: the most days any one shop saw, per month, summed over months. It never
    overstates the history a new low rests on.
    """
    if before is None:
        return {}
    month_before = before.strftime("%Y-%m")
    lows: dict[tuple[str, str], float] = {}
    days: dict[tuple[str, str, str], int] = {}
    for row in rows:
        if row.month >= month_before:
            continue
        identity = (row.key, row.basis)
        lows[identity] = min(lows.get(identity, row.low), row.low)
        slot = (row.key, row.basis, row.month)
        days[slot] = max(days.get(slot, 0), row.days)
    totals: dict[tuple[str, str], int] = {}
    for (key, basis, _), count in days.items():
        totals[(key, basis)] = totals.get((key, basis), 0) + count
    return {identity: (low, totals[identity]) for identity, low in lows.items()}


# --------------------------------------------------------------------- in-size stock


@dataclass(frozen=True)
class StockChange:
    """A listing going out of stock or coming back, in the sizes the hunt watches."""

    kind: str  # "out" | "back"
    day: date
    shop: str
    url: str
    key: str
    price: float
    previous_day: date


def stock_changes(daily: Iterable[DailyPrice]) -> list[StockChange]:
    """Every flip of a listing's stated in-size stock, against its previous statement.

    Days on which the shop did not state stock are skipped rather than read as either
    answer. Stock does not depend on how a price was read, so a listing is one series here
    whatever its price basis.
    """
    result = []
    for rows in _by_listing(daily).values():
        previous: DailyPrice | None = None
        for row in rows:
            if row.in_stock is None:
                continue
            if previous is not None and previous.in_stock != row.in_stock:
                result.append(
                    StockChange(
                        kind="back" if row.in_stock else "out",
                        day=row.day,
                        shop=row.source,
                        url=row.url,
                        key=row.key,
                        price=row.price,
                        previous_day=previous.day,
                    )
                )
            previous = row
    return sorted(result, key=lambda c: (c.day, c.kind, c.url))


# ------------------------------------------------------------------ first sightings


@dataclass(frozen=True)
class FirstSighting:
    """The first day a numbered generation appeared in the record."""

    brand: str
    line: str
    generation: str
    day: date
    shop: str
    url: str
    key: str
    price: float
    status: str
    newer_than_catalogue: bool


def first_sightings(
    daily: Sequence[DailyPrice],
    catalogue: Catalogue | None,
    *,
    warmup_days: int = WARMUP_DAYS,
    seen_before: frozenset[tuple[str, str, str]] = frozenset(),
) -> list[FirstSighting]:
    """Generations first seen after the record's warm-up, cheapest sighting of that day.

    "First seen in our log" is not "launched". A new source or a catalogue fix can produce
    a first sighting too, and the lesson says so. ``newer_than_catalogue`` flags a
    generation numbered above everything the catalogue calls current. That is the signal
    that the catalogue's statuses are out of date (roadmap 1.3).
    """
    if not daily:
        return []
    record_start = min(row.day for row in daily)
    first: dict[tuple[str, str, str], DailyPrice] = {}
    for row in daily:
        attrs = key_attrs(row.key)
        generation = attrs.get("generation", "")
        if not generation:
            continue
        identity = (attrs.get("brand", ""), attrs.get("silo", ""), generation)
        best = first.get(identity)
        if best is None or (row.day, row.price, row.url) < (best.day, best.price, best.url):
            first[identity] = row

    result = []
    for (brand, line, generation), row in sorted(first.items()):
        if (row.day - record_start).days < warmup_days or (brand, line, generation) in seen_before:
            continue
        current = current_generations(catalogue, brand, line)
        newer = (
            generation.isdigit()
            and bool(current)
            and all(c.isdigit() for c in current)
            and int(generation) > max(int(c) for c in current)
        )
        result.append(
            FirstSighting(
                brand=brand,
                line=line,
                generation=generation,
                day=row.day,
                shop=row.source,
                url=row.url,
                key=row.key,
                price=row.price,
                status=generation_status(catalogue, brand, line, generation),
                newer_than_catalogue=newer,
            )
        )
    return sorted(result, key=lambda s: (s.day, s.brand, s.line, s.generation))


def seen_generations(
    rows: Iterable[Rollup], before: date | None
) -> frozenset[tuple[str, str, str]]:
    """Numbered generations present in rollup months older than ``before``."""
    if before is None:
        return frozenset()
    month_before = before.strftime("%Y-%m")
    seen = set()
    for row in rows:
        attrs = key_attrs(row.key)
        if row.month < month_before and attrs.get("generation"):
            seen.add((attrs.get("brand", ""), attrs.get("silo", ""), attrs["generation"]))
    return frozenset(seen)


# ------------------------------------------------------------------- sale windows


@dataclass(frozen=True)
class SaleWindow:
    """A sale to test against earlier lows: its days, and where "earlier" ends."""

    name: str
    start: date
    end: date
    baseline_end: date  # earlier lows are taken from days before this


def black_friday(year: int) -> date:
    """The day after the fourth Thursday of November."""
    first = date(year, 11, 1)
    first_thursday = first + timedelta(days=(3 - first.weekday()) % 7)
    return first_thursday + timedelta(days=22)


def black_friday_window(year: int) -> SaleWindow:
    """Black Friday and the Saturday after, against lows from before the week before.

    Those are the parameters roadmap §3.1 measured: 27–28 Nov against lows before 20 Nov.
    """
    friday = black_friday(year)
    return SaleWindow(
        name=f"Black Friday {year}",
        start=friday,
        end=friday + timedelta(days=1),
        baseline_end=friday - timedelta(days=7),
    )


@dataclass(frozen=True)
class ShopComparison:
    shop: str
    compared: int
    same: int
    new_low: int
    cheaper_before: int


@dataclass(frozen=True)
class WindowComparison:
    """How a sale window's prices compared with each listing's earlier low."""

    window: SaleWindow
    compared: int
    same: int
    new_low: int
    cheaper_before: int
    median_cheaper_pct: float | None  # how far below the sale price the earlier low was
    shops: tuple[ShopComparison, ...]


def compare_window(
    daily: Iterable[DailyPrice],
    window: SaleWindow,
    *,
    min_days: int = MIN_HISTORY_DAYS,
    tolerance: float = TOLERANCE,
) -> WindowComparison:
    """Compare each listing's sale-window price with its earlier low.

    A listing qualifies with at least ``min_days`` observed days before
    ``window.baseline_end`` and at least one observed day inside the window. Its window
    price is its lowest price in the window. A listing that sold out before the window is
    not in the sample (survivorship). Both prices are on one basis, and each listing is
    compared once: on its listing prices if they qualify, otherwise on its own-size prices.
    """
    outcomes: dict[str, list[int]] = {}
    gaps: list[float] = []
    series = _series(daily)
    for url in sorted({url for url, _ in series}):
        for basis in BASES:
            rows = series.get((url, basis), [])
            before = [r for r in rows if r.day < window.baseline_end]
            during = [r for r in rows if window.start <= r.day <= window.end]
            if len({r.day for r in before}) >= min_days and during:
                break
        else:
            continue
        low = min(r.price for r in before)
        price = min(r.price for r in during)
        tally = outcomes.setdefault(rows[0].source, [0, 0, 0, 0])
        tally[0] += 1
        if not _moved(low, price, tolerance):
            tally[1] += 1
        elif price < low:
            tally[2] += 1
        else:
            tally[3] += 1
            gaps.append((price - low) / price)

    shops = tuple(ShopComparison(shop, *counts) for shop, counts in sorted(outcomes.items()))
    return WindowComparison(
        window=window,
        compared=sum(s.compared for s in shops),
        same=sum(s.same for s in shops),
        new_low=sum(s.new_low for s in shops),
        cheaper_before=sum(s.cheaper_before for s in shops),
        median_cheaper_pct=round(float(median(gaps)) * 100, 1) if gaps else None,
        shops=shops,
    )


# --------------------------------------------------------------- generation effect


@dataclass(frozen=True)
class GenerationGap:
    """A line's newest superseded generation against its current one, by median price."""

    brand: str
    line: str
    superseded: str
    superseded_median: float
    superseded_count: int
    current: str
    current_median: float
    current_count: int

    @property
    def gap_pct(self) -> float:
        return (1 - self.superseded_median / self.current_median) * 100.0


def generation_effect(
    daily: Iterable[DailyPrice],
    catalogue: Catalogue | None,
    *,
    start: date | None = None,
    end: date | None = None,
    tier: str = ADULT_FLAGSHIP,
    min_count: int = GENERATION_MIN_COUNT,
    basis: str = LISTING,
) -> list[GenerationGap]:
    """Median daily price of each line's newest superseded generation vs its current one.

    Only numbered generations can be placed, so a line whose current generation keys
    without a number (Tiempo Maestro, F50) is left out rather than guessed. Only prices on
    one ``basis`` are pooled.
    """
    prices: dict[tuple[str, str, str], list[float]] = {}
    for row in daily:
        if row.basis != basis or (start and row.day < start) or (end and row.day > end):
            continue
        attrs = key_attrs(row.key)
        if attrs.get("tier") != tier or not attrs.get("generation"):
            continue
        identity = (attrs.get("brand", ""), attrs.get("silo", ""), attrs["generation"])
        prices.setdefault(identity, []).append(row.price)

    def newest(brand: str, line: str, status: str) -> str | None:
        candidates = [
            generation
            for (b, l, generation), values in prices.items()
            if b == brand
            and l == line
            and len(values) >= min_count
            and generation_status(catalogue, brand, line, generation) == status
        ]
        return max(
            candidates,
            key=lambda g: (
                generation_year(catalogue, brand, line, g),
                int(g) if g.isdigit() else 0,
            ),
            default=None,
        )

    result = []
    for brand, line in sorted({(b, l) for b, l, _ in prices}):
        current, superseded = newest(brand, line, "current"), newest(brand, line, "superseded")
        if current is None or superseded is None:
            continue
        old, new = prices[(brand, line, superseded)], prices[(brand, line, current)]
        result.append(
            GenerationGap(
                brand=brand,
                line=line,
                superseded=generation_name(catalogue, brand, line, superseded),
                superseded_median=round(float(median(old)), 2),
                superseded_count=len(old),
                current=generation_name(catalogue, brand, line, current),
                current_median=round(float(median(new)), 2),
                current_count=len(new),
            )
        )
    return result


# ------------------------------------------------------------------------- the weeks


@dataclass(frozen=True)
class Week:
    """One closed ISO week of events."""

    name: str  # e.g. 2026-W46
    start: date
    end: date
    observed_days: int
    listings: int
    daily_prices: int
    shop_days: tuple[ShopDay, ...]
    new_lows: tuple[NewLow, ...]
    stock: tuple[StockChange, ...]
    sightings: tuple[FirstSighting, ...]


def iso_week(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def week_bounds(name: str) -> tuple[date, date]:
    year, week = name.split("-W")
    start = date.fromisocalendar(int(year), int(week), 1)
    return start, start + timedelta(days=6)


def weeks(
    daily: Sequence[DailyPrice],
    catalogue: Catalogue | None,
    *,
    through: date,
    prior: Mapping[tuple[str, str], tuple[float, int]] | None = None,
    seen_before: frozenset[tuple[str, str, str]] = frozenset(),
) -> list[Week]:
    """Every ISO week the record touches that has closed by ``through`` (inclusive)."""
    buckets: dict[str, dict[str, list]] = {}

    def bucket(day: date) -> dict[str, list]:
        return buckets.setdefault(
            iso_week(day),
            {"rows": [], "shop_days": [], "new_lows": [], "stock": [], "sightings": []},
        )

    for row in daily:
        bucket(row.day)["rows"].append(row)
    for event in shop_days(daily):
        bucket(event.day)["shop_days"].append(event)
    for event in new_lows(daily, prior=prior):
        bucket(event.day)["new_lows"].append(event)
    for event in stock_changes(daily):
        bucket(event.day)["stock"].append(event)
    for event in first_sightings(daily, catalogue, seen_before=seen_before):
        bucket(event.day)["sightings"].append(event)

    result = []
    for name in sorted(buckets):
        start, end = week_bounds(name)
        if end > through:
            continue
        parts = buckets[name]
        rows = parts["rows"]
        result.append(
            Week(
                name=name,
                start=start,
                end=end,
                observed_days=len({r.day for r in rows}),
                listings=len({r.url for r in rows}),
                daily_prices=len(rows),
                shop_days=tuple(parts["shop_days"]),
                new_lows=tuple(parts["new_lows"]),
                stock=tuple(parts["stock"]),
                sightings=tuple(parts["sightings"]),
            )
        )
    return result


def week_to_dict(week: Week, catalogue: Catalogue | None) -> dict:
    """The stored form of a week. Deterministic, so an unchanged week is an unchanged file."""
    return {
        "week": week.name,
        "from": week.start.isoformat(),
        "to": week.end.isoformat(),
        "method": METHOD_LINE,
        "observed": {
            "days": week.observed_days,
            "listings": week.listings,
            "daily_prices": week.daily_prices,
        },
        "markdowns": [
            {
                "shop": e.shop,
                "day": e.day.isoformat(),
                "since": e.since.isoformat() if e.since else None,
                "listed": e.listed,
                "usual": e.usual,
                "cuts": e.cuts,
                "raises": e.raises,
                "median_cut_pct": e.median_cut_pct,
                "wave": e.wave,
            }
            for e in week.shop_days
        ],
        "new_lows": [
            {
                "key": e.key,
                "label": label(e.key, catalogue),
                "basis": e.basis,
                "day": e.day.isoformat(),
                "price": e.price,
                "shop": e.shop,
                "url": e.url,
                "previous_low": e.previous_low,
                "previous_low_day": e.previous_low_day.isoformat() if e.previous_low_day else None,
                "drop_pct": round(e.drop_pct, 1),
                "history_days": e.history_days,
            }
            for e in week.new_lows
        ],
        "stock": [
            {
                "kind": e.kind,
                "day": e.day.isoformat(),
                "shop": e.shop,
                "url": e.url,
                "key": e.key,
                "label": label(e.key, catalogue) if e.key else "",
                "price": e.price,
                "previous_day": e.previous_day.isoformat(),
            }
            for e in week.stock
        ],
        "first_sightings": [
            {
                "brand": e.brand,
                "line": e.line,
                "generation": e.generation,
                "label": label(e.key, catalogue),
                "day": e.day.isoformat(),
                "shop": e.shop,
                "url": e.url,
                "price": e.price,
                "status": e.status,
                "newer_than_catalogue": e.newer_than_catalogue,
            }
            for e in week.sightings
        ],
    }


def write_weeks(
    directory: Path, closed: Sequence[Week], catalogue: Catalogue | None, *, rebuild: bool = False
) -> list[str]:
    """Write each closed week once, as ``<week>.json``. Returns the weeks written.

    A closed week is final. Rewriting it later could only lose events if the data behind
    it had shrunk, so it is left alone unless ``rebuild`` says otherwise.
    """
    written = []
    for week in closed:
        path = directory / f"{week.name}.json"
        if path.exists() and not rebuild:
            continue
        changed = write_atomic(
            path, json.dumps(week_to_dict(week, catalogue), indent=1, ensure_ascii=False) + "\n"
        )
        if changed:
            written.append(week.name)
    return written


def load_weeks(directory: Path) -> list[dict]:
    """Every stored week, oldest first. An unreadable file is skipped with a warning."""
    if not directory.is_dir():
        return []
    result = []
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("journal week %s unreadable (%s) — skipped", path.name, exc)
            continue
        if isinstance(data, dict):
            result.append(data)
    return result


# ------------------------------------------------------------------------- the lesson

METHOD_LINE = (
    "daily minimum per listing (URL) per price basis; direct reads only; same price = within "
    "±2%; listed prices only"
)


def month_bounds(month: str) -> tuple[date, date]:
    year, number = (int(part) for part in month.split("-"))
    start = date(year, number, 1)
    following = date(year + (number == 12), number % 12 + 1, 1)
    return start, following - timedelta(days=1)


def _shift_month(month: str, delta: int) -> str:
    year, number = (int(part) for part in month.split("-"))
    index = year * 12 + (number - 1) + delta
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def default_windows(month: str) -> list[SaleWindow]:
    """The sale windows a lesson tests by default: Black Friday, in the month it ends in."""
    start, end = month_bounds(month)
    window = black_friday_window(start.year)
    return [window] if start <= window.end <= end else []


def render_lesson(
    month: str,
    daily: Sequence[DailyPrice],
    rollups: Sequence[Rollup],
    catalogue: Catalogue | None,
    *,
    coverage: Coverage | None = None,
    stored_weeks: Sequence[dict] = (),
    windows: Sequence[SaleWindow] | None = None,
    ladder_months: int = DEFAULT_MONTHS,
    prior: Mapping[tuple[str, str], tuple[float, int]] | None = None,
    seen_before: frozenset[tuple[str, str, str]] = frozenset(),
) -> str:
    """The "what the market did" lesson for one closed month, as markdown.

    Uses no price data after the month's last day, so re-rendering a month later reaches
    the same findings. Only the closing line about the record's extent (``coverage``)
    describes the record as it stood when the lesson was written. The generation effect
    and the ladder are on listing prices; own-size prices are counted in the method.
    """
    start, end = month_bounds(month)
    upto = [row for row in daily if row.day <= end]
    inside = [row for row in upto if row.day >= start]
    windows = default_windows(month) if windows is None else list(windows)
    months = trailing_months(month, ladder_months)
    window_start = month_bounds(months[0])[0]

    waves = [e for e in shop_days(upto) if start <= e.day <= end]
    lows = [e for e in new_lows(upto, prior=prior) if start <= e.day <= end]
    stock = [e for e in stock_changes(upto) if start <= e.day <= end]
    sightings = [
        e
        for e in first_sightings(upto, catalogue, seen_before=seen_before)
        if start <= e.day <= end
    ]
    comparisons = [compare_window(upto, window) for window in windows]
    gaps = generation_effect(upto, catalogue, start=window_start, end=end)
    book = build_ladder(rollups, catalogue, months=months)

    title = f"{start:%B %Y}"
    lines = [f"# What the market did: {title}", ""]
    shops = sorted({row.source for row in inside})
    seen_from = min((r.day for r in inside), default=start)
    seen_to = max((r.day for r in inside), default=end)
    lines.append(
        f"_From dealScout's own price log: {len(inside):,} daily prices of "
        f"{len({row.url for row in inside}):,} listings at {len(shops)} shop"
        f"{'' if len(shops) == 1 else 's'}, {_span(seen_from, seen_to)} {start.year}._"
    )
    lines.append("")
    if not inside:
        lines += ["Nothing was observed this month.", ""]
        lines += _method(coverage, catalogue)
        return "\n".join(lines)

    lines += ["## Headlines", ""]
    lines += _headlines(comparisons, waves, lows, gaps, stock, windows)
    lines.append("")
    for comparison in comparisons:
        lines += _comparison_section(comparison)
    lines += _waves_section(waves, month, stored_weeks)
    lines += _lows_section(lows, catalogue)
    lines += _stock_section(stock, catalogue)
    lines += _sightings_section(sightings, catalogue)
    lines += _generation_section(gaps, months)
    lines += _ladder_section(book, months, catalogue)
    lines += _last_year_section(month, rollups, catalogue, coverage)
    lines += _method(coverage, catalogue, own_size=sum(1 for r in inside if r.basis == SIZE))
    return "\n".join(lines)


def _headlines(
    comparisons: Sequence[WindowComparison],
    waves: Sequence[ShopDay],
    lows: Sequence[NewLow],
    gaps: Sequence[GenerationGap],
    stock: Sequence[StockChange],
    windows: Sequence[SaleWindow],
) -> list[str]:
    bullets = []
    for c in comparisons:
        if not c.compared:
            bullets.append(
                f"- **{c.window.name}:** no listing had enough earlier history to compare."
            )
            continue
        tail = (
            f", by a median of {c.median_cheaper_pct:.0f}%"
            if c.median_cheaper_pct is not None
            else ""
        )
        verdict = (
            "was mostly not a new low"
            if c.same + c.cheaper_before > c.new_low
            else "brought new lows"
        )
        bullets.append(
            f"- **{c.window.name} ({_span(c.window.start, c.window.end)}) {verdict}.** "
            f"Of {c.compared:,} listings with {MIN_HISTORY_DAYS}+ days of history before "
            f"{_day(c.window.baseline_end)} that were still listed on "
            f"{_span(c.window.start, c.window.end)}, "
            f"{_share(c.same, c.compared)} matched their earlier low (±2%), "
            f"{_share(c.new_low, c.compared)} set a new low and "
            f"{_share(c.cheaper_before, c.compared)} had been cheaper earlier{tail}."
        )
    real = [w for w in waves if w.wave] or list(waves)
    if real:
        top = max(real, key=lambda w: (w.cuts, w.day))
        when = ""
        for window in windows:
            if top.day < window.start:
                when = f", {(window.start - top.day).days} days before {window.name}"
        depth = f" (median cut {top.median_cut_pct:.0f}%)" if top.median_cut_pct is not None else ""
        bullets.append(
            f"- **Biggest markdown {'wave' if top.wave else 'day'}:** {top.shop} cut {top.cuts} "
            f"prices on {_day(top.day)}{_after_gap(top)}{depth}{when}."
        )
    if lows:
        keys = {e.key for e in lows}
        flagships = {
            k for k in keys if key_attrs(k).get("tier") in (ADULT_FLAGSHIP, JUNIOR_FLAGSHIP)
        }
        bullets.append(
            f"- **New lows:** {len(keys):,} boot identit{'y' if len(keys) == 1 else 'ies'} "
            f"reached a new low ({len(flagships):,} of them flagships)."
        )
    if gaps:
        low, high = min(g.gap_pct for g in gaps), max(g.gap_pct for g in gaps)
        bullets.append(
            f"- **The previous generation is the biggest lever:** its median adult-flagship "
            f"price was {low:.0f}–{high:.0f}% below the current generation's "
            f"({len(gaps)} line{'s' if len(gaps) != 1 else ''})."
        )
    outs = sum(1 for e in stock if e.kind == "out")
    backs = len(stock) - outs
    bullets.append(
        f"- **In-size stock:** {outs} listing{'s' if outs != 1 else ''} went out of stock and "
        f"{backs} came back, in the sizes the hunt watches."
    )
    return bullets


def _comparison_section(c: WindowComparison) -> list[str]:
    lines = [f"## {c.window.name} against earlier lows", ""]
    if not c.compared:
        return lines + ["No listing qualified.", ""]
    lines += [
        f"Listings with at least {MIN_HISTORY_DAYS} observed days before "
        f"{_day(c.window.baseline_end)} and still listed on {_span(c.window.start, c.window.end)}. "
        "A listing's sale price is its lowest price in the window.",
        "",
        "| Shop | Compared | Same as earlier low | New low | Cheaper before |",
        "|---|---:|---:|---:|---:|",
    ]
    for s in c.shops:
        lines.append(
            f"| {s.shop} | {s.compared} | {s.same} ({_share(s.same, s.compared)}) | "
            f"{s.new_low} | {s.cheaper_before} |"
        )
    lines.append(
        f"| **All** | **{c.compared}** | **{c.same} ({_share(c.same, c.compared)})** | "
        f"**{c.new_low} ({_share(c.new_low, c.compared)})** | "
        f"**{c.cheaper_before} ({_share(c.cheaper_before, c.compared)})** |"
    )
    lines.append("")
    return lines


def _waves_section(waves: Sequence[ShopDay], month: str, stored_weeks: Sequence[dict]) -> list[str]:
    lines = ["## Markdown waves", ""]
    real = sorted((w for w in waves if w.wave), key=lambda w: (w.day, w.shop))
    if not real:
        lines.append(
            f"No shop cut {WAVE_SHARE:.0%} of the listings it usually shows (and at least "
            f"{WAVE_MIN_CUTS}) on one day, with cuts outnumbering raises "
            f"{WAVE_CUTS_PER_RAISE} to 1."
        )
    else:
        lines += [
            f"A wave is a day on which a shop cut more than 2% off at least {WAVE_SHARE:.0%} of "
            f"the listings it usually shows (the median of its previous {USUAL_DAYS} observed "
            f"days, or that day's count if higher), at least {WAVE_MIN_CUTS} of them, and at "
            f"least {WAVE_CUTS_PER_RAISE} times as many prices as it raised. After a missed "
            "read, cuts are dated to the day they were first seen.",
            "",
            "| Day | Shop | Cuts | Of usual | Raises | Median cut |",
            "|---|---|---:|---:|---:|---:|",
        ]
        for w in real:
            depth = f"{w.median_cut_pct:.0f}%" if w.median_cut_pct is not None else "—"
            lines.append(
                f"| {_day(w.day)}{_after_gap(w)} | {w.shop} | {w.cuts} | {w.usual} | "
                f"{w.raises} | {depth} |"
            )
    repricing = [
        w
        for w in waves
        if not w.wave
        and w.cuts >= WAVE_MIN_CUTS
        and w.cuts >= WAVE_SHARE * w.usual
        and w.cuts < WAVE_CUTS_PER_RAISE * w.raises
    ]
    if repricing:
        days = "; ".join(
            f"{_day(w.day)} {w.shop} ({w.cuts} cuts, {w.raises} raises)" for w in repricing
        )
        lines += ["", f"Repricing rather than a wave (raises at least half the cuts): {days}."]
    raises = sum(w.raises for w in waves)
    lines += ["", f"Price rises of more than 2% this month: {raises}.", ""]

    last_year = _shift_month(month, -12)
    earlier = _first_waves(stored_weeks, last_year)
    this_year = {}
    for w in real:
        this_year.setdefault(w.shop, w.day)
    if earlier:
        lines.append(f"First wave per shop, against {last_year}:")
        lines.append("")
        for shop in sorted(set(earlier) | set(this_year)):
            now, then = this_year.get(shop), earlier.get(shop)
            lines.append(
                f"- {shop}: {_day(now) if now else 'none'} this year, "
                f"{_day(then) if then else 'none'} last year."
            )
        lines.append("")
    return lines


def _first_waves(stored_weeks: Sequence[dict], month: str) -> dict[str, date]:
    first: dict[str, date] = {}
    for week in stored_weeks:
        for event in week.get("markdowns") or []:
            try:
                day = date.fromisoformat(str(event.get("day")))
            except ValueError:
                continue
            if event.get("wave") and day.strftime("%Y-%m") == month:
                shop = str(event.get("shop"))
                first[shop] = min(first.get(shop, day), day)
    return first


def _lows_section(lows: Sequence[NewLow], catalogue: Catalogue | None) -> list[str]:
    lines = ["## New lows", ""]
    if not lows:
        return lines + ["No boot identity went more than 2% below its earlier low.", ""]
    deepest: dict[tuple[str, str], NewLow] = {}
    for e in lows:
        slot = (e.key, e.basis)
        if slot not in deepest or e.drop_pct > deepest[slot].drop_pct:
            deepest[slot] = e
    flagships = [
        e
        for e in deepest.values()
        if key_attrs(e.key).get("tier") in (ADULT_FLAGSHIP, JUNIOR_FLAGSHIP)
    ]
    identities = {e.key for e in deepest.values()}
    flagship_identities = {e.key for e in flagships}
    others = len(identities) - len(flagship_identities)
    lines.append(
        f"{len(identities):,} boot identities went more than 2% below their earlier low "
        f"({len(flagship_identities)} flagships, {others} takedowns or unclassified tiers). A "
        f"new low needs {MIN_HISTORY_DAYS}+ days of earlier history for that boot, at any shop, "
        "on the same price basis."
    )
    if flagships:
        top = sorted(flagships, key=lambda e: (-e.drop_pct, e.key, e.basis))[:10]
        lines += [
            "",
            f"The {len(top)} deepest flagship new lows (each boot's deepest this month):",
            "",
            "| Boot | Day | Shop | Price | Earlier low |",
            "|---|---|---|---:|---:|",
        ]
        for e in top:
            kind = " (own size)" if e.basis == SIZE else ""
            lines.append(
                f"| {label(e.key, catalogue)} | {_day(e.day)} | {e.shop} | {_eur(e.price)}{kind} | "
                f"{_eur(e.previous_low)} (−{e.drop_pct:.0f}%) |"
            )
    lines.append("")
    return lines


def _stock_section(stock: Sequence[StockChange], catalogue: Catalogue | None) -> list[str]:
    lines = ["## In-size stock", ""]
    outs = [e for e in stock if e.kind == "out"]
    backs = [e for e in stock if e.kind == "back"]
    lines.append(
        f"{len(outs)} listing{'s' if len(outs) != 1 else ''} went out of stock and {len(backs)} "
        "came back, in the sizes the hunt watches. The sizes themselves are not published."
    )
    flagship_backs = [
        e for e in backs if key_attrs(e.key).get("tier") in (ADULT_FLAGSHIP, JUNIOR_FLAGSHIP)
    ]
    if flagship_backs:
        lines += ["", "Flagships back in stock:", ""]
        for e in flagship_backs:
            lines.append(f"- {_day(e.day)}: {label(e.key, catalogue)} at {e.shop}, {_eur(e.price)}")
    lines.append("")
    return lines


def _sightings_section(
    sightings: Sequence[FirstSighting], catalogue: Catalogue | None
) -> list[str]:
    lines = ["## First sightings", ""]
    if not sightings:
        return lines + ["No numbered generation appeared in the log for the first time.", ""]
    for e in sightings:
        flag = (
            " **Newer than every generation the catalogue calls current.**"
            if e.newer_than_catalogue
            else ""
        )
        status = (
            "status unknown to the catalogue" if e.status == UNKNOWN else f"{e.status} generation"
        )
        lines.append(
            f"- {_day(e.day)}: {label(e.key, catalogue)} ({status}) at {e.shop}, "
            f"{_eur(e.price)}.{flag}"
        )
    lines += [
        "",
        "First seen in our log is not the same as launched. A new source or a catalogue fix "
        "can also produce a first sighting.",
        "",
    ]
    return lines


def _generation_section(gaps: Sequence[GenerationGap], months: Sequence[str]) -> list[str]:
    lines = [f"## Generation effect ({_months(months)})", ""]
    if not gaps:
        return lines + [
            f"No line had {GENERATION_MIN_COUNT}+ daily prices for both its current and a "
            "superseded generation.",
            "",
        ]
    lines += [
        "Median daily price of adult flagships, each line's newest superseded generation "
        "against its current one:",
        "",
        "| Line | Superseded | Current | Superseded is |",
        "|---|---:|---:|---:|",
    ]
    for g in gaps:
        lines.append(
            f"| {g.line.title()} | {g.superseded}: {_eur(g.superseded_median)} "
            f"(n={g.superseded_count:,}) | {g.current}: {_eur(g.current_median)} "
            f"(n={g.current_count:,}) | {g.gap_pct:.0f}% lower |"
        )
    lines.append("")
    return lines


def _ladder_section(
    book: Mapping[LadderClass, Ladder], months: Sequence[str], catalogue: Catalogue | None
) -> list[str]:
    lines = [f"## Price ladder ({_months(months)})", ""]
    known = set(catalogue.brands) if catalogue is not None else set()
    flagship = {
        cls: ladder for cls, ladder in book.items() if cls.tier in (ADULT_FLAGSHIP, JUNIOR_FLAGSHIP)
    }
    pooled = [ladder for cls, ladder in flagship.items() if cls.brand == ALL_BRANDS]
    brands = [
        ladder
        for cls, ladder in flagship.items()
        if cls.brand != ALL_BRANDS
        and cls.status == ANY
        and ladder.enough_data
        and cls.brand in known
    ]
    if not pooled:
        return lines + ["No flagship class has data in this window.", ""]
    lines += [
        "Can't-miss is at or below the 10th percentile of observed daily prices, good at or "
        "below the 25th, normal at or below the median. The ladder informs; the household "
        "budget in config still decides.",
        "",
        "| Class | Can't-miss | Good | Normal | Evidence |",
        "|---|---:|---:|---:|---|",
    ]
    order = {ADULT_FLAGSHIP: 0, JUNIOR_FLAGSHIP: 1}
    statuses = {ANY: 0, "current": 1, "superseded": 2, "discontinued": 3, UNKNOWN: 4}
    for ladder in sorted(
        pooled + brands,
        key=lambda l: (
            order[l.cls.tier],
            l.cls.brand != ALL_BRANDS,
            l.cls.brand,
            statuses.get(l.cls.status, 5),
            l.cls.status,
        ),
    ):
        if ladder.enough_data:
            rungs = " | ".join(f"≤ {_eur(r.ceiling)}" for r in ladder.rungs)
            evidence = (
                f"{ladder.rungs[0].evidence}; {ladder.shops} shops, {ladder.models} boot models"
            )
        else:
            rungs = "— | — | —"
            evidence = ladder.reason
        lines.append(f"| {ladder.cls.label} | {rungs} | {evidence} |")
    lines += [
        "",
        "Brand rows appear when the brand alone has enough data. Takedown ladders are in the "
        "data (`dealscout.ladder`) but not in this lesson.",
        "",
        f"Price basis: {BASIS_NOTES[LISTING]}",
        "",
    ]
    return lines


def _last_year_section(
    month: str, rollups: Sequence[Rollup], catalogue: Catalogue | None, coverage: Coverage | None
) -> list[str]:
    previous = _shift_month(month, -12)
    lines = [f"## Same month last year ({previous})", ""]
    before = [r for r in rollups if r.month == previous and r.basis == LISTING]
    if not before:
        start = (
            f" The record starts on {_day(coverage.first_day)} {coverage.first_day.year}."
            if (coverage and coverage.first_day)
            else ""
        )
        return lines + [f"Not in the record yet.{start}", ""]
    now = [r for r in rollups if r.month == month and r.basis == LISTING]
    lines += [
        "Median daily listing price per class, all brands:",
        "",
        "| Class | " + f"{previous} | {month} |",
        "|---|---:|---:|",
    ]
    for cls in sorted(_pooled_classes(before + now, catalogue)):
        then = _class_median(before, cls, catalogue)
        current = _class_median(now, cls, catalogue)
        lines.append(f"| {cls.label} | {then} | {current} |")
    lines.append("")
    return lines


def _pooled_classes(rows: Iterable[Rollup], catalogue: Catalogue | None) -> set[LadderClass]:
    result = set()
    for row in rows:
        for cls in classes_of(row.key, catalogue):
            if cls.brand == ALL_BRANDS and cls.tier in (ADULT_FLAGSHIP, JUNIOR_FLAGSHIP):
                result.add(cls)
    return result


def _class_median(rows: Iterable[Rollup], cls: LadderClass, catalogue: Catalogue | None) -> str:
    members = [r for r in rows if cls in classes_of(r.key, catalogue)]
    if not members:
        return "—"
    histogram = merge(r.prices for r in members)
    count = sum(c for _, c in histogram)
    return f"{_eur(percentile(histogram, 50))} (n={count:,})"


def _method(
    coverage: Coverage | None, catalogue: Catalogue | None, *, own_size: int = 0
) -> list[str]:
    lines = ["## Method and caveats", ""]
    lines += [
        "- A price is the lowest price a listing (URL) showed that day (UTC).",
        '- "Same" means within ±2%.',
        "- Survivorship: a boot that sells out leaves the listing, and with it the sample.",
        "- Listed prices only. In-cart codes and loyalty discounts are invisible to the log.",
        "- The log keeps one price per boot per shop per run (at first whichever listing was "
        "read last, now the cheapest), so sibling colourways at one shop are sampled, not all "
        "read.",
        "- Cuts are dated to the day they were first seen. After a day with no read, a cut may "
        "be older.",
        "- In-size stock refers to the sizes the logging hunt watches. Which sizes is not "
        "published.",
        "- Prices are listing prices unless marked \"own size\". Where a shop prices sizes "
        "separately, a listing price is its cheapest size and may belong to a size nobody "
        "here wears.",
    ]
    if own_size:
        lines.append(
            f"- {own_size:,} of this month's daily prices are a size's own price (roadmap 0.5). "
            "Each such listing is its own series, compared only with its own kind; the "
            "generation effect, the ladder and last year's medians use listing prices."
        )
    verified = (
        f" (last verified {catalogue.last_verified})"
        if catalogue and catalogue.last_verified
        else ""
    )
    lines.append(
        f"- Generation status is the catalogue's current reading{verified}, applied to the "
        "whole window. Generations that key without a number count as unknown."
    )
    if coverage is not None:
        lines.append(
            f"- Direct reads only: {coverage.excluded_indirect:,} observations from "
            "Google-discovered one-off sources are excluded."
        )
        source = (
            "the data branch's git history, which restores every observation ever pruned "
            "from the working log"
            if coverage.from_history
            else "the current log only. Pruned observations are missing"
        )
        span = (
            f"{_day(coverage.first_day)} {coverage.first_day.year} – "
            f"{_day(coverage.last_day)} {coverage.last_day.year}"
            if coverage.first_day and coverage.last_day
            else "no dates"
        )
        lines.append(
            f"- The record holds {coverage.observations:,} observations, {span}, read from "
            f"{source}."
        )
    lines.append("")
    return lines


def _share(part: int, whole: int) -> str:
    return f"{part / whole:.0%}" if whole else "—"


def _day(day: date | None) -> str:
    return f"{day.day} {day:%b}" if day else "—"


def _after_gap(event: ShopDay) -> str:
    """The "(since 17 Oct)" note, when the shop's previous read was more than a day earlier."""
    if event.since is None or (event.day - event.since).days <= 1:
        return ""
    return f" (since {_day(event.since)})"


def _span(first: date, last: date) -> str:
    """ "27–28 Nov", or "30 Nov–1 Dec" across a month."""
    if first == last:
        return _day(first)
    if (first.year, first.month) == (last.year, last.month):
        return f"{first.day}–{last.day} {last:%b}"
    return f"{_day(first)}–{_day(last)}"


def _months(months: Sequence[str]) -> str:
    """ "Jun–Nov 2026", or "Dec 2026–May 2027" across a year."""
    first, last = month_bounds(months[0])[0], month_bounds(months[-1])[0]
    if first.year == last.year:
        return f"{first:%b}–{last:%b %Y}" if first != last else f"{last:%b %Y}"
    return f"{first:%b %Y}–{last:%b %Y}"


def _eur(value: float) -> str:
    return f"€{value:,.0f}" if abs(value - round(value)) < 0.005 else f"€{value:,.2f}"


JOURNAL_README = """\
# dealScout market journal

Written by `python -m dealscout.run_journal` (`.github/workflows/journal.yml`) from the
price log in `prices/`. Public market data only: no household, person or size data.

- `rollups/YYYY-MM.jsonl`: per boot identity, per shop, per price basis, per month:
  count, min, median, max, first and last day, and the full histogram of daily prices.
  Kept forever. A month is never replaced by one built from less data.
- `weeks/YYYY-Www.json`: closed ISO weeks: markdown waves per shop and day, new lows
  per boot identity, in-size stock changes, first sightings of a generation. Written once.
- `lessons/YYYY-MM.md`: the monthly "what the market did" lesson, with its method and
  caveats. Written once.
- `state.json`: what the record covers, and which lessons were emailed.

Method: a price is the lowest price a listing (URL) showed that day (UTC), on one price
basis: `listing` (what the listing showed; for a shop that prices sizes separately, its
cheapest size) or `size` (the own price of a size a hunt asked for; which size is never
written). The two are never compared or pooled. Only direct reads count, so
Google-discovered sources are excluded. "Same" means within ±2%. The record is read from
this branch's git history, which still holds every observation ever pruned from `prices/`.
"""

#: Written beside the journal so the save script's ``git add journal`` can never publish a
#: temporary left behind by a run cancelled mid-write (``marketlog.write_atomic``).
JOURNAL_GITIGNORE = "# Atomic-write temporaries of dealscout.marketlog.write_atomic\n.*.tmp\n"
