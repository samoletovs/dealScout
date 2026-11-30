"""``python -m dealscout.ask <url>``: one product page, an honest answer (roadmap 2.5).

Give it the link to one public product page and, optionally, the size you want. It reads
the page with the same parsers the hunts use, places the boot in the catalogue and on the
price ladder, reads the public market data, and answers BUY, WAIT or WATCH with every
reason and its evidence (:mod:`dealscout.recommend`).

    python -m dealscout.ask https://shop.example/boot --size 37.5
    python -m dealscout.ask https://shop.example/boot --data price-history --json

**The market data** is a local checkout of the public ``price-history`` branch
(``--data``, default ``price-history``): the price log (``prices/``), the journal's monthly
rollups (``journal/rollups/``) and the successor ledger (``successors.json``). The ladder is
built from the rollups when the journal has written them, and from the price log
otherwise. Without a checkout the answer still comes, with "not enough data" where the
market would have spoken.

**The API** for the household bot is :func:`ask` (or :func:`ask_async`), which returns an
:class:`AskResult`; ``AskResult.to_dict()`` is the stable JSON shape (``schema`` 1).

**Only public pages.** Unlike a hunt, which reads the watch list its owner wrote, ``ask``
reads whatever link it is given. So it accepts only http(s) URLs on a public host, follows
redirects by hand and checks every hop the same way, and makes its connections through a
resolver that refuses an address that is not public, which also defeats DNS rebinding.
The bot adds its own guard on top.

**Privacy.** The size a person asks for is theirs. It is never logged, never written
anywhere and never echoed in the result: the answer says whether "your size" is in stock
and how many sizes are left, not which. ``ask`` only reads: it never appends to the price
log and never records a successor sighting.

The same signal assembly gives the hunt and shortlist emails their verdict line
(:func:`advise`), so an email row and an ``ask`` of the same link give the same answer.
"""

from __future__ import annotations

import argparse
import asyncio
import codecs
import functools
import ipaddress
import json
import logging
import re
import socket
import sys
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import aiohttp
from aiohttp.abc import AbstractResolver
from aiohttp.resolver import DefaultResolver

if TYPE_CHECKING:  # aiohttp names the type only from 3.10; the declared floor is 3.9
    from aiohttp.abc import ResolveResult

from . import catalogue as catalogue_module
from . import channels
from .collector import enrich_from, headers_for, read_product
from .discount import read_discount
from .hunt import priced_for, product_identity, resolve_attrs
from .catalogue import Catalogue
from .ladder import Ladder, LadderClass, build, trailing_months
from .landedcost import ImportTerms, LandedCost, quote
from .marketlog import BASES, LISTING, SIZE, Rollup, daily_minima, label, load_rollups, rollups
from .models import Hunt, Product
from .monitor import canonical_url
from .pricehistory import HistoryConfig, Observation, PriceMemory, load_history_dir, summarise_all
from .recommend import (
    HORIZON_WEEKS,
    Budget,
    LadderReading,
    Recommendation,
    Signals,
    StockDepth,
    SuccessorNews,
    read_ladder,
    recommend,
    relevant_windows,
)
from .salecalendar import Entry, Window
from .salecalendar import load as load_calendar
from .shortlist import Delivery, delivery_for, delivery_table, import_quote, shipping_charge
from .spec import normalise_size
from .successors import SuccessorWatch

logger = logging.getLogger(__name__)

SCHEMA = 1
CATEGORY = "football_boots"
DEFAULT_DATA = Path("price-history")
# A per-size price this far from the page's own price is another unit (a theme's variant
# JSON in cents), not another size's price: the same plausibility band the 30-day-low
# reader uses.
_PLAUSIBLE = (0.1, 10.0)
_PRIVATE_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".intranet", ".home.arpa")
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?([A-Za-z0-9_.:-]+)""", re.IGNORECASE)
MAX_REDIRECTS = 5
FETCH_TIMEOUT = 20.0

# Error codes in an AskResult. Input errors exit 2 on the command line, the rest exit 1.
INVALID_URL, NOT_PUBLIC, BAD_SIZE = "invalid-url", "not-public", "bad-size"
ROBOTS, FETCH_FAILED, NO_PRODUCT = "robots", "fetch-failed", "no-product"
_INPUT_ERRORS = frozenset({INVALID_URL, NOT_PUBLIC, BAD_SIZE})


class AskError(ValueError):
    """An ``ask`` the engine cannot answer, with a stable code for the bot."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------------------ the market


