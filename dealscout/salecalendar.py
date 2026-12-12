"""The sale calendar: when the market discounts, roughly how deep, and on whose say-so.

``data/market/calendar.yaml`` holds the EU and Latvian sale windows from the market
research: France's statutory soldes, Italy's regional saldi, Spain's rebajas, the Nordic
26 December sales, Black Friday and Cyber Monday, Prime Day, the boots buying calendar,
the menswear buying clock, and Latvia's clearance seasons. Latvia has no statutory
calendar, so its windows are a working assumption and say so.

An entry gives its window in one of three ways:

* ``rule``: computed for each year, for windows the law or the trade defines by weekday
  (France's soldes, Black Friday, Cyber Monday);
* ``annual``: the same month and day every year, optionally open-ended when only the
  start is recorded;
* ``dates``: dated one-off windows, such as Italy's 2027 saldi or the 2026–27 boots
  calendar, which stop appearing once they have passed.

Every entry also carries its typical depth (or "unknown"), a source URL, an evidence tag
and ``last_verified``. The shortlist prints the next six weeks as a short block in which
every line links its source, and a line not re-checked within :data:`MAX_AGE_DAYS` says
so rather than passing an old date off as current. The shortlist email and the job
summary also name the file as due for re-verification (``marketdata.overdue``), so the
quarterly refresh cannot be skipped quietly.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from .marketdata import (
    UNKNOWN,
    Provenance,
    load_yaml,
    parse_day,
    provenance,
    provenance_problems,
    stale_entries,
)

logger = logging.getLogger(__name__)

CALENDAR_FILE = "calendar.yaml"
# The research expects sale dates to move every season and asks for a quarterly refresh.
# A month's grace on top lets the refresh be scheduled rather than scrambled for.
MAX_AGE_DAYS = 120
DEFAULT_WEEKS = 6
DEFAULT_LIMIT = 10
SAYS_LIMIT = 60  # characters; the depth phrase sits on a phone-width line

_WED, _THU = 2, 3


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    following = date(year + (month == 12), month % 12 + 1, 1)
    last = following - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def france_winter_soldes(year: int) -> date:
    """The second Wednesday of January, or the first when the second falls after the 12th."""
    second = _nth_weekday(year, 1, _WED, 2)
    return second if second.day <= 12 else second - timedelta(days=7)


def france_summer_soldes(year: int) -> date:
    """The last Wednesday of June, or the penultimate when the last falls after the 28th."""
    last = _last_weekday(year, 6, _WED)
    return last if last.day <= 28 else last - timedelta(days=7)


def black_friday(year: int) -> date:
    """The day after the fourth Thursday of November (US Thanksgiving)."""
    return _nth_weekday(year, 11, _THU, 4) + timedelta(days=1)


def cyber_monday(year: int) -> date:
    """The Monday after Black Friday."""
    return black_friday(year) + timedelta(days=3)


RULES: dict[str, Callable[[int], date]] = {
    "france-winter-soldes": france_winter_soldes,
    "france-summer-soldes": france_summer_soldes,
    "black-friday": black_friday,
    "cyber-monday": cyber_monday,
}


@dataclass(frozen=True)
class Depth:
    """How deep a window usually cuts: a percentage range, or None when not recorded."""

    low: float | None
    high: float | None
    says: str  # the short phrase a reader sees, e.g. "−20…30% first, −40…50% later"


@dataclass(frozen=True)
class Entry:
    """One calendar entry, however its window is defined."""

    id: str
    name: str
    market: str
    categories: tuple[str, ...]
    depth: Depth
    provenance: Provenance
    note: str = ""
    label: str = ""  # replaces the computed dates when they are approximate
    rule: str = ""
    days: int = 1
    annual: tuple[tuple[int, int], tuple[int, int] | None] | None = None
    dates: tuple[tuple[date, date | None], ...] = ()

    def windows(self, year: int) -> list[Window]:
        """The occurrences of this entry that start in ``year``."""
        if self.rule:
            start = RULES[self.rule](year)
            return [Window(self, start, start + timedelta(days=self.days - 1))]
        if self.annual is not None:
            (sm, sd), end = self.annual
            start = date(year, sm, sd)
            if end is None:
                return [Window(self, start, None)]
            em, ed = end
            # A window like late December to January ends in the following year.
            stop = date(year + ((em, ed) < (sm, sd)), em, ed)
            return [Window(self, start, stop)]
        return [Window(self, start, end) for start, end in self.dates if start.year == year]

    def applies_to(self, category: str) -> bool:
        return "all" in self.categories or (bool(category) and category in self.categories)


@dataclass(frozen=True)
class Window:
    """One occurrence of an entry. ``end`` is None when only the start is recorded."""

    entry: Entry
    start: date
    end: date | None

    def overlaps(self, first: date, last: date) -> bool:
        # An open-ended window is placed on its start day only. Showing it after it began
        # would claim it is still running, which nobody recorded.
        return self.start <= last and (self.end or self.start) >= first

    def when(self, today: date) -> str:
        """The window as a reader should see it, relative to ``today``."""
        if self.entry.label:
            return self.entry.label
        if self.end is None:
            return f"from {_short(self.start)}"
        if self.start == self.end:
            return _short(self.start)
        if self.start < today <= self.end:
            return f"now – {_short(self.end)}"
        return f"{_short(self.start)} – {_short(self.end)}"


def _short(day: date) -> str:
    return f"{day.day} {day:%b}"


def windows_between(entries: tuple[Entry, ...] | list[Entry], first: date, last: date) -> list[Window]:
    """Every occurrence overlapping ``first``..``last`` (inclusive), earliest first."""
    found: list[Window] = []
    for entry in entries:
        for year in range(first.year - 1, last.year + 1):
            found.extend(w for w in entry.windows(year) if w.overlaps(first, last))
    return sorted(found, key=lambda w: (w.start, w.entry.name))


def next_weeks(
    entries: tuple[Entry, ...] | list[Entry],
    today: date,
    category: str = "",
    weeks: int = DEFAULT_WEEKS,
) -> list[Window]:
    """The windows running or starting in the next ``weeks`` weeks that apply to ``category``."""
    last = today + timedelta(weeks=weeks)
    relevant = [e for e in entries if e.applies_to(category)]
    return windows_between(relevant, today, last)


def render_block(
    windows: list[Window],
    today: date,
    weeks: int = DEFAULT_WEEKS,
    limit: int = DEFAULT_LIMIT,
    max_age_days: int = MAX_AGE_DAYS,
) -> str:
    """The "next N weeks" block for an email: one short line per window, each with its source.

    The link text is the evidence word ("source", "inference", "leak"), so a guess never
    reads like a verified date. A window whose entry has not been re-checked within
    ``max_age_days`` says when it last was.
    """
    lines = [f"### 📅 Next {weeks} weeks in the market\n"]
    if not windows:
        lines.append(f"_Nothing recorded in the sale calendar for the next {weeks} weeks._")
        return "\n".join(lines) + "\n"
    lines.append("_Sale windows from the market calendar; each line links its source._\n")
    for window in windows[:limit]:
        entry = window.entry
        prov = entry.provenance
        line = (
            f"- **{window.when(today)}** · {entry.name} · {entry.depth.says} · "
            f"[{prov.evidence_word}]({prov.source})"
        )
        if prov.is_stale(today, max_age_days):
            line += f" · _not re-checked since {prov.last_verified.isoformat()}_"
        lines.append(line)
    if len(windows) > limit:
        lines.append(f"- _…and {len(windows) - limit} more in data/market/calendar.yaml._")
    return "\n".join(lines) + "\n"


def next_weeks_block(category: str, today: date, weeks: int = DEFAULT_WEEKS) -> str:
    """The shipped calendar's next ``weeks`` weeks for ``category``, rendered for an email."""
    return render_block(next_weeks(load(), today, category, weeks), today, weeks)


