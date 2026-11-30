"""Market log: the price log read as market data, plus its durable monthly rollups.

``pricehistory`` answers one question at run time: *is this price low for this boot?* The
market journal asks different ones. What did each shop do this week? What did the market
do this month, and what did it do in the same month last year? Those need three things
that the run-time log cannot give.

1. **The whole record.** The log keeps 180 days, and until December 2026 it also kept at
   most 200 points per *identity*, which pools every colourway at every shop: the
   most-watched boots kept only 16–20 days. Measured on 2026-11-30, 31,028 of 133,167
   observations survived only in the branch's git history. Every run commits its
   observations to the ``price-history`` branch *before* a later run prunes them, so that
   history is a lossless archive. :func:`harvest` reads it back, whatever the cadence of
   the job that calls it.
2. **One price per listing per day, on one basis.** Runs happen twice a day, and a listing
   seen twice must not outvote a listing seen once. :func:`daily_minima` reduces the log to
   the lowest price each URL showed each day. Every market claim in the journal and the
   ladder is made in that unit. A shop that prices sizes separately logs a wanted size's
   own price (``Observation.size_priced``, roadmap 0.5), where it used to log the
   listing's cheapest size. The two are different measurements, so each listing keeps one
   series per :data:`BASES` entry and the two are never compared or pooled.
3. **Durable rollups.** :class:`Rollup` holds min / median / count per identity, per shop,
   per price basis, per month. It also keeps the full histogram of daily prices, so
   percentiles can be merged *exactly* across months, shops and identities. Rollups are
   small and kept forever, and year-over-year questions are answered from them.

Only **direct** reads count as market evidence. Google Shopping rows link to ``google.com``
under a merchant label, and they are cached discovery data, not prices we read
(``AGENTS.md``: *cache is for discovery links*). They are counted and excluded, never mixed in.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

from .catalogue import Catalogue
from .pricehistory import KEY_FIELDS, Observation, load_history_dir, parse_boot_key

logger = logging.getLogger(__name__)

UNKNOWN = "unknown"

#: The two price bases. ``listing`` is the price a listing showed, which for a shop that
#: prices sizes separately is its cheapest size. ``size`` is the own price of a size the
#: logging hunt asked for, read with that size's stock (roadmap 0.5). Which size is never
#: carried here.
LISTING = "listing"
SIZE = "size"
BASES: tuple[str, ...] = (LISTING, SIZE)

# The key format before cut, closure and rung were appended: brand/silo/generation/tier/
# soleplate/audience. 260 of the 782 identities in the Nov 2026 log still use it. It is
# read as what it is, never padded into the nine-field format: padding it would claim
# that cut, closure and rung were read and found unstated, which they never were.
LEGACY_KEY_FIELDS: tuple[str, ...] = KEY_FIELDS[:6]

_GIT_TIMEOUT_SECONDS = 600


class HistoryUnavailable(RuntimeError):
    """The data branch's git history cannot be read, so the record would be incomplete."""


# ------------------------------------------------------------------------- reading keys


def key_attrs(key: str) -> dict[str, str]:
    """A boot key's named fields, for the current and the legacy six-field format.

    Returns ``{}`` for an empty or malformed key, so an unclassified listing simply has no
    identity rather than a wrong one.
    """
    attrs = parse_boot_key(key)
    if attrs:
        return attrs
    parts = key.split("/") if key else []
    if len(parts) == len(LEGACY_KEY_FIELDS):
        return dict(zip(LEGACY_KEY_FIELDS, parts, strict=True))
    return {}


def host_of(url: str) -> str:
    """The URL's host, lower-cased and without a leading ``www.``."""
    try:
        host = urlsplit(url).netloc.lower()
    except ValueError:
        return ""
    return host.removeprefix("www.")


