"""Successor watch — notice the day a new boot generation reaches a tracked shop.

The biggest saving this project has measured is a generation change, not a sale. In our
own log (Aug–Nov 2026) a superseded flagship's median price sat 36–60% below the current
one's (docs/market/03-football-boots.md §1). That clearance starts when the next
generation reaches the shops, and the brands' next generations leak months ahead.

The catalogue already knows what is coming. A current generation can name its
``expected_successor``, entered as an ``upcoming`` generation so the classifier reads it
like any other boot. This module checks every product a hunt scouts. The first time any
tracked shop lists a successor, it raises one alert: the predecessor will now clear. From
then on the hunt report words the predecessor as superseded and says why. The data file
keeps its verified statuses until someone re-checks them.

**Memory.** The successors already reported live in ``successors.json`` on the durable
``price-history`` branch (``DEALSCOUT_SUCCESSORS_PATH``), beside the price log. The hunt
writes it; the shortlist, the coming buy/wait recommender and the household bot only read
it, so all of them word an older boot the same way. The branch is public, so it stores
market facts only: the boot, the shop, the price and the date. It never stores a size or a
person. Run locally, it defaults to ``state/successors.json``, which git ignores.

**Once means delivered.** A sighting is recorded only after the email that carries it has
been sent, or deliberately not sent. If the email fails, the next run raises the alert
again, because an alert nobody received has not been raised.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from . import catalogue
from .catalogue import UPCOMING, Successor
from .hunt import resolve_attrs
from .models import Change, Hunt, Product, Verdict
from .monitor import canonical_url

logger = logging.getLogger(__name__)

Result = tuple[Product, Verdict, Change | None]

DEFAULT_PATH = Path("state/successors.json")
MAX_LISTINGS = 3  # shops quoted in one alert; any more are counted, not listed

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_BRAND_NAME = {"adidas": "adidas"}  # brands that write their own name in lower case


def successors_path(config: dict) -> Path:
    """Where the ledger lives: the environment's durable checkout, then config, then local."""
    block = config.get("monitor") or {}
    return Path(
        os.getenv("DEALSCOUT_SUCCESSORS_PATH") or block.get("successors_path") or DEFAULT_PATH
    )


@dataclass(frozen=True)
class Sighting:
    """The first time any tracked shop was seen listing an expected successor."""

    successor: Successor
    seen: datetime
    listings: tuple[Product, ...]  # this run's listings of it, cheapest first