def _month_day(value: object) -> tuple[int, int] | None:
    try:
        month, day = (int(part) for part in str(value).strip().split("-"))
        date(2001, month, day)  # a non-leap year: a 29 February window would vanish
    except (TypeError, ValueError):
        return None
    return month, day


def validate(data: dict, today: date | None = None) -> list[str]:
    """Everything wrong with a calendar file. An empty list means it can be loaded."""
    rows = data.get("entries")
    if not isinstance(rows, list) or not rows:
        return ["calendar: expected a non-empty list of entries"]
    problems: list[str] = []
    seen: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            problems.append(f"calendar[{index}]: expected a mapping")
            continue
        eid = str(row.get("id") or "").strip()
        where = f"calendar.{eid or index}"
        if not eid:
            problems.append(f"calendar[{index}]: no id")
        elif eid in seen:
            problems.append(f"{where}: duplicate id")
        seen.add(eid)
        problems.extend(provenance_problems(row, where, today))
        for key in ("name", "market"):
            if not str(row.get(key) or "").strip():
                problems.append(f"{where}: no {key}")
        if not row.get("categories"):
            problems.append(f"{where}: no categories")
        problems.extend(_when_problems(row.get("when"), where))
        problems.extend(_depth_problems(row.get("depth"), where))
    return problems