def is_direct(source: str, url: str) -> bool:
    """True unless the price came through Google Shopping rather than from the shop.

    Google-discovered rows link to a ``google.*`` page under a merchant label
    (``Sportsdirect.de``, ``StockX``). Our own collectors link to the shop itself. The rule
    looks for the Google link rather than requiring ``source`` to equal the host, so a
    future collector that labels its source differently is never dropped in silence.
    ``source`` is kept in the signature for callers that hold only a source name.
    """
    host = host_of(url)
    return bool(host) and "google" not in host.split(".")[:-1]


# -------------------------------------------------------------------- the catalogue view


def _generations(catalogue: Catalogue | None, brand: str, line: str) -> list[dict]:
    if catalogue is None:
        return []
    spec = catalogue.brands.get(brand) or {}
    return list(((spec.get("lines") or {}).get(line) or {}).get("generations") or [])


def generation_status(catalogue: Catalogue | None, brand: str, line: str, generation: str) -> str:
    """The catalogue's status for a keyed generation, or ``unknown``.

    Only a numbered generation can be looked up. Tiempo Maestro, F50 and an unnumbered
    "Predator Elite" all key with an empty generation, and saying "current" for them would
    be a guess: an unnumbered Predator could be a 2022 Edge. The status is the catalogue's
    *current* reading (``last_verified``) applied to the whole record, which is a stated
    caveat wherever it is used.
    """
    if not generation:
        return UNKNOWN
    for entry in _generations(catalogue, brand, line):
        if str(entry.get("gen") or "") == generation:
            return str(entry.get("status") or UNKNOWN)
    return UNKNOWN


def current_generations(catalogue: Catalogue | None, brand: str, line: str) -> tuple[str, ...]:
    """The numbered generations the catalogue calls current for this line."""
    return tuple(
        str(entry["gen"])
        for entry in _generations(catalogue, brand, line)
        if entry.get("gen") is not None and entry.get("status") == "current"
    )


def generation_year(catalogue: Catalogue | None, brand: str, line: str, generation: str) -> int:
    """Launch year of a keyed generation, or 0 when the catalogue does not know it."""
    for entry in _generations(catalogue, brand, line):
        if generation and str(entry.get("gen") or "") == generation:
            return int(entry.get("year") or 0)
    return 0


def generation_name(catalogue: Catalogue | None, brand: str, line: str, generation: str) -> str:
    """How people write a generation: "Phantom GX 2" rather than "phantom 2"."""
    for entry in _generations(catalogue, brand, line):
        if generation and str(entry.get("gen") or "") == generation:
            patterns = entry.get("patterns") or []
            if patterns:
                return _title(str(patterns[0]))
    return _title(" ".join(part for part in (line, generation) if part))


def _title(text: str) -> str:
    """Title case that keeps short codes upper case: "phantom gx 2" -> "Phantom GX 2"."""
    words = []
    for word in text.split():
        words.append(word.upper() if len(word) <= 2 and word.isalpha() else word.capitalize())
    return " ".join(words)


_BRAND_NAMES = {"adidas": "adidas", "new balance": "New Balance"}
_TIER_WORDS = {
    "adult-flagship": "adult flagship",
    "junior-flagship": "junior flagship",
    "takedown": "takedown",
}


def label(key: str, catalogue: Catalogue | None = None) -> str:
    """A reader's name for a boot identity, built from its key alone.

    ``"Nike Phantom GX 2 · adult flagship · FG"``. Unknown and unstated fields are left out
    rather than printed as "unknown".
    """
    attrs = key_attrs(key)
    if not attrs:
        return key
    brand = attrs.get("brand", "")
    name = " ".join(
        part
        for part in (
            _BRAND_NAMES.get(brand, brand.title()),
            generation_name(catalogue, brand, attrs.get("silo", ""), attrs.get("generation", "")),
        )
        if part
    )
    tier = attrs.get("tier", "")
    rung = attrs.get("rung", "")
    tier_word = (
        rung.title()
        if tier == "takedown" and rung and rung != UNKNOWN
        else _TIER_WORDS.get(tier, "")
    )
    bits = [name, tier_word]
    if attrs.get("audience") == "junior" and tier == "takedown":
        bits.append("junior")
    for field_name in ("soleplate", "cut", "closure"):
        value = attrs.get(field_name, "")
        if value and value != UNKNOWN:
            bits.append(value.upper() if field_name == "soleplate" else value)
    return " · ".join(bit for bit in bits if bit)