@dataclass(frozen=True)
class Market:
    """The public market data an answer reads: price log, ladders, successors, calendar.

    Load it once (:meth:`load`) and pass it to every :func:`ask`; it is read-only.
    """

    history: Mapping[str, Sequence[Observation]] = field(default_factory=dict)
    books: Mapping[str, Mapping[LadderClass, Ladder]] = field(default_factory=dict)
    ladder_source: str = ""  # "journal rollups" | "price log" | "" (none)
    ladder_months: tuple[str, ...] = ()
    watch: SuccessorWatch | None = None  # read-only: an ask never records a sighting
    calendar: tuple[Entry, ...] = ()
    limits: HistoryConfig = field(default_factory=HistoryConfig)
    root: str = ""
    note: str = ""  # why some data is missing, when it is

    @classmethod
    def load(cls, root: Path | str | None, today: date | None = None, category: str = CATEGORY) -> Market:
        """The market data in a ``price-history`` checkout at ``root``."""
        today = today or date.today()
        calendar = load_calendar()
        if root is None or not Path(root).is_dir():
            where = f"no price-history checkout at {root}" if root is not None else "no market data given"
            return cls(calendar=calendar, root=str(root or ""), note=where)
        base = Path(root)
        history = load_history_dir(base / "prices", legacy_path=None)
        watch = SuccessorWatch.load(base / "successors.json")
        return cls.from_history(
            history,
            journal_dir=base / "journal",
            watch=watch,
            today=today,
            category=category,
            calendar=calendar,
            root=str(base),
        )

    @classmethod
    def from_history(
        cls,
        history: Mapping[str, Sequence[Observation]],
        *,
        journal_dir: Path | None,
        watch: SuccessorWatch | None,
        today: date,
        category: str = CATEGORY,
        calendar: tuple[Entry, ...] | None = None,
        limits: HistoryConfig | None = None,
        root: str = "",
    ) -> Market:
        """The market over a price log already in memory, as the hunt and shortlist hold it.

        The journal's rollups are preferred: they hold every observation the branch ever
        had, pruned or not. Without them the ladder is built from the log itself.
        """
        rows: list[Rollup] = load_rollups(journal_dir / "rollups") if journal_dir is not None else []
        source = "journal rollups" if rows else ""
        if not rows and history:
            rows = rollups(daily_minima(o for points in history.values() for o in points))
            source = "price log" if rows else ""
        known = catalogue_module.load(category)
        books, months = _books(rows, known, today)
        return cls(
            history=history,
            books=books,
            ladder_source=source,
            ladder_months=months,
            watch=watch,
            calendar=calendar if calendar is not None else load_calendar(),
            limits=limits or HistoryConfig(),
            root=root,
            note="" if history else "the price log is empty",
        )

    @property
    def observations(self) -> int:
        return sum(len(points) for points in self.history.values())

    def days(self) -> tuple[date | None, date | None]:
        stamps = [o.at for points in self.history.values() for o in points]
        if not stamps:
            return None, None
        return min(stamps).date(), max(stamps).date()

    def successor_for(self, attrs: Mapping[str, str], brand: str, category: str) -> SuccessorNews | None:
        """The seen successor of this boot's generation, when the catalogue calls it current."""
        if self.watch is None or attrs.get("generation_status") != "current":
            return None
        identity = (
            str(attrs.get("brand") or brand).strip().lower(),
            str(attrs.get("silo") or ""),
            str(attrs.get("generation") or ""),
        )
        sighting = self.watch.sightings(category).get(identity)
        if sighting is None:
            return None
        successor, seen = sighting
        return SuccessorNews(
            name=successor.name,
            replaces=successor.replaces_name,
            seen=seen.date() if seen else None,
            evidence=successor.evidence,
            source=successor.source,
        )