class SuccessorWatch:
    """Which expected successors have been reported, and which this run has just found."""

    def __init__(
        self, path: Path, ledger: dict[str, dict] | None = None, now: datetime | None = None
    ) -> None:
        self.path = path
        self._ledger = dict(ledger or {})
        self._now = now or datetime.now(UTC)
        self._found: dict[str, tuple[Successor, dict[str, Product]]] = {}
        self._categories: set[str] = set()

    @classmethod
    def load(cls, path: Path, now: datetime | None = None) -> SuccessorWatch:
        """The watch whose ledger is at ``path`` (see :func:`successors_path`)."""
        return cls(path, _read(path), now)

    def sight(self, products: Iterable[Product], category: str) -> None:
        """Look for expected successors among everything a hunt scouted.

        Every candidate counts, deal or not: a €280 Predator 27 that no hunt would buy is
        still the news that every Predator 26 will now get cheaper. Observe-only hunts
        count too, because the widest scan is where a new boot shows up first.
        """
        known = catalogue.load(category)
        if known is None or not known.successors:
            return
        self._categories.add(category)
        for product in products:
            reading = known.classify(product.title, product.brand, product.reference_price)
            # A tier the ladder can place is the evidence that a real boot is meant. The
            # old "adiPure 11Pro", or a shin guard named after a line, has none.
            if not reading.known:
                continue
            successor = known.successor_matching(reading)
            if successor is None or successor.key in self._ledger:
                continue
            if successor.key not in self._found:
                logger.info(
                    "successor watch: %s first sighted at %s", successor.name, product.source
                )
            _, listings = self._found.setdefault(successor.key, (successor, {}))
            listings.setdefault(canonical_url(product.url), product)

    @property
    def alerts(self) -> tuple[Sighting, ...]:
        """This run's first sightings, one per successor, however many shops listed it."""
        return tuple(
            Sighting(successor, self._now, tuple(sorted(listings.values(), key=_price)))
            for _, (successor, listings) in sorted(self._found.items())
        )

    def mark(self, results: list[Result], hunt: Hunt, vocab: dict | None = None) -> list[Result]:
        """The hunt's findings, worded as :meth:`overlay` words them."""
        products = self.overlay([product for product, _, _ in results], hunt, vocab)
        return [(p, verdict, change) for p, (_, verdict, change) in zip(products, results)]

    def sightings(self, category: str) -> dict[tuple[str, str, str], tuple[Successor, datetime | None]]:
        """Every successor seen at a shop, keyed by the generation it replaces.

        The key is ``(brand, line, generation)`` of the predecessor, as the catalogue reads
        a title; the value is the successor and when it was first seen (None if the ledger
        lost the date). This run's sightings count from now. Read-only, like the overlay.
        """
        known = catalogue.load(category)
        if known is None or not known.successors:
            return {}
        found: dict[tuple[str, str, str], tuple[Successor, datetime | None]] = {}
        for successor in known.successors:
            if successor.key in self._found:
                seen: datetime | None = self._now
            elif successor.key in self._ledger:
                seen = _parse(self._ledger[successor.key].get("first_seen"))
            else:
                continue
            identity = (successor.brand, successor.replaces_line, successor.replaces_generation)
            found[identity] = (successor, seen)
        return found

    def overlay(
        self, products: list[Product], hunt: Hunt, vocab: dict | None = None
    ) -> list[Product]:
        """These products worded as a report should word them once a successor is out.

        A row whose generation the data still calls current, but whose successor has been
        seen at a shop, reads "superseded generation — successor Predator 27 seen 3 Dec
        2026". It is an overlay for reports alone. It applies after judging, to copies,
        and the catalogue keeps its verified status. The shortlist uses it too, read-only.
        """
        known = catalogue.load(hunt.category)
        if known is None or not known.successors:
            return products
        flips = {
            identity: f"successor {successor.name} seen" + (f" {_day(seen)}" if seen else "")
            for identity, (successor, seen) in self.sightings(hunt.category).items()
        }

        worded: list[Product] = []
        for product in products:
            attrs = resolve_attrs(product, hunt, vocab)
            identity = (
                str(attrs.get("brand") or "").strip().lower(),
                attrs.get("silo", ""),
                attrs.get("generation", ""),
            )
            reason = flips.get(identity)
            extra: dict[str, str] = {}
            if reason and attrs.get("generation_status") == "current":
                extra = {"generation_status": "superseded", "superseded_by": reason}
            elif known.successor_matching(
                known.classify(product.title, product.brand, product.reference_price)
            ):
                # The judge never sees `upcoming`, but a reader should: this is the new boot.
                extra = {"generation_status": UPCOMING}
            if extra:
                product = replace(product, attrs={**product.attrs, **extra})
            worded.append(product)
        return worded

    def render(self) -> str:
        """The email section for this run's first sightings, or "" when there are none."""
        alerts = self.alerts
        if not alerts:
            return ""
        lines = ["# dealScout — new boot generation sighted\n"]
        for sighting in alerts:
            lines.extend(_alert_lines(sighting))
        lines.append("")
        lines.append(
            "_The boot catalogue is updated by hand once a launch is verified. Until then, "
            "reports say why they call the older generation superseded._"
        )
        return "\n".join(lines)

    def write_report(self, out_dir: Path) -> str:
        """Write ``successors.md`` for the run's artifact, and return the email section.

        The file is written every run, like the hunt reports, so an inspected run shows
        what is being watched even when the answer is "nothing new".
        """
        section = self.render()
        body = section or "# dealScout — successor watch\n\nNo new boot generation sighted this run.\n"
        watched = self._watch_lines()
        if watched:
            body = body.rstrip("\n") + "\n\n" + "\n".join(watched) + "\n"
        path = out_dir / "successors.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        logger.info("successor watch: %d new sighting(s) -> %s", len(self.alerts), path)
        return section

    def headline(self) -> str:
        """A phrase for the email subject, or "" when nothing new was sighted."""
        names = [sighting.successor.name for sighting in self.alerts]
        if not names:
            return ""
        return f"new generation{'s' if len(names) > 1 else ''} sighted: {', '.join(names)}"

    def save(self) -> Path:
        """Record this run's sightings so they are never raised again, and write the ledger."""
        for sighting in self.alerts:
            first = sighting.listings[0]
            self._ledger[sighting.successor.key] = {
                "name": sighting.successor.name,
                "first_seen": sighting.seen.isoformat(),
                "title": first.title,
                "source": first.source,
                "url": canonical_url(first.url),
                "price": first.price,
                "currency": first.currency,
            }
        self._found.clear()
        # Written whole and swapped in, because the file is committed: a run killed
        # mid-write must leave the previous ledger, never half of one. The temporary file is
        # never staged; the publisher adds this exact path only.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        partial = self.path.with_name(f"{self.path.name}.tmp")
        partial.write_text(json.dumps(self._ledger, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(partial, self.path)
        return self.path

    def _watch_lines(self) -> list[str]:
        """What the watch is waiting for, and what it saw before — for the run's artifact."""
        waiting: list[str] = []
        earlier: list[str] = []
        for category in sorted(self._categories):
            known = catalogue.load(category)
            for successor in known.successors if known else ():
                name = f"{_brand(successor.brand)} {successor.name}"
                entry = self._ledger.get(successor.key)
                if entry is not None:
                    seen = _parse(entry.get("first_seen"))
                    when = f" {_day(seen)}" if seen else ""
                    earlier.append(f"- {name}: first seen{when} at {entry.get('source') or 'a shop'}")
                elif successor.key not in self._found:
                    waiting.append(
                        f"- {name}, to replace {successor.replaces_name} · {successor.evidence} "
                        f"for {_window(successor.expected)} · [source]({successor.source})"
                    )
        lines: list[str] = []
        if waiting:
            lines += ["## Watching for", *waiting, ""]
        if earlier:
            lines += ["## Seen earlier", *earlier, ""]
        return lines[:-1] if lines else lines


def _alert_lines(sighting: Sighting) -> list[str]:
    successor = sighting.successor
    shown = sighting.listings[:MAX_LISTINGS]
    where = " · ".join(
        f"[{p.title} — €{p.price:.0f}]({p.url}) at {p.source or 'a tracked shop'}" for p in shown
    )
    more = len(sighting.listings) - len(shown)
    if more > 0:
        where += f" · and {more} more"
    return [
        f"- 🆕 **{_brand(successor.brand)} {successor.name}** first seen "
        f"{_day(sighting.seen)}: {where}",
        f"  - **{successor.replaces_name} will now clear.** It is the previous generation now, "
        "and reports call it superseded from here on.",
        f"  - The catalogue had {successor.name} as {successor.evidence} for "
        f"{_window(successor.expected)} ([source]({successor.source})).",
    ]


def _read(path: Path) -> dict[str, dict]:
    """The ledger, or empty on a first run. An unreadable file means a first run, not a crash."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("successor ledger unreadable (%s) — starting fresh", exc)
        return {}
    if not isinstance(data, dict):
        logger.warning("successor ledger %s is not a mapping — starting fresh", path)
        return {}
    return {str(key): entry for key, entry in data.items() if isinstance(entry, dict)}


def _price(product: Product) -> float:
    return product.price


def _parse(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _day(when: datetime) -> str:
    return f"{when.day} {_MONTHS[when.month - 1]} {when.year}"


def _window(expected: str) -> str:
    """'2026-12/2027-01' -> 'Dec 2026 – Jan 2027', '2027-05' -> 'May 2027', '2028' -> '2028'."""

    def one(part: str) -> str:
        year, _, month = part.partition("-")
        return f"{_MONTHS[int(month) - 1]} {year}" if month else year

    return " – ".join(one(part) for part in expected.split("/"))


def _brand(brand: str) -> str:
    return _BRAND_NAME.get(brand, brand.title())