# --------------------------------------------------------------------------- harvesting


@dataclass(frozen=True)
class Harvest:
    """Every observation the log has held, and how complete that claim is."""

    observations: tuple[Observation, ...]
    from_history: bool  # False: the working tree only, i.e. the pruned log
    commits: int = 0
    skipped: int = 0  # lines that did not parse


def harvest(data_dir: Path, shards: str = "prices", *, use_history: bool = True) -> Harvest:
    """Read every observation ever written to ``data_dir/shards``.

    Two sources, merged and de-duplicated on the sighting (listing, moment, source, price
    basis and size):

    * the working tree, which is the current, pruned log;
    * with ``use_history``, every line any commit ever *added* under ``shards/``, which
      restores what pruning removed.

    A directory that is not the top of its own git checkout is read from the tree only,
    with a warning. That covers a hand-copied ``prices/`` folder. A **shallow** checkout
    raises :class:`HistoryUnavailable`: its history looks complete and is not, which is
    exactly the silent loss this function exists to prevent.
    """
    seen: dict[tuple[str, str, str, bool, str], Observation] = {}
    for points in load_history_dir(data_dir / shards, legacy_path=None).values():
        for observation in points:
            seen.setdefault(_identity(observation), observation)

    commits = skipped = 0
    from_history = False
    if use_history:
        if not _is_checkout_root(data_dir):
            logger.warning(
                "%s is not a git checkout of the data branch; reading the pruned log only",
                data_dir,
            )
        else:
            if _git(data_dir, "rev-parse", "--is-shallow-repository").strip() == "true":
                raise HistoryUnavailable(
                    f"{data_dir} is a shallow checkout; fetch the data branch with full "
                    "history (actions/checkout fetch-depth: 0)"
                )
            lines, commits = _added_lines(data_dir, shards)
            for raw in lines:
                observation = _parse_line(raw)
                if observation is None:
                    skipped += 1
                    continue
                seen.setdefault(_identity(observation), observation)
            from_history = True

    observations = tuple(sorted(seen.values(), key=lambda o: (o.at, o.url, o.source)))
    if skipped:
        logger.warning("harvest: skipped %d unreadable line(s)", skipped)
    logger.info(
        "harvest: %d observation(s)%s",
        len(observations),
        f" from {commits} commit(s) of history" if from_history else " (working tree only)",
    )
    return Harvest(observations, from_history, commits, skipped)


def _identity(observation: Observation) -> tuple[str, str, str, bool, str]:
    return (
        observation.url,
        observation.at.isoformat(),
        observation.source,
        observation.size_priced,
        observation.size,
    )


def _parse_line(raw: str) -> Observation | None:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return Observation.from_dict(data) if isinstance(data, dict) else None


COMMIT_MARKER = "dealscout-commit "


def parse_log(lines: Iterable[str]) -> tuple[list[str], int]:
    """The JSON lines a ``git log -p`` added, and how many commits it covered.

    Pure, so it can be tested without git. An observation is one JSON object per line, so
    an added observation is exactly a line starting ``+{``. File headers (``+++ b/...``) and
    removed lines never match. Commits are counted from the ``--format`` marker line.
    """
    added: list[str] = []
    commits = 0
    for line in lines:
        if line.startswith(COMMIT_MARKER):
            commits += 1
        elif line.startswith("+{"):
            added.append(line[1:].rstrip("\n"))
    return added, commits