def _books(
    rows: Sequence[Rollup], known: Catalogue | None, today: date
) -> tuple[dict[str, dict[LadderClass, Ladder]], tuple[str, ...]]:
    """One ladder book per price basis over the trailing months that end by ``today``."""
    if not rows:
        return {}, ()
    as_of = min(max(row.month for row in rows), today.strftime("%Y-%m"))
    months = trailing_months(as_of)
    return {basis: build(rows, known, months=months, basis=basis) for basis in BASES}, months


# ------------------------------------------------------------------ the signals


def delivered_cost(
    product: Product, today: date, table: Mapping[str, Delivery] | None = None
) -> LandedCost | None:
    """What this find costs delivered to Latvia, as far as config and the channel map know.

    Outside the EU this is the shortlist's own customs quote. Inside it, delivery comes
    from config when config names the shop, otherwise from the channel map; a cost
    neither states stays unknown. None for a shop neither knows.
    """
    delivery = delivery_for(product.source, table or {})
    customs = import_quote(product, delivery, today)
    if customs is not None:
        return customs
    channel = channels.for_host(product.source)
    if delivery != Delivery():
        shipping = shipping_charge(product, delivery)
    elif channel is not None:
        shipping = channel.shipping_for(product.price)
    else:
        return None
    return quote(
        product.price,
        shipping=shipping,
        terms=ImportTerms(zone="EU"),
        on=today,
        currency=product.currency or "EUR",
    )


def signals_for(
    product: Product,
    *,
    hunt: Hunt,
    market: Market,
    memory: PriceMemory | None,
    today: date,
    vocab: dict | None = None,
    budget: Budget | None = None,
    deadline: date | None = None,
    delivered: LandedCost | None = None,
) -> tuple[Signals, dict[str, str], str]:
    """Everything the recommender reads about ``product``, with its attributes and boot key.

    ``product`` must already be priced for the wanted size (``hunt.priced_for``): its
    price is then that size's own where the shop prices sizes separately.
    """
    category = hunt.category or product.category
    attrs = resolve_attrs(product, hunt, vocab)
    key, _ = product_identity(product, hunt, vocab)
    known = catalogue_module.load(category)
    basis = SIZE if product.priced_size else LISTING
    successor = market.successor_for(attrs, product.brand, category)
    channel = channels.for_host(product.source)
    country = channel.ships_from if channel is not None else ""
    signals = Signals(
        price=product.price,
        today=today,
        category=category,
        price_basis=basis,
        budget=budget,
        ladder=read_ladder(product.price, basis, market.books, key, known),
        superseded=(
            read_ladder(product.price, basis, market.books, key, known, status="superseded")
            if successor is not None
            else None
        ),
        successor=successor,
        discount=read_discount(product, memory),
        memory=memory,
        windows=relevant_windows(market.calendar, today, category, country, HORIZON_WEEKS),
        delivered=delivered,
        stock=StockDepth.of(product, hunt.sizes_for(product.brand, product.title)),
        deadline=deadline,
        country=country,
    )
    return signals, attrs, key


def advise(
    products: Iterable[Product],
    *,
    hunt: Hunt,
    market: Market,
    memory: Mapping[str, PriceMemory],
    today: date,
    vocab: dict | None = None,
    table: Mapping[str, Delivery] | None = None,
) -> dict[str, Recommendation]:
    """A recommendation for each emailed row, keyed by canonical URL like price memory.

    The household's bands and deadline come from the hunt as configured; a shortlist's
    lifted ceiling is not a budget.
    """
    budget = Budget.from_hunt(hunt)
    advice: dict[str, Recommendation] = {}
    for product in products:
        url = canonical_url(product.url)
        signals, _, _ = signals_for(
            product,
            hunt=hunt,
            market=market,
            memory=memory.get(url),
            today=today,
            vocab=vocab,
            budget=budget,
            deadline=hunt.deadline,
            delivered=delivered_cost(product, today, table),
        )
        advice[url] = recommend(signals)
    return advice


