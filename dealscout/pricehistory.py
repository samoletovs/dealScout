"""Price memory — what a product has *actually* been selling for.

The email can already say "RRP €330, -70%". That number comes from the retailer, and
retailers set it themselves: a "was" price is often a launch price from two seasons ago
that nobody ever paid. So a headline discount is evidence about the retailer's marketing,
not about whether this is a good moment to buy.

The question the owner is actually asking is *"is this price low for this boot?"*, and
answering it needs the one thing the monitor never kept: prices over time. The monitor's
ledger stores the **last** price and the best ever, both of which are single numbers with
no shape — you cannot ask them what the usual price is, or how long today's price has held.

So this module keeps an append-only log of observations (one per product per run) and
turns it into a :class:`PriceMemory` — a structured, unopinionated read that the renderer
decides how to word.

The hard part is **restraint**. With two observations you cannot claim "lowest in 90 days",
and saying so would be exactly the confident-and-wrong statement this project refuses.
Below a floor of observations *and* of elapsed time, :class:`PriceMemory` says so in a
field of its own — ``enough_history=False``, every claim left ``None`` — rather than
returning a zero that reads like a measurement.

State lives beside the monitor's ledger under ``state/``. It is disposable: a missing or
corrupt history means "no opinion", never a crash, and costs at most a few quiet runs.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median

from .models import Product
from .monitor import canonical_url, in_stock

logger = logging.getLogger(__name__)

# The identity a price is *about*: the boot, not the listing. A URL is a retailer's
# identifier — the same Predator Elite is a different URL at every shop, so keying price
# memory on the URL answers "cheapest this *listing* has been", never "cheapest this
# *boot* has been anywhere", which is the claim an honest cross-retailer archive makes.
# These are the attributes that make two listings the same boot: brand, silo (model line),
# generation, tier, the soleplate the boot is built on and the audience the size grid is
# cut for. They are resolved once, by the same catalogue/vocabulary path the judge uses,
# and passed in — this module stays dependency-light and never disagrees with the judge
# about what a boot is.
#
# **Soleplate is in the key, and this is a correctness rule, not an optimisation.** The FG
# and SG of the same boot are different SKUs at different prices and are *not substitutes*:
# a firm-ground player cannot wear soft-ground studs on turf. Pooling them would let the
# Scout quote an SG clearance price as the low for an FG boot — the confident, checkable,
# and wrong price claim this whole project exists to refuse. So when a listing does not
# state its soleplate, the honest reading is a distinct "unknown" bucket, *not* a merge
# into the FG history: a missed pooling (two FG listings that don't share history because
# one stayed silent) costs a little depth; a wrong merge costs the trust the number carries.
#
# Colourway is deliberately **not** in the key. A Mercurial in blue and the same Mercurial
# in white are the same boot, and pooling colourways is exactly what lets the archive say
# "this boot has been cheaper than this". It is stored as an attribute on the observation
# all the same, because a discontinued colourway is often *why* a price fell — the drop is
# real, and the colourway is the explanation the renderer may want to show.
_IDENTITY_ATTRS: tuple[str, ...] = (
    "brand",
    "silo",
    "generation",
    "tier",
    "soleplate",
    "cut",
    "closure",
    "rung",
)

# The key's field order, written once so ``boot_key`` and ``parse_boot_key`` cannot drift.
# ``audience`` sits between soleplate and cut: it is derived rather than read from a title,
# so it is absent from ``_IDENTITY_ATTRS`` but present here.
KEY_FIELDS: tuple[str, ...] = (
    "brand",
    "silo",
    "generation",
    "tier",
    "soleplate",
    "audience",
    "cut",
    "closure",
    "rung",
)

# Fields that key as the literal ``unknown`` when a listing does not state them, rather than
# as empty. The distinction is deliberate and load-bearing: an unstated soleplate must be
# its own bucket and never fold into a stated one, whereas an unstated silo or audience is
# simply absent from the identity.
_KEY_DEFAULTS_UNKNOWN: frozenset[str] = frozenset({"soleplate", "cut", "closure", "rung"})

DEFAULT_HISTORY_PATH = Path("state/prices.jsonl")
# Where the durable log lives: a directory of monthly shards (``prices/2026-08.jsonl``),
# committed to a dedicated ``price-history`` git branch by the workflows rather than kept in
# ``actions/cache``. This is the storage decision, and it has a reversal condition written
# down so a later reader can see when it stops being right:
#
#   Why a git data branch, not Azure Blob/Table. The price log's whole purpose is to be
#   readable when the public site is *built*, not only by the cron that writes it. A git
#   branch satisfies that for free: the site's build already checks out the repo, so it can
#   read the JSONL with no credentials and no Azure dependency at launch — which matters
#   because deployment is currently gated on a personal Azure login, and a storage design
#   that needed Azure would put the price history behind that same blocker. Blob/Table would
#   add an auth dependency to the one artefact that most needs to be trivially readable.
#
#   Why monthly shards, and what bounds them. A single ever-growing file would make every
#   daily commit rewrite the whole log and would eventually be unreasonable to check out.
#   Sharding by month keeps each file small and each commit a small append; ``prune`` at
#   ``DEFAULT_KEEP_DAYS`` (180) then drops whole months once they age out, so the branch
#   holds roughly six monthly files, not an unbounded history.
#
#   What would change the answer. Move off the git branch to Blob/Table when either the log
#   outgrows what is sane to commit — order tens of megabytes, i.e. the point where a fresh
#   checkout of the branch is a cost in itself — or the site needs *server-side queries*
#   over the history (filtering, aggregation per boot on demand) rather than a static read
#   of the whole log at build time. Both are post-launch problems; neither is true today.
DEFAULT_HISTORY_DIR = Path("prices")
DEFAULT_KEEP_DAYS = 180
# Per listing (one URL), never per boot: see ``prune``. Two hunts a day and the Saturday
# shortlist log a listing about 386 times in 180 days (measured maximum on 2026-11-30:
# 2.19 a day), so 500 keeps the whole window with room for manual runs. ``keep_days``
# decides what is kept; this only bounds a listing that some runaway schedule logs far
# more often than that.
DEFAULT_MAX_POINTS = 500
# The floor below which the honest answer is "not enough history yet". Three observations
# spread over a week is the least that can distinguish a real low from the first two
# numbers we happened to see.
DEFAULT_MIN_OBSERVATIONS = 3
DEFAULT_MIN_SPAN_DAYS = 7.0

# Prices are money, so compare them at cent resolution rather than by float identity.
_CENT = 0.005


@dataclass(frozen=True)
class Observation:
    """One sighting of one product's price at one moment.

    ``url`` keys the retailer's listing (tracking-stripped), so a run can link exactly what
    it saw. ``boot_key`` keys the *boot* — a stable identity (brand, silo, generation, tier,
    soleplate, audience, collar cut) resolved from the catalogue — so price memory can answer
    "cheapest this boot has been, at any shop". It is empty when the boot could not be
    classified (the catalogue's honest ``unknown``), in which case the memory falls back to
    the URL rather than merging two boots it cannot tell apart. ``size`` pins the specific EU
    size a per-size price refers to, so a junior EU 37 low is never contaminated by an adult
    EU 44 of the "same" model — just as the soleplate in ``boot_key`` keeps an SG price from
    ever standing in for an FG one.
    """

    url: str  # canonical (tracking-stripped), so it keys the same across runs
    price: float
    at: datetime
    source: str = ""
    in_stock: bool | None = None  # None = the page never said
    boot_key: str = ""  # resolved boot identity; "" when the boot is unclassified
    size: str = ""  # the EU size this price/stock is for; "" when the page never said
    # True when ``price`` is one size's own price, read beside that size's stock; False when
    # it is the listing's price, which for a shop that prices sizes separately is its
    # cheapest size. The two are different measurements and are never compared. Lines
    # written before this field existed were all listing prices, and read back as such.
    size_priced: bool = False
    # The prior price the shop printed beside this very price (roadmap 1.4): its amount, its
    # benchmark (``lowest-prior`` is the legal 30-day low, L; a median or a lowest-ever is
    # recorded as what it is) and its window in days. The shop and channel are ``source``
    # and ``url``. Written only when the shop printed one, so every other line is unchanged,
    # and only when it speaks about ``price``: a low read beside the listing's price says
    # nothing about one size's own price.
    prior_price: float | None = None
    prior_benchmark: str = ""
    prior_days: int = 0

    def to_json(self) -> str:
        """Serialise to a single JSONL line."""
        data: dict[str, object] = {
            "url": self.url,
            "price": self.price,
            "at": self.at.isoformat(),
            "source": self.source,
            "in_stock": self.in_stock,
            "boot_key": self.boot_key,
            "size": self.size,
        }
        if self.size_priced:
            # Written only when true, so every listing-priced line is unchanged.
            data["size_priced"] = True
        if self.prior_price is not None:
            data["prior_price"] = self.prior_price
            data["prior_benchmark"] = self.prior_benchmark
            data["prior_days"] = self.prior_days
        return json.dumps(data, sort_keys=True)

    @classmethod
    def from_dict(cls, data: dict) -> Observation | None:
        """Parse one logged observation, or None if the line cannot be trusted.

        ``boot_key`` and ``size`` default to empty when absent, so a log written before the
        identity fields existed still reads — the old lines simply key on their URL, as
        they always did, and new lines key on the boot.
        """
        try:
            url = str(data["url"]).strip()
            price = float(data["price"])
            at = datetime.fromisoformat(str(data["at"]))
        except (KeyError, TypeError, ValueError):
            return None
        if not url:
            return None
        if at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        stock = data.get("in_stock")
        prior = _positive(data.get("prior_price"))
        return cls(
            url=url,
            price=price,
            at=at,
            source=str(data.get("source") or ""),
            in_stock=bool(stock) if stock is not None else None,
            boot_key=str(data.get("boot_key") or ""),
            size=str(data.get("size") or ""),
            size_priced=data.get("size_priced") is True,
            prior_price=prior,
            prior_benchmark=str(data.get("prior_benchmark") or "") if prior else "",
            prior_days=_whole(data.get("prior_days")) if prior else 0,
        )

    @property
    def key(self) -> str:
        """What this observation is *about*: the boot when known, else the listing.

        A resolved boot key lets two retailers' listings of one boot share a price history;
        an unclassified boot has no honest identity to share, so it keeps its own URL and is
        never silently folded into another.
        """
        return self.boot_key or self.url


def boot_key(attrs: dict[str, str]) -> str:
    """A stable identity string for a boot, from already-resolved attributes.

    ``brand/silo/generation/tier/soleplate/audience/cut/closure`` — the fields that make
    two listings the same boot. Pure and closed over its input: the caller resolves
    attributes via the catalogue (the same path the judge uses) and passes them here, so
    this module needs no catalogue dependency and can never read a title by an older rule
    than the judge.

    Soleplate carries a hard rule: it is part of the key, and an *unstated* soleplate keys
    as ``unknown`` rather than being folded into any stated one. FG and SG are different
    boots at different prices and are not substitutes, so quoting one as the low for the
    other is the dishonesty this project refuses — the missed pooling of a silent listing
    is the cheaper mistake.

    Collar cut follows that rule exactly, for the same reason. Nike sells "Phantom 6 High"
    and "Phantom 6 Low" as separate boots under one model name, priced €30 apart on the
    same shelf, and the production log had 64 observations pooled across three such keys
    with spreads up to €82.

    The takedown rung is the same problem one level up, and larger. `takedown` is the right
    answer for the judge, whose question is "flagship or not"; it is the wrong answer for
    an identity, because Pro, League, Club and Academy are different boots. The production
    log pooled a Superfly 11 Club at €60 with a Superfly 11 Pro at €180 under one key — 371
    observations across 36 keys, with spreads reaching €223. A flagship has no rung, so it
    keys as ``unknown`` and nothing about flagship pooling changes.

    Both are appended rather than inserted, so the field order of every earlier key is
    unchanged and an old key still reads the same for its leading segments.

    Closure follows it once more, and for a distinction adidas draws by word rather than by
    silo: "Predator Elite Laceless FG" is a different, pricier boot than "Predator Elite
    FG", yet #42 correctly strips ``laceless`` as tier *noise* so the two share a tier — and
    without closure in the key they therefore shared an identity. The production log pooled
    32 keys across adidas Copa/F50/Predator, the laced low standing in €55 under the true
    laceless low on Predator Elite FG. An unstated closure keys as ``unknown`` (the laced
    default), never folded into a stated one; appended last for the same field-stability
    reason as cut.

    Returns ``""`` when the identity is too thin to trust — no brand, or the catalogue
    declined to name a tier. An empty key is the signal to fall back to the URL, never a
    key that would merge every unclassified boot into one.
    """
    values = {name: str(attrs.get(name) or "").strip().lower() for name in _IDENTITY_ATTRS}
    if not values["brand"] or not values["tier"] or values["tier"] == "unknown":
        return ""
    values["audience"] = _audience(attrs)
    return "/".join(
        values.get(field) or ("unknown" if field in _KEY_DEFAULTS_UNKNOWN else "")
        for field in KEY_FIELDS
    )


def parse_boot_key(key: str) -> dict[str, str]:
    """A boot key read back as named fields.

    Exists so a test can say which field it means. Assertions on ``key.split("/")[7]`` —
    or worse, ``key.endswith("/laceless")`` — broke three times in two days as fields were
    appended, and once they broke *silently*: a check for a trailing ``unknown`` kept
    passing after a new field landed, because the new field was also ``unknown``. A test
    that passes for the wrong reason is worse than one that fails.

    Reads the same ``KEY_FIELDS`` that ``boot_key`` writes, so the two cannot drift apart.
    Returns ``{}`` for an empty or malformed key rather than raising, because the caller is
    usually inspecting a log line whose provenance it does not control.
    """
    parts = key.split("/")
    if not key or len(parts) != len(KEY_FIELDS):
        return {}
    return dict(zip(KEY_FIELDS, parts, strict=True))


def _audience(attrs: dict[str, str]) -> str:
    """Who the size grid is cut for: 'junior', 'adult', or '' when unstated.

    A junior flagship and an adult flagship are different boots at different prices, so the
    audience belongs in the identity. It is read from the tier first (the catalogue marks a
    junior flagship as such) and the ``fit`` attribute second.
    """
    tier = str(attrs.get("tier") or "").strip().lower()
    if tier.startswith("junior"):
        return "junior"
    if tier.startswith("adult"):
        return "adult"
    fit = str(attrs.get("fit") or "").strip().lower()
    return fit if fit in {"junior", "adult"} else ""



@dataclass(frozen=True)
class PriceMemory:
    """What the history supports saying about one price — and nothing more.

    ``enough_history`` is the whole point of the type. When it is False the history is too
    thin to carry a claim and every other field is ``None``, so a renderer cannot mistake
    "we have not looked long enough" for "it is €0 above its low".
    """

    observations: int
    span_days: float
    enough_history: bool
    low: float | None = None
    median: float | None = None
    high: float | None = None
    is_lowest: bool | None = None
    above_low: float | None = None  # ≥ 0
    above_median: float | None = None  # signed: negative means below the usual price
    days_at_price: float | None = None
    # The same reading over this listing's own sightings only: what this shop was seen
    # charging on this page. The boot-wide reading above pools every shop, which answers
    # "is this cheap for the boot?"; this one is the honest counterpart to the shop's own
    # "was" price, which is a claim about this listing's past (dealscout.discount).
    listing: PriceMemory | None = None


@dataclass(frozen=True)
class HistoryConfig:
    """Where the history lives, how much of it is kept, and when it may be quoted."""

    path: Path = DEFAULT_HISTORY_PATH
    dir: Path = DEFAULT_HISTORY_DIR
    keep_days: int = DEFAULT_KEEP_DAYS
    max_points: int = DEFAULT_MAX_POINTS
    min_observations: int = DEFAULT_MIN_OBSERVATIONS
    min_span_days: float = DEFAULT_MIN_SPAN_DAYS

    @classmethod
    def from_config(cls, config: dict) -> HistoryConfig:
        """Read the limits from the existing ``monitor:`` block, defaulting silently.

        ``DEALSCOUT_PRICE_HISTORY_DIR`` in the environment overrides the configured
        directory, so a workflow can point the durable store at the branch it has just
        checked out without editing config. Env wins because it is the deployment's fact
        about where the log physically lives, not the user's preference about limits.
        """
        block = config.get("monitor") or {}
        env_dir = os.getenv("DEALSCOUT_PRICE_HISTORY_DIR")
        return cls(
            path=Path(block.get("price_history_path") or DEFAULT_HISTORY_PATH),
            dir=Path(env_dir or block.get("price_history_dir") or DEFAULT_HISTORY_DIR),
            keep_days=_positive_int(block.get("price_history_days"), DEFAULT_KEEP_DAYS),
            max_points=_positive_int(block.get("price_history_max_points"), DEFAULT_MAX_POINTS),
            min_observations=_positive_int(
                block.get("price_min_observations"), DEFAULT_MIN_OBSERVATIONS
            ),
            min_span_days=_positive_float(block.get("price_min_span_days"), DEFAULT_MIN_SPAN_DAYS),
        )


def _positive_int(value: object, fallback: int) -> int:
    try:
        parsed = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return fallback
    return parsed if parsed > 0 else fallback


def _positive_float(value: object, fallback: float) -> float:
    try:
        parsed = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return fallback
    return parsed if parsed > 0 else fallback


def _positive(value: object) -> float | None:
    """A logged amount, or None when it is missing or not a positive number."""
    return _positive_float(value, 0.0) or None


def _whole(value: object) -> int:
    return _positive_int(value, 0)


def observe(
    products: Iterable[Product],
    wanted_sizes: tuple[str, ...] = (),
    now: datetime | None = None,
    identify: Callable[[Product], tuple[str, str]] | None = None,
) -> list[Observation]:
    """One observation per product per source for this run.

    ``identify`` resolves a product to its ``(boot_key, size)`` — the caller supplies it
    because the caller already holds the hunt and vocabulary the catalogue needs, and this
    keeps the module dependency-light. Without it an observation keys on its URL alone, as
    it always did.

    Two hunts can reach the same boot, and a listing can link it twice with different click
    tracking. Logging each sighting would let a popular product outvote itself and make the
    median a measure of how often we saw it rather than what it cost — so a run keeps one
    observation per ``(boot, source)``, the cheapest. Sibling colourways of one boot at one
    shop are one boot, and the cheaper of them is what the boot costs there; keeping
    whichever came last threw that price away. It is deliberately not one per *boot*: two
    shops selling the same boot at two prices are the whole point of a cross-retailer low,
    and collapsing them would throw away the cheaper one.

    Prices are only deduplicated like with like. A size's own price competes only with the
    same size's own price, never with a listing price, which may be a cheaper size nobody
    asked for (``size_priced``).
    """
    stamp = now or datetime.now(UTC)
    kept: dict[tuple[str, str, str], Observation] = {}
    for product in products:
        url = canonical_url(product.url)
        key, size = identify(product) if identify else ("", "")
        printed = product.prior_price
        if printed is not None and not (printed.price > 0 and printed.applies_to(product.price)):
            printed = None
        observation = Observation(
            url=url,
            price=product.price,
            at=stamp,
            source=product.source,
            in_stock=in_stock(product, wanted_sizes),
            boot_key=key,
            size=size,
            size_priced=bool(product.priced_size),
            prior_price=printed.price if printed else None,
            prior_benchmark=printed.benchmark if printed else "",
            prior_days=printed.days if printed else 0,
        )
        # Dedupe within the run on (boot-or-listing, source, the size the price is for),
        # cheapest kept: the same boot at two shops is two observations, two colourways at
        # one shop are one. An empty priced size is the listing's price.
        slot = (observation.key, product.source, product.priced_size)
        held = kept.get(slot)
        if held is None or observation.price < held.price - _CENT:
            kept[slot] = observation
    return list(kept.values())


def load_history(path: Path = DEFAULT_HISTORY_PATH) -> dict[str, list[Observation]]:
    """Read the log into per-product observations, oldest first.

    A missing, unreadable or partly corrupt file yields no opinion rather than an error:
    the history is an optimisation, and a run that cannot read it must still run.
    """
    if not path.exists():
        return {}
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning("price history unreadable (%s) — no price opinion this run", exc)
        return {}

    history: dict[str, list[Observation]] = {}
    skipped = 0
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            skipped += 1
            continue
        observation = Observation.from_dict(data) if isinstance(data, dict) else None
        if observation is None:
            skipped += 1
            continue
        history.setdefault(observation.key, []).append(observation)

    if skipped:
        logger.warning("price history: skipped %d unreadable line(s)", skipped)
    for observations in history.values():
        observations.sort(key=lambda o: o.at)
    return history


def append(observations: Sequence[Observation], path: Path = DEFAULT_HISTORY_PATH) -> Path:
    """Append this run's observations to the log, creating the directory if needed."""
    if not observations:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for observation in observations:
            fh.write(observation.to_json() + "\n")
    logger.info("price history: +%d observation(s) -> %s", len(observations), path)
    return path


def extend(
    history: dict[str, list[Observation]], observations: Sequence[Observation]
) -> dict[str, list[Observation]]:
    """Return a NEW history with these observations folded in (input untouched).

    Lets a run read its own fresh observation, so "cheapest seen" is a claim about the
    price in front of the reader rather than about the previous run's.
    """
    merged = {key: list(points) for key, points in history.items()}
    for observation in observations:
        merged.setdefault(observation.key, []).append(observation)
    for points in merged.values():
        points.sort(key=lambda o: o.at)
    return merged


def prune(
    history: dict[str, list[Observation]],
    keep_days: int = DEFAULT_KEEP_DAYS,
    max_points: int = DEFAULT_MAX_POINTS,
    now: datetime | None = None,
) -> dict[str, list[Observation]]:
    """Bound the log by age, and each listing by its number of observations, newest kept.

    Twice-daily runs over a thousand products would otherwise write three quarters of a
    million lines a year, and the oldest of them describe a boot nobody now sells.

    The cap counts one listing's observations (a URL within its boot identity), not the
    identity's. An identity pools every colourway at every shop, so a cap on the identity
    starved exactly the boots watched most: on 2026-11-30, 147 identities sat at a
    200-point cap and the busiest kept 16 of their 180 days. Every listing now keeps the
    whole window, so the identity does too.
    """
    cutoff = (now or datetime.now(UTC)) - timedelta(days=max(1, keep_days))
    cap = max(1, max_points)
    kept: dict[str, list[Observation]] = {}
    for key, points in history.items():
        fresh = sorted((p for p in points if p.at >= cutoff), key=lambda o: o.at)
        per_listing: dict[str, int] = {}
        newest_first: list[Observation] = []
        for point in reversed(fresh):
            count = per_listing.get(point.url, 0)
            if count < cap:
                per_listing[point.url] = count + 1
                newest_first.append(point)
        if newest_first:
            kept[key] = newest_first[::-1]
    dropped = sum(len(p) for p in history.values()) - sum(len(p) for p in kept.values())
    if dropped:
        logger.info("price history: pruned %d observation(s)", dropped)
    return kept


def rewrite(history: dict[str, list[Observation]], path: Path = DEFAULT_HISTORY_PATH) -> Path:
    """Replace the log with exactly this history, in chronological order.

    Appending is what makes a run's observation durable even if the run later fails;
    rewriting is how the log is bounded. Doing both means a crash costs an unpruned file
    rather than a lost observation.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    points = sorted((p for group in history.values() for p in group), key=lambda o: (o.at, o.url))
    path.write_text("".join(p.to_json() + "\n" for p in points), encoding="utf-8")
    logger.info("price history: %d observation(s) -> %s", len(points), path)
    return path


# ------------------------------------------------------------ the durable monthly store
#
# The functions above operate on one flat file — the shape the log had when it lived in a
# per-run cache. The ones below operate on a *directory of monthly shards*, the shape it
# takes on the durable git branch. They are deliberately a thin layer over the same
# ``Observation`` serialisation: a shard is just a flat log for one month, so ``load`` /
# ``append`` / ``rewrite`` on one file remain the primitives and stay unit-testable.


def _month_of(at: datetime) -> str:
    """The shard a timestamp belongs to: ``YYYY-MM`` in UTC, so a shard never straddles a
    day boundary differently on two machines."""
    return at.astimezone(UTC).strftime("%Y-%m")


def _shard_path(directory: Path, month: str) -> Path:
    return directory / f"{month}.jsonl"


def load_history_dir(
    directory: Path = DEFAULT_HISTORY_DIR,
    legacy_path: Path | None = DEFAULT_HISTORY_PATH,
) -> dict[str, list[Observation]]:
    """Read the whole log from a directory of monthly shards, oldest first.

    Every ``*.jsonl`` shard in ``directory`` is read and merged. This is also where the
    one-time migration happens: if ``legacy_path`` (the old flat ``state/prices.jsonl`` that
    the two caches used to hold) still exists, its observations are folded in too, so the
    move to the durable store *merges* the history the caches hold rather than starting from
    empty. Once a run has read the legacy file and written the shards, the workflow removes
    the legacy file; until then, reading both is idempotent because ``rewrite_dir`` dedupes.
    """
    merged: dict[str, list[Observation]] = {}

    sources: list[Path] = sorted(directory.glob("*.jsonl")) if directory.exists() else []
    if legacy_path is not None and legacy_path.exists():
        # The old flat file is read *first* so that, on a tie, a shard's copy (already
        # migrated) is indistinguishable from it and dedupe collapses the pair.
        sources.insert(0, legacy_path)

    for source in sources:
        for key, points in load_history(source).items():
            merged.setdefault(key, []).extend(points)

    # A boot may appear in the legacy file and in a shard once migration has run once. Two
    # copies of one sighting (same listing, source, moment, price basis and size) are the
    # same sighting logged twice, never two prices — collapse them so the median is not
    # skewed by the migration. Two *listings* of one boot at one shop in one run are two
    # sightings: ``observe`` keeps a size's own price beside a sibling's listing price, and
    # the two often cost the same, so the listing is part of what makes a sighting.
    for key, points in merged.items():
        deduped = {
            (p.at, p.source, p.url, p.size_priced, p.size, round(p.price, 4)): p for p in points
        }
        merged[key] = sorted(deduped.values(), key=lambda o: o.at)
    return merged


def append_dir(
    observations: Sequence[Observation], directory: Path = DEFAULT_HISTORY_DIR
) -> Path:
    """Append this run's observations to their month's shard(s).

    A run happens in one instant, so in practice every fresh observation lands in the same
    monthly shard; the grouping is defensive, for a run that straddles midnight on the last
    day of a month. Returns the directory.
    """
    if not observations:
        return directory
    by_month: dict[str, list[Observation]] = {}
    for observation in observations:
        by_month.setdefault(_month_of(observation.at), []).append(observation)
    for month, group in by_month.items():
        append(group, _shard_path(directory, month))
    return directory


def rewrite_dir(
    history: dict[str, list[Observation]], directory: Path = DEFAULT_HISTORY_DIR
) -> Path:
    """Replace the shards with exactly this history, re-sharded by month.

    This is how the log is bounded on the durable store: ``prune`` drops aged-out
    observations, and rewriting re-shards what remains, so a month that has fallen entirely
    outside ``keep_days`` leaves no shard behind. Any existing shard not written this pass is
    removed, so the branch never keeps a stale month.
    """
    directory.mkdir(parents=True, exist_ok=True)
    by_month: dict[str, dict[str, list[Observation]]] = {}
    for key, points in history.items():
        for point in points:
            by_month.setdefault(_month_of(point.at), {}).setdefault(key, []).append(point)

    written: set[Path] = set()
    for month, shard_history in by_month.items():
        written.add(rewrite(shard_history, _shard_path(directory, month)))

    for stale in set(directory.glob("*.jsonl")) - written:
        stale.unlink()
        logger.info("price history: dropped aged-out shard %s", stale)
    return directory


def summarise(
    price: float,
    observations: Sequence[Observation],
    now: datetime | None = None,
    min_observations: int = DEFAULT_MIN_OBSERVATIONS,
    min_span_days: float = DEFAULT_MIN_SPAN_DAYS,
) -> PriceMemory:
    """Read a product's history as facts about ``price`` — or decline to.

    Pure. Below either floor the result carries ``enough_history=False`` and no claims,
    because "we have seen this twice, an hour apart" cannot distinguish a genuine low from
    the only two numbers we happen to have.
    """
    points = sorted(observations, key=lambda o: o.at)
    if not points:
        return PriceMemory(observations=0, span_days=0.0, enough_history=False)

    span_days = (points[-1].at - points[0].at).total_seconds() / 86400.0
    if len(points) < max(1, min_observations) or span_days < min_span_days:
        return PriceMemory(observations=len(points), span_days=span_days, enough_history=False)

    prices = [p.price for p in points]
    low, mid, high = min(prices), float(median(prices)), max(prices)
    return PriceMemory(
        observations=len(points),
        span_days=span_days,
        enough_history=True,
        low=low,
        median=mid,
        high=high,
        is_lowest=price <= low + _CENT,
        above_low=max(0.0, price - low),
        above_median=price - mid,
        days_at_price=_days_at_price(price, points, now),
    )


def _days_at_price(price: float, points: Sequence[Observation], now: datetime | None) -> float:
    """How long this price has held, walking back while the log agrees with it.

    Zero when the newest observation disagrees — the price has only just moved, which is
    news of a different kind and belongs to the monitor, not here.
    """
    moment = now or datetime.now(UTC)
    since: datetime | None = None
    for observation in reversed(points):
        if abs(observation.price - price) > _CENT:
            break
        since = observation.at
    if since is None:
        return 0.0
    return max(0.0, (moment - since).total_seconds() / 86400.0)


def summarise_all(
    products: Iterable[Product],
    history: dict[str, list[Observation]],
    now: datetime | None = None,
    limits: HistoryConfig | None = None,
    identify: Callable[[Product], tuple[str, str]] | None = None,
) -> dict[str, PriceMemory]:
    """Memory for each product, keyed on the tracking-stripped URL the renderer will use.

    The *lookup* into ``history`` is by boot identity when the caller supplies ``identify``,
    so a boot's memory draws on every retailer that has ever sold it — but the returned
    dict stays keyed on the URL, because that is what the renderer holds for each row. An
    unclassified boot (empty ``boot_key``) falls back to its own URL, exactly as before.

    Each memory also carries ``listing``: the same reading over this URL's sightings alone,
    including any logged before the boot had an identity (those are keyed on the URL).

    Prices are compared like with like. A wanted size's own price is read only against that
    size's own logged prices, and a listing price only against listing prices: a listing
    that prices sizes separately once logged its cheapest size, which may be a size nobody
    wants. Other listings of the boot still pool as they always have.
    """
    limits = limits or HistoryConfig()
    memories: dict[str, PriceMemory] = {}
    for product in products:
        url = canonical_url(product.url)
        boot = (identify(product)[0] if identify else "") or url
        basis = product.priced_size
        points = [p for p in history.get(boot, ()) if p.url != url or _same_basis(p, basis)]
        own = [p for p in points if p.url == url]
        if boot != url:
            own.extend(p for p in history.get(url, ()) if _same_basis(p, basis))
        memory = summarise(
            product.price, points, now, limits.min_observations, limits.min_span_days
        )
        listing = summarise(product.price, own, now, limits.min_observations, limits.min_span_days)
        memories[url] = replace(memory, listing=listing)
    return memories


def _same_basis(observation: Observation, priced_size: str) -> bool:
    """Whether a logged price was read the way a price for ``priced_size`` is read.

    ``priced_size`` empty means a listing price, comparable only with listing prices — which
    is what every line logged before prices had a basis was.
    """
    if priced_size:
        return observation.size_priced and observation.size == priced_size
    return not observation.size_priced