def _when_problems(when: object, where: str) -> list[str]:
    if not isinstance(when, dict) or len(set(when) & {"rule", "annual", "dates"}) != 1:
        return [f"{where}: when must have exactly one of rule, annual or dates"]
    if "rule" in when:
        problems = []
        if when["rule"] not in RULES:
            problems.append(f"{where}: unknown rule {when['rule']!r}; use {sorted(RULES)}")
        days = when.get("days", 1)
        if isinstance(days, bool) or not isinstance(days, int) or days < 1:
            problems.append(f"{where}: rule days must be a whole number of at least 1")
        return problems
    if "annual" in when:
        annual = when["annual"]
        if not isinstance(annual, dict) or _month_day(annual.get("start")) is None:
            return [f"{where}: annual.start must be a month-day such as '12-26'"]
        end = annual.get("end")
        if end is not None and _month_day(end) is None:
            return [f"{where}: annual.end must be a month-day or null"]
        return []
    dates = when["dates"]
    if not isinstance(dates, list) or not dates:
        return [f"{where}: dates must be a non-empty list"]
    problems = []
    for span in dates:
        start = parse_day(span.get("start")) if isinstance(span, dict) else None
        if start is None:
            problems.append(f"{where}: each dates item needs a start date")
            continue
        end = span.get("end")
        if end is not None and (parse_day(end) is None or parse_day(end) < start):
            problems.append(f"{where}: an end must be a date on or after its start")
    return problems


def _depth_problems(depth: object, where: str) -> list[str]:
    if not isinstance(depth, dict) or "pct" not in depth:
        return [f"{where}: depth.pct is required (a [low, high] range, or unknown)"]
    problems = []
    says = str(depth.get("says") or "").strip()
    if not says:
        problems.append(f"{where}: depth.says is required, the phrase a reader sees")
    elif len(says) > SAYS_LIMIT:
        problems.append(f"{where}: depth.says is longer than {SAYS_LIMIT} characters")
    pct = depth["pct"]
    if isinstance(pct, str) and pct.strip().lower() == UNKNOWN:
        return problems
    ok = (
        isinstance(pct, list)
        and len(pct) == 2
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 100 for v in pct)
        and pct[0] <= pct[1]
    )
    if not ok:
        problems.append(f"{where}: depth.pct must be [low, high] percentages or unknown")
    return problems


def stale(data: dict, today: date, max_age_days: int = MAX_AGE_DAYS) -> list[tuple[str, date]]:
    """The entries not re-checked within ``max_age_days``, as ``(where, last_verified)``."""
    rows = [row for row in data.get("entries") or [] if isinstance(row, dict)]
    return stale_entries(((f"calendar.{row.get('id')}", row) for row in rows), today, max_age_days)


def _entry(row: dict) -> Entry:
    when = row["when"]
    depth = row["depth"]
    pct = depth["pct"]
    low, high = (None, None) if isinstance(pct, str) else (float(pct[0]), float(pct[1]))
    annual = None
    if "annual" in when:
        start = _month_day(when["annual"]["start"])
        end = when["annual"].get("end")
        annual = (start, _month_day(end) if end is not None else None)
    dates = tuple(
        (parse_day(span["start"]), parse_day(span["end"]) if span.get("end") is not None else None)
        for span in when.get("dates") or ()
    )
    return Entry(
        id=str(row["id"]).strip(),
        name=str(row["name"]).strip(),
        market=str(row["market"]).strip(),
        categories=tuple(str(c).strip() for c in row["categories"]),
        depth=Depth(low=low, high=high, says=str(depth["says"]).strip()),
        provenance=provenance(row),
        note=" ".join(str(row.get("note") or "").split()),
        label=str(row.get("label") or "").strip(),
        rule=str(when.get("rule") or ""),
        days=int(when.get("days", 1)),
        annual=annual,  # type: ignore[arg-type]
        dates=dates,  # type: ignore[arg-type]
    )


def entries(data: dict) -> tuple[Entry, ...]:
    """Calendar entries from a mapping in ``calendar.yaml``'s shape. Raises if any is invalid.

    The golden set states its sale windows this way, so a case is checked by the same
    rules as the shipped calendar.
    """
    problems = validate(data)
    if problems:
        raise ValueError("sale calendar is invalid:\n  " + "\n  ".join(problems))
    return tuple(_entry(row) for row in data["entries"])


@functools.lru_cache(maxsize=4)
def load(data_dir: Path | None = None) -> tuple[Entry, ...]:
    """The shipped calendar. Raises if any entry is unsourced, undated or malformed."""
    return entries(load_yaml(CALENDAR_FILE, data_dir))