class Advisor:
    """The emails' verdict per row: one market per category per run, built when first needed.

    A run's email is the product; its advice is an addition. If building the market or a
    recommendation fails, the run logs why and sends its email without the verdict lines.
    """

    def __init__(
        self,
        *,
        limits: HistoryConfig,
        watch: SuccessorWatch | None,
        today: date,
        table: Mapping[str, Delivery] | None = None,
        config: dict | None = None,
        vocab: dict | None = None,
        journal_dir: Path | None = None,
    ) -> None:
        self._limits = limits
        self._watch = watch
        self._today = today
        # A run that has not read config's delivery terms for itself passes the config, and
        # they are read on first use, inside the guard: a malformed entry costs the advice,
        # never the email.
        self._table = table
        self._config = config or {}
        self._vocab = vocab
        # The workflows check the price-history branch out with the log in `prices/` and
        # the journal beside it, so the journal is found next to the log.
        self._journal = journal_dir if journal_dir is not None else limits.dir.parent / "journal"
        self._markets: dict[str, Market] = {}

    def __call__(
        self,
        hunt: Hunt,
        products: Sequence[Product],
        memory: Mapping[str, PriceMemory],
        history: Mapping[str, Sequence[Observation]],
    ) -> dict[str, Recommendation]:
        if not products:
            return {}
        try:
            if self._table is None:
                self._table = delivery_table(self._config)
            market = self._markets.get(hunt.category)
            if market is None:
                market = self._markets[hunt.category] = Market.from_history(
                    history,
                    journal_dir=self._journal,
                    watch=self._watch,
                    today=self._today,
                    category=hunt.category,
                    limits=self._limits,
                )
            return advise(
                products,
                hunt=hunt,
                market=market,
                memory=memory,
                today=self._today,
                vocab=self._vocab,
                table=self._table,
            )
        except Exception:  # noqa: BLE001 - the email must still go out
            logger.exception("hunt %s: no buy/wait advice this run", hunt.id)
            return {}


# ------------------------------------------------------------------------- ask


@dataclass(frozen=True)
class Listing:
    """What the page offers, said without the size that was asked for."""

    title: str
    brand: str
    shop: str
    url: str
    price: float
    currency: str
    price_basis: str  # "size": the asked size's own price; "listing": the page's price
    claimed_was: float | None = None  # the shop's "was", a claim
    prior_low: float | None = None  # the shop's printed 30-day low (L)
    prior_label: str = ""
    delivered: str = ""  # the delivered price, as a reader should see it
    delivered_total: float | None = None


@dataclass(frozen=True)
class Identity:
    """What the boot is: the catalogue's reading and the price log's identity."""

    category: str
    boot_key: str  # "" when the boot could not be classified
    name: str
    tier: str = ""
    line: str = ""
    generation: str = ""
    generation_status: str = ""
    generation_year: str = ""


@dataclass(frozen=True)
class DataNote:
    """Which market data the answer rests on."""

    root: str
    observations: int
    first_day: date | None
    last_day: date | None
    ladder_source: str
    ladder_months: tuple[str, ...]
    successors_seen: int
    note: str = ""