def _added_lines(data_dir: Path, shards: str) -> tuple[list[str], int]:
    command = [
        "git",
        "-C",
        str(data_dir),
        "-c",
        "core.quotepath=off",
        "log",
        "-p",
        "-U0",
        "--no-renames",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        f"--format={COMMIT_MARKER}%H",
        "--",
        f"{shards}/",
    ]
    with tempfile.TemporaryFile() as errors:
        with subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=errors,
            text=True,
            encoding="utf-8",
            errors="replace",
        ) as process:
            assert process.stdout is not None
            parsed = parse_log(process.stdout)
            returncode = process.wait(timeout=_GIT_TIMEOUT_SECONDS)
        if returncode != 0:
            errors.seek(0)
            detail = errors.read().decode("utf-8", "replace").strip()
            raise HistoryUnavailable(f"git log failed ({returncode}): {detail}")
    return parsed


def _git(directory: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(directory), *args],
        capture_output=True,
        text=True,
        timeout=_GIT_TIMEOUT_SECONDS,
        check=False,
    )
    if result.returncode != 0:
        raise HistoryUnavailable(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def _is_checkout_root(directory: Path) -> bool:
    """True only when ``directory`` is the top of its own git checkout.

    A folder *inside* another repository would answer ``git log`` with that repository's
    history, which is not the data branch.
    """
    if not directory.is_dir():
        return False
    try:
        top = _git(directory, "rev-parse", "--show-toplevel").strip()
    except (HistoryUnavailable, OSError):
        return False
    return Path(top).resolve() == directory.resolve()


# ---------------------------------------------------------------------- the daily table


@dataclass(frozen=True)
class DailyPrice:
    """The lowest price one listing showed on one UTC day, on one price basis.

    ``in_stock`` is about the sizes the logging hunt asked for. It is True if any sighting
    that day was in stock, False if every sighting that stated stock said no, and None if
    none stated it. The sizes themselves are never carried here: they are a person's,
    and the journal is public.
    """

    day: date
    url: str
    source: str
    key: str  # boot identity; "" when the listing was never classified
    price: float
    in_stock: bool | None
    basis: str = LISTING  # LISTING | SIZE: never compared or pooled with the other


def basis_of(observation: Observation) -> str:
    """The price basis an observation was read on."""
    return SIZE if observation.size_priced else LISTING


def daily_minima(
    observations: Iterable[Observation], *, direct_only: bool = True
) -> list[DailyPrice]:
    """One row per listing per day per price basis, sorted by ``(url, day, basis)``.

    Each row is the lowest price of its kind. The identity is the one the latest sighting
    that day carried, so a catalogue fix made mid-day keys the day the new way.
    """
    rows: dict[tuple[str, date, str], list] = {}
    for observation in sorted(observations, key=lambda o: o.at):
        if direct_only and not is_direct(observation.source, observation.url):
            continue
        day = observation.at.astimezone(UTC).date()
        where = (observation.url, day, basis_of(observation))
        slot = rows.get(where)
        if slot is None:
            rows[where] = [
                observation.source,
                observation.boot_key,
                observation.price,
                observation.in_stock,
            ]
            continue
        slot[2] = min(slot[2], observation.price)
        if observation.boot_key:
            slot[1] = observation.boot_key
        slot[3] = merge_stock(slot[3], observation.in_stock)
    return [
        DailyPrice(
            day=day, url=url, source=source, key=key, price=price, in_stock=stock, basis=basis
        )
        for (url, day, basis), (source, key, price, stock) in sorted(rows.items())
    ]


def merge_stock(left: bool | None, right: bool | None) -> bool | None:
    """Two statements about in-size stock on one day: in stock if either said so."""
    if left is True or right is True:
        return True
    if left is False or right is False:
        return False
    return None


@dataclass(frozen=True)
class Coverage:
    """What the record holds, so every lesson can say what it rests on."""

    observations: int
    direct: int
    excluded_indirect: int
    keyed: int  # direct observations carrying a boot identity
    listings: int
    shops: tuple[str, ...]
    first_day: date | None
    last_day: date | None
    from_history: bool
    size_priced: int = 0  # direct observations on the size basis (a size's own price)


def coverage(harvested: Harvest) -> Coverage:
    """Count what the harvest holds and what the market reading excludes."""
    direct = [o for o in harvested.observations if is_direct(o.source, o.url)]
    days = [o.at.astimezone(UTC).date() for o in direct]
    return Coverage(
        observations=len(harvested.observations),
        direct=len(direct),
        excluded_indirect=len(harvested.observations) - len(direct),
        keyed=sum(1 for o in direct if o.boot_key),
        listings=len({o.url for o in direct}),
        shops=tuple(sorted({o.source for o in direct})),
        first_day=min(days) if days else None,
        last_day=max(days) if days else None,
        from_history=harvested.from_history,
        size_priced=sum(1 for o in direct if basis_of(o) == SIZE),
    )


# --------------------------------------------------------------------- monthly rollups


@dataclass(frozen=True)
class Rollup:
    """One boot identity at one shop on one price basis in one month, in daily minima.

    ``prices`` is the full histogram of daily minima as ``(price, count)`` pairs. It is
    what makes rollups mergeable: a percentile over several months or shops is computed
    exactly from the merged histogram, never by averaging medians. Only rollups of one
    ``basis`` are ever merged.
    """

    month: str  # YYYY-MM
    key: str
    shop: str
    count: int  # daily minima: one per listing per day
    days: int  # distinct days with a sighting
    listings: int  # distinct URLs
    low: float
    median: float
    high: float
    first_day: date
    last_day: date
    prices: tuple[tuple[float, int], ...]
    in_size: tuple[int, int, int] = (0, 0, 0)  # (in stock, out of stock, unstated) days
    basis: str = LISTING

    def to_json(self) -> str:
        return json.dumps(
            {
                "month": self.month,
                "key": self.key,
                "shop": self.shop,
                "basis": self.basis,
                "count": self.count,
                "days": self.days,
                "listings": self.listings,
                "low": self.low,
                "median": self.median,
                "high": self.high,
                "first_day": self.first_day.isoformat(),
                "last_day": self.last_day.isoformat(),
                "prices": [[price, count] for price, count in self.prices],
                "in_size": {
                    "in": self.in_size[0],
                    "out": self.in_size[1],
                    "unstated": self.in_size[2],
                },
            },
            sort_keys=True,
            ensure_ascii=False,
        )

    @classmethod
    def from_dict(cls, data: dict) -> Rollup | None:
        """Parse one stored rollup, or None if the line cannot be trusted."""
        try:
            prices = tuple((float(price), int(count)) for price, count in data["prices"])
            stock = data.get("in_size") or {}
            return cls(
                month=str(data["month"]),
                key=str(data["key"]),
                shop=str(data["shop"]),
                count=int(data["count"]),
                days=int(data["days"]),
                listings=int(data["listings"]),
                low=float(data["low"]),
                median=float(data["median"]),
                high=float(data["high"]),
                first_day=date.fromisoformat(str(data["first_day"])),
                last_day=date.fromisoformat(str(data["last_day"])),
                prices=prices,
                in_size=(
                    int(stock.get("in", 0)),
                    int(stock.get("out", 0)),
                    int(stock.get("unstated", 0)),
                ),
                # A rollup written before prices had a basis was a listing price.
                basis=str(data.get("basis") or LISTING),
            )
        except (KeyError, TypeError, ValueError):
            return None


def rollups(daily: Iterable[DailyPrice]) -> list[Rollup]:
    """Monthly rollups of the classified rows, sorted by ``(month, key, shop, basis)``.

    Unclassified listings (empty key) are left out: an identity rollup cannot hold a
    listing whose identity is unknown. :class:`Coverage` reports how many there were.
    """
    groups: dict[tuple[str, str, str, str], list[DailyPrice]] = {}
    for row in daily:
        if row.key:
            month = row.day.strftime("%Y-%m")
            groups.setdefault((month, row.key, row.source, row.basis), []).append(row)

    result = []
    for (month, key, shop, basis), rows in sorted(groups.items()):
        histogram: dict[float, int] = {}
        for row in rows:
            price = round(row.price, 2)
            histogram[price] = histogram.get(price, 0) + 1
        values = [round(row.price, 2) for row in rows]
        result.append(
            Rollup(
                month=month,
                key=key,
                shop=shop,
                count=len(rows),
                days=len({row.day for row in rows}),
                listings=len({row.url for row in rows}),
                low=min(values),
                median=round(float(median(values)), 2),
                high=max(values),
                first_day=min(row.day for row in rows),
                last_day=max(row.day for row in rows),
                prices=tuple(sorted(histogram.items())),
                in_size=(
                    sum(1 for row in rows if row.in_stock is True),
                    sum(1 for row in rows if row.in_stock is False),
                    sum(1 for row in rows if row.in_stock is None),
                ),
                basis=basis,
            )
        )
    return result


def load_rollups(directory: Path) -> list[Rollup]:
    """Every stored rollup under ``directory`` (``YYYY-MM.jsonl``), oldest month first.

    A missing directory is an empty record.
    """
    if not directory.is_dir():
        return []
    return [row for path in sorted(directory.glob("*.jsonl")) for row in load_rollups_file(path)]


def load_rollups_file(path: Path) -> list[Rollup]:
    """The rollups in one monthly file. A corrupt line is skipped with a warning."""
    rows: list[Rollup] = []
    skipped = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            skipped += 1
            continue
        row = Rollup.from_dict(data) if isinstance(data, dict) else None
        if row is None:
            skipped += 1
        else:
            rows.append(row)
    if skipped:
        logger.warning("rollups: skipped %d unreadable line(s) in %s", skipped, path)
    return rows


@dataclass(frozen=True)
class RollupWrite:
    """Which months changed on disk, and which were kept because the new data was thinner."""

    written: tuple[str, ...] = ()
    kept: tuple[str, ...] = ()


def write_rollups(directory: Path, rows: Sequence[Rollup], *, rebuild: bool = False) -> RollupWrite:
    """Write one ``YYYY-MM.jsonl`` per month, never replacing a month with less data.

    Rollups are the durable record, so a rewrite may only add to them. A stored month is
    replaced only if this run *covers* every stored (boot, shop, basis) row: the row is
    present, starts no later, ends no earlier and holds no fewer days or daily prices.
    Otherwise the stored file is kept and the month is reported in ``kept``. That happens
    when the run could not see the whole history, for example after the data branch was
    squashed or on a ``--no-history`` run. In the open month, new days could otherwise
    outweigh early days the run no longer sees. ``rebuild`` overrides the guard, for a
    deliberate recomputation after a fix.
    """
    directory.mkdir(parents=True, exist_ok=True)
    by_month: dict[str, list[Rollup]] = {}
    for row in rows:
        by_month.setdefault(row.month, []).append(row)

    written, kept = [], []
    for month, month_rows in sorted(by_month.items()):
        path = directory / f"{month}.jsonl"
        if path.exists() and not rebuild:
            fresh = {(r.key, r.shop, r.basis): r for r in month_rows}
            thinner = [
                stored
                for stored in load_rollups_file(path)
                if not _covers(fresh.get((stored.key, stored.shop, stored.basis)), stored)
            ]
            if thinner:
                logger.warning(
                    "rollups %s: this run holds less data than the stored file for %d "
                    "(boot, shop, basis) row(s); keeping the stored month",
                    month,
                    len(thinner),
                )
                kept.append(month)
                continue
        body = "".join(
            r.to_json() + "\n"
            for r in sorted(month_rows, key=lambda r: (r.key, r.shop, r.basis))
        )
        if write_atomic(path, body):
            written.append(month)
    return RollupWrite(tuple(written), tuple(kept))


def _covers(fresh: Rollup | None, stored: Rollup) -> bool:
    """True when a freshly computed rollup holds at least everything the stored one did."""
    return (
        fresh is not None
        and fresh.first_day <= stored.first_day
        and fresh.last_day >= stored.last_day
        and fresh.days >= stored.days
        and fresh.count >= stored.count
    )


def write_atomic(path: Path, text: str) -> bool:
    """Write a file so that a crash leaves the old version or the new one, never half.

    Returns False, and touches nothing, when the file already holds exactly ``text``.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return True