@dataclass(frozen=True)
class AskResult:
    """The answer to one ``ask``. ``ok`` False carries an ``error`` code and a message."""

    url: str
    ok: bool
    error: str = ""
    message: str = ""
    asked_on: date | None = None
    listing: Listing | None = None
    identity: Identity | None = None
    stock: StockDepth | None = None
    memory: PriceMemory | None = None
    ladder: LadderReading | None = None
    successor: SuccessorNews | None = None
    windows: tuple[Window, ...] = ()
    recommendation: Recommendation | None = None
    data: DataNote | None = None

    def to_dict(self) -> dict:
        """The stable JSON shape (``schema`` 1). Never carries the asked size."""
        today = self.asked_on or date.today()
        return {
            "schema": SCHEMA,
            "url": self.url,
            "ok": self.ok,
            "error": self.error,
            "message": self.message,
            "asked_on": _iso(self.asked_on),
            "listing": _plain(self.listing),
            "identity": _plain(self.identity),
            "stock": _stock_dict(self.stock),
            "memory": _memory_dict(self.memory),
            "ladder": self.ladder.to_dict() if self.ladder else None,
            "successor": self.successor.to_dict() if self.successor else None,
            "calendar": [_window_dict(w, today) for w in self.windows],
            "recommendation": self.recommendation.to_dict() if self.recommendation else None,
            "data": _plain(self.data),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    def render(self) -> str:
        """The answer as text for a terminal or a chat message."""
        if not self.ok:
            return f"No answer for {self.url}: {self.message}"
        assert self.listing is not None and self.recommendation is not None
        listing, rec = self.listing, self.recommendation
        lines = [f"{listing.title} — {_money(listing.price)} at {listing.shop or 'this shop'}"]
        what = []
        if self.identity and self.identity.name:
            what.append(self.identity.name)
        if listing.price_basis == SIZE:
            what.append("price of your size")
        if listing.delivered:
            what.append(listing.delivered)
        if what:
            lines.append(" · ".join(what))
        lines += ["", f"{rec.headline}  (confidence: {_confidence_word(rec.confidence)})"]
        for number, reason in enumerate(rec.reasons, 1):
            lines.append(f"  {number}. {reason.says}  [{_confidence_word(reason.confidence)}]")
            if reason.evidence:
                lines.append(f"     {reason.evidence}")
            if reason.source:
                lines.append(f"     {reason.source}")
        if self.data is not None:
            lines += ["", _data_line(self.data)]
        lines.append("You check out: dealScout never buys.")
        return "\n".join(lines)


def check_url(url: str) -> str:
    """``url`` if it is an http(s) URL on a public host; raises :class:`AskError` if not.

    A host name must have a dot and no private suffix, and an IP address must be a
    global one. :func:`ask_async` also checks what the name resolves to before fetching.
    This is a guard against obvious misuse, not a complete SSRF defence: the bot adds its own.
    """
    text = str(url or "").strip()
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").rstrip(".").lower()
        parts.port  # noqa: B018 - raises on a malformed port
    except ValueError as exc:
        raise AskError(INVALID_URL, f"not a URL: {exc}") from exc
    if parts.scheme not in ("http", "https") or not host:
        raise AskError(INVALID_URL, "only http(s) links to a product page can be read")
    if parts.username or parts.password:
        raise AskError(INVALID_URL, "a link with a user name or password is not read")
    try:
        address = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        address = None
    if address is not None:
        if not address.is_global:
            raise AskError(NOT_PUBLIC, "that address is not a public shop")
        return text
    try:
        host.encode("idna")
    except UnicodeError as exc:
        raise AskError(INVALID_URL, "that host name is not one that can exist") from exc
    if "." not in host or host == "localhost" or host.endswith(_PRIVATE_SUFFIXES):
        raise AskError(NOT_PUBLIC, "that host is not a public shop")
    return text


async def _resolve(host: str) -> list[str]:
    """The addresses ``host`` resolves to (the network is reached here)."""
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


async def _check_resolves_public(host: str) -> None:
    try:
        addresses = await _resolve(host)
    except (UnicodeError, ValueError) as exc:
        raise AskError(INVALID_URL, "that host name is not one that can exist") from exc
    except OSError as exc:
        raise AskError(FETCH_FAILED, f"could not resolve {host}") from exc
    for raw in addresses:
        try:
            address = ipaddress.ip_address(raw.split("%", 1)[0])
        except ValueError:
            continue
        if not address.is_global:
            raise AskError(NOT_PUBLIC, "that host resolves to an address that is not public")


class _PublicResolver(AbstractResolver):
    """Resolves like aiohttp's default, but refuses a name that resolves to a non-public address.

    Checked when the connection is made, so a name that answers differently the second
    time it is asked (DNS rebinding) is still refused. Addresses written as IP literals
    never reach a resolver; :func:`check_url` refuses those on every hop.
    """

    def __init__(self) -> None:
        self._inner = DefaultResolver()

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[ResolveResult]:
        found = await self._inner.resolve(host, port, family)
        for item in found:
            if not ipaddress.ip_address(str(item["host"]).split("%", 1)[0]).is_global:
                raise OSError(f"{host} resolves to an address that is not public")
        return found

    async def close(self) -> None:
        await self._inner.close()


Hop = Callable[[str], Awaitable[tuple[int, str, str | None]]]


async def _follow(url: str, hop: Hop) -> str | None:
    """The body at ``url``, following redirects only to links that pass the same guard.

    ``hop`` makes one request without following redirects and returns ``(status,
    Location, body)``. Every link, the first and each redirect, is checked by
    :func:`check_url` and :func:`_check_resolves_public` before it is requested.
    """
    for _ in range(MAX_REDIRECTS + 1):
        url = check_url(url)
        await _check_resolves_public((urlsplit(url).hostname or "").strip("[]"))
        status, location, body = await hop(url)
        if status in _REDIRECTS:
            if not location:
                return None
            url = urljoin(url, location)
            continue
        return body if status == 200 else None
    raise AskError(FETCH_FAILED, "the page redirects too many times")


def _charset(_response: object, body: bytes) -> str:
    """The charset a page names in its ``<meta>``, for a server that names none; else UTF-8.

    A Baltic shop may serve windows-1257 and say so only in the page itself.
    """
    match = _META_CHARSET.search(body[:4096])
    if match:
        name = match.group(1).decode("ascii", "replace")
        try:
            codecs.lookup(name)
        except LookupError:
            return "utf-8"
        return name
    return "utf-8"


async def _get(url: str) -> str | None:
    """GET a page for ``ask``, or None when it does not answer 200. Raises :class:`AskError`.

    Unlike the hunts' ``collector.fetch``, which reads only the watch list the owner wrote,
    this reads whatever link it is given, so redirects are followed by hand and every hop
    is checked, and the connection itself refuses a non-public address. A page that does
    not decode cleanly is read with the odd character replaced, never refused.
    """
    connector = aiohttp.TCPConnector(resolver=_PublicResolver())
    timeout = aiohttp.ClientTimeout(total=FETCH_TIMEOUT)
    async with aiohttp.ClientSession(
        connector=connector, timeout=timeout, fallback_charset_resolver=_charset
    ) as session:

        async def hop(link: str) -> tuple[int, str, str | None]:
            async with session.get(link, headers=headers_for(link), allow_redirects=False) as resp:
                if resp.status in _REDIRECTS:
                    return resp.status, resp.headers.get("Location", ""), None
                if resp.status != 200:
                    return resp.status, "", None
                return resp.status, "", await resp.text(errors="replace")

        try:
            return await _follow(url, hop)
        except AskError:
            raise  # a refused hop says so; it is not a page that failed to load
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as exc:
            logger.warning("ask: fetch failed at %s (%s)", urlsplit(url).hostname, type(exc).__name__)
            return None


async def _robots_allows(url: str) -> bool:
    """The shop's robots.txt allows reading ``url``. Unreadable means no stated rule."""
    parts = urlsplit(url)
    try:
        text = await _get(f"{parts.scheme}://{parts.netloc}/robots.txt")
    except AskError:
        text = None
    if text is None:
        return True
    parser = RobotFileParser()
    parser.parse(text.splitlines())
    return parser.can_fetch("*", url)


def _plausible_sizes(product: Product) -> Product:
    """Drop per-size prices that are not prices in the page's unit, keeping the stock."""
    if not product.size_offers or product.price <= 0:
        return product
    low, high = _PLAUSIBLE
    if all(low <= o.price / product.price <= high for o in product.size_offers):
        return product
    logger.warning(
        "ask: per-size prices on %s are not in the page's price unit; using the page's price",
        product.source or "the page",
    )
    return replace(product, size_offers=())


async def ask_async(
    url: str,
    size: str | None = None,
    data: Market | Path | str | None = DEFAULT_DATA,
    today: date | None = None,
    *,
    deadline: date | None = None,
    budget: float | None = None,
    category: str = CATEGORY,
) -> AskResult:
    """Read one product page and answer BUY, WAIT or WATCH. See :func:`ask`."""
    today = today or date.today()
    try:
        url = check_url(url)
        wanted: tuple[str, ...] = ()
        if size is not None and str(size).strip():
            normal = normalise_size(size)
            if not normal:
                raise AskError(BAD_SIZE, "that is not a shoe size this engine can read")
            wanted = (normal,)
        host = (urlsplit(url).hostname or "").strip("[]")
        await _check_resolves_public(host)
        logger.info("ask: reading a product page at %s", host)
        if not await _robots_allows(url):
            raise AskError(ROBOTS, "the shop's robots.txt asks for this page not to be read")
        html = await _get(url)
        if html is None:
            raise AskError(FETCH_FAILED, "the page could not be fetched")
        product = read_product(html, url, category)
        if product is None:
            raise AskError(NO_PRODUCT, "no product price was found on the page")
    except AskError as exc:
        return AskResult(url=str(url), ok=False, error=exc.code, message=str(exc), asked_on=today)

    product = _plausible_sizes(enrich_from(product, html))
    market = data if isinstance(data, Market) else Market.load(data, today, category)
    hunt = Hunt(id="ask", category=category, sizes=wanted)
    product = priced_for(product, hunt)
    identify = functools.partial(product_identity, hunt=hunt)
    now = datetime.combine(today, time(12), tzinfo=UTC)
    memory = summarise_all([product], market.history, now=now, limits=market.limits, identify=identify)
    remembered = memory.get(canonical_url(product.url))
    delivered = delivered_cost(product, today)
    signals, attrs, key = signals_for(
        product,
        hunt=hunt,
        market=market,
        memory=remembered,
        today=today,
        budget=Budget(never_above=budget) if budget is not None else None,
        deadline=deadline,
        delivered=delivered,
    )
    reading = signals.discount
    first, last = market.days()
    seen = len(market.watch.sightings(category)) if market.watch is not None else 0
    return AskResult(
        url=url,
        ok=True,
        asked_on=today,
        listing=Listing(
            title=product.title,
            brand=product.brand,
            shop=product.source,
            url=product.url,
            price=product.price,
            currency=product.currency,
            price_basis=signals.price_basis,
            claimed_was=reading.claimed_was if reading else None,
            prior_low=reading.prior_low if reading else None,
            prior_label=reading.prior_label if reading else "",
            delivered=delivered.phrase() if delivered is not None else "",
            delivered_total=delivered.total if delivered is not None else None,
        ),
        identity=Identity(
            category=category,
            boot_key=key,
            name=label(key, catalogue_module.load(category)) if key else "",
            tier=attrs.get("tier", ""),
            line=attrs.get("silo", ""),
            generation=attrs.get("generation", ""),
            generation_status=attrs.get("generation_status", ""),
            generation_year=attrs.get("generation_year", ""),
        ),
        stock=signals.stock,
        memory=remembered,
        ladder=signals.ladder,
        successor=signals.successor,
        windows=signals.windows,
        recommendation=recommend(signals),
        data=DataNote(
            root=market.root,
            observations=market.observations,
            first_day=first,
            last_day=last,
            ladder_source=market.ladder_source,
            ladder_months=market.ladder_months,
            successors_seen=seen,
            note=market.note,
        ),
    )


def ask(
    url: str,
    size: str | None = None,
    data: Market | Path | str | None = DEFAULT_DATA,
    today: date | None = None,
    *,
    deadline: date | None = None,
    budget: float | None = None,
    category: str = CATEGORY,
) -> AskResult:
    """Read one public product page and answer BUY, WAIT or WATCH, with the evidence.

    ``size`` is the size wanted, in the shop's EU notation ("37.5", "37 1/3"); it decides
    which price and stock are read and is never echoed. ``data`` is a loaded
    :class:`Market` or the path of a ``price-history`` checkout. ``deadline`` is when the
    item is needed by, and ``budget`` the most the person will pay. Never raises for a
    page it cannot answer: the result's ``ok`` is False with an ``error`` code
    (``invalid-url``, ``not-public``, ``bad-size``, ``robots``, ``fetch-failed``,
    ``no-product``). From inside an event loop, await :func:`ask_async` instead.
    """
    return asyncio.run(
        ask_async(url, size, data, today, deadline=deadline, budget=budget, category=category)
    )


# ------------------------------------------------------------------ serialising


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def _plain(value: object) -> dict | None:
    if value is None:
        return None
    out = {}
    for spec in fields(value):  # type: ignore[arg-type]
        name, item = spec.name, getattr(value, spec.name)
        if isinstance(item, date):
            item = item.isoformat()
        elif isinstance(item, tuple):
            item = list(item)
        out[name] = item
    return out


def _stock_dict(stock: StockDepth | None) -> dict | None:
    if stock is None:
        return None
    return {
        "asked": stock.asked,
        "in_stock": stock.wanted,
        "sizes_in_stock": stock.in_stock,
        "sizes_listed": stock.listed,
        "scarce": stock.scarce,
    }


def _memory_dict(memory: PriceMemory | None) -> dict | None:
    if memory is None:
        return None

    def one(m: PriceMemory) -> dict:
        return {
            "observations": m.observations,
            "span_days": round(m.span_days, 1),
            "enough_history": m.enough_history,
            "low": m.low,
            "median": m.median,
            "high": m.high,
            "is_lowest": m.is_lowest,
        }

    out = one(memory)
    out["listing"] = one(memory.listing) if memory.listing is not None else None
    return out


def _window_dict(window: Window, today: date) -> dict:
    entry = window.entry
    return {
        "id": entry.id,
        "name": entry.name,
        "market": entry.market,
        "when": window.when(today),
        "start": window.start.isoformat(),
        "end": _iso(window.end),
        "depth": entry.depth.says,
        "depth_pct": [entry.depth.low, entry.depth.high] if entry.depth.high is not None else None,
        "evidence": entry.provenance.evidence,
        "source": entry.provenance.source,
    }


def _money(value: float) -> str:
    return f"€{value:,.0f}" if abs(value - round(value)) < 0.005 else f"€{value:,.2f}"


def _confidence_word(confidence: str) -> str:
    return "not enough data" if confidence == "none" else confidence


def _data_line(note: DataNote) -> str:
    if not note.observations:
        return f"Market data: {note.note or 'none'}."
    span = f" {note.first_day:%d %b %Y} – {note.last_day:%d %b %Y}" if note.first_day and note.last_day else ""
    ladder = (
        f"ladder from {note.ladder_source} ({note.ladder_months[0]} – {note.ladder_months[-1]})"
        if note.ladder_source and note.ladder_months
        else "no ladder yet"
    )
    return (
        f"Market data: {note.observations:,} price observations{span} · {ladder} · "
        f"{note.successors_seen} successor generation(s) seen."
    )


# ------------------------------------------------------------------ command line


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a date (YYYY-MM-DD): {text!r}") from exc


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m dealscout.ask",
        description="Read one product page and say whether to buy now, wait, or watch.",
    )
    parser.add_argument("url", help="the product page, http(s) on a public host")
    parser.add_argument("--size", default=None, help="the EU size wanted, e.g. 37.5 or '37 1/3'")
    parser.add_argument(
        "--data",
        type=Path,
        default=DEFAULT_DATA,
        help="a local checkout of the price-history branch (default: price-history)",
    )
    parser.add_argument("--deadline", type=_day, default=None, help="needed by, YYYY-MM-DD")
    parser.add_argument("--budget", type=float, default=None, help="the most you will pay, in euros")
    parser.add_argument("--category", default=CATEGORY, help="the product category (default: football_boots)")
    parser.add_argument("--today", type=_day, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--json", action="store_true", help="print the answer as JSON")
    parser.add_argument("-v", "--verbose", action="store_true", help="log what is read, to stderr")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    opts = parse_args(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(
        level=logging.INFO if opts.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    result = ask(
        opts.url,
        opts.size,
        opts.data,
        opts.today,
        deadline=opts.deadline,
        budget=opts.budget,
        category=opts.category,
    )
    sys.stdout.write((result.to_json() if opts.json else result.render()) + "\n")
    if result.ok:
        return 0
    return 2 if result.error in _INPUT_ERRORS else 1


if __name__ == "__main__":
    sys.exit(main())
