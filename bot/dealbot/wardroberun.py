"""The private wardrobe run: each member's watched pages, judged for that member, as cards.

Once a day a timer runs it (``function_app.py``); ``manage.py wardrobe`` runs it locally.

1. **Who.** Every member's profile (``Store.profiles()``). A paused member, or one who muted
   the ``wardrobe`` feed, is skipped, and so are their pages.
2. **Pages.** Each distinct watched page is read once per run, however many members watch
   it, through :class:`~dealbot.pagefetch.GuardedFetcher` (DNS re-checked and pinned on
   every hop, robots.txt, pacing). A Shopify collection is read through its
   ``products.json``, in the currency its own page states; anything else through the
   engine's readers (``dealscout.apparel.read_page``). Pages waiting longest go first, so
   a run that hits its request or time budget leaves the rest for the next day.
3. **Judging.** For each member and garment, ``dealscout.wardrobe.judge`` with that
   member's brands, avoid list, sizes and needs, and the household's shared quality bar
   and bands from config. A need is placed in the category the engine would give a garment
   of that name (``apparel.classify``), and its limit is met by the delivered price of the
   size the member would buy. A few garments whose fabric or size the listing left unknown are
   read from their own page (:data:`ENRICH_PER_PAGE`).
4. **Private price memory.** One price a day per garment in the member's size, in the
   member's own partition (table ``dealbotprices``). It answers "cheapest seen in 45 days"
   or "not enough history yet" (``dealscout.pricehistory.summarise``) and gives the honest
   markdown (``dealscout.discount``). It never goes to the public ``price-history`` branch.
5. **Delivered cost** from the channel map (``channels.for_host`` and ``landedcost.quote``).
   Cards are ordered by ``LandedCost.rank_key`` first: a card whose delivered price is
   unknown never ranks above one whose price is known. Within each group the judge's
   score orders them.
6. **Cards** go out through ``CardSender`` (feed ``wardrobe``, kind ``private``, one
   recipient): the same buttons, dedupe and ledger as engine cards, and never returned by
   the engine's feedback API.
7. **A page that cannot be read is reported to its owner once, with the reason.** A reason
   that may pass by itself (the site did not answer) is reported when the page fails on two
   runs in a row, whatever the reasons were; a lasting reason at once. One message per run
   of failures, unless a different lasting reason appears. When a reported page reads again,
   its owner is told that too.

Logs carry counts only: no member, URL, brand, size or price.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from dealscout import channels
from dealscout.apparel import (
    PageReading,
    classify,
    enrich,
    is_shopify,
    page_currency,
    price_for_size,
    read_page,
    shopify_json_url,
)
from dealscout.composition import from_materials
from dealscout.config import validate_config
from dealscout.discount import MATERIAL_PCT
from dealscout.landedcost import ImportTerms, LandedCost, quote
from dealscout.models import Product
from dealscout.pricehistory import Observation, PriceMemory, summarise
from dealscout.wardrobe import BANDLESS, CURRENCY, NO_BAND, OVER_NEED, PRICE, SIZE, Finding, Need, Person, Rules, judge

from . import categories, logs
from .cards import BANDS, Batch, Card, CardSender, canonical_url, card_key
from .i18n import t
from .pagefetch import BUDGET, TRANSIENT, FetchError, GuardedFetcher
from .profile import Profile
from .repos import Store
from .settings import Settings
from .storage import iso, parse_iso, utc_now
from .telegram import Telegram, TelegramError
from .text import fold
from .wording import format_need

FEED = "wardrobe"
MAX_CARDS = 10  # per member per run; the rest wait for a later run
ENRICH_PER_PAGE = 4
ENRICH_PER_RUN = 24
MAX_SECONDS = 12 * 60  # stop starting new pages after this; the Function allows more
KEEP_DAYS = 180
MAX_POINTS = 120
MAX_PRICE_ROWS = 800  # per member; the least recently seen go first

# Page failures the chat words, beyond the fetcher's own codes.
NOT_RECOGNISED, NO_PRICES, UNREADABLE = "not_recognised", "no_prices", "unreadable"
# A garment worth remembering a price for: shown, or relevant and maybe cheaper later.
_REMEMBER = {"", PRICE, NO_BAND, OVER_NEED, SIZE}


def page_key(url: str) -> str:
    return card_key(url)


LISTING = "*listing*"  # the price basis of a listing price, as opposed to one size's own


def price_key(url: str, basis: str) -> str:
    """One remembered garment: its URL and the basis of its price (a size, or the listing).

    A listing price is the shop's cheapest size, which may be anyone's. It is never compared
    with one size's own price (as on the public log, ``Observation.size_priced``).
    """
    text = f"{canonical_url(url)}|{fold(basis)}"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:20]


def need_category(item: str) -> str:
    """The wardrobe category a need names, read the way the engine reads a garment's title.

    The bot's own size words ("apkakle", a collar) are the fallback. "" means the need names
    no garment the wardrobe knows, so it can match nothing; the chat says so when it is added.
    """
    found = classify(item)
    if found:
        return found
    named = categories.find(fold(item))
    return named[0] if named else ""


def person_of(profile: Profile) -> Person:
    """A member's profile as the engine's user-agnostic ``Person``."""
    needs = []
    for need in profile.needs:
        try:
            deadline = date.fromisoformat(need.deadline) if need.deadline else None
        except ValueError:
            deadline = None
        needs.append(Need(
            item=need.item, category=need_category(need.item), size=need.size,
            max_price=need.max_price, deadline=deadline,
        ))
    return Person(
        favourites=tuple(profile.brands), avoid=tuple(profile.avoid), sizes=dict(profile.sizes),
        needs=tuple(needs),
    )


def config_path(settings: Settings) -> Path:
    """The engine config whose ``filters`` and ``deal`` bands the wardrobe uses."""
    if settings.engine_config:
        return Path(settings.engine_config)
    import dealscout

    return Path(dealscout.__file__).resolve().parent.parent / "config.example.yaml"


def load_rules(settings: Settings) -> Rules:
    with config_path(settings).open(encoding="utf-8") as fh:
        config = yaml.safe_load(fh) or {}
    validate_config(config)
    return Rules.from_config(config)


# ── reading one page ────────────────────────────────────────────────
@dataclass
class PageResult:
    url: str
    reading: PageReading | None = None
    reason: str = ""  # why the page could not be read; "" when it was

    @property
    def ok(self) -> bool:
        return self.reading is not None and not self.reason


def _judgeable(reading: PageReading) -> str:
    """"" when a reading has products in euros; otherwise the reason it cannot be used."""
    if not reading.products:
        return NO_PRICES if reading.links else NOT_RECOGNISED
    if not any((p.currency or "").upper() == "EUR" for p in reading.products):
        return CURRENCY
    return ""


async def read_watched_page(fetcher: GuardedFetcher, url: str, state: dict[str, Any] | None = None) -> PageResult:
    """Read one watched page: Shopify's JSON when the page is a Shopify collection, else the page.

    Raises ``FetchError(BUDGET)`` when the run's budget is spent; every other failure is a
    reason on the result.
    """
    state = state or {}
    json_url = shopify_json_url(url)
    known_currency = str(state.get("currency") or "")
    try:
        if json_url and state.get("platform") == "shopify" and known_currency:
            reading = await _read_json(fetcher, json_url, known_currency)
            if reading is not None:
                return PageResult(url, reading)
        page = await fetcher.get(url)
        if json_url and is_shopify(page.text):
            currency, rate = page_currency(page.text)
            if currency and rate == 1.0:
                reading = await _read_json(fetcher, json_url, currency)
                if reading is not None:
                    return PageResult(url, reading)
        reading = read_page(page.text, page.url)
    except FetchError as exc:
        if exc.reason == BUDGET:
            raise
        return PageResult(url, reason=exc.reason)
    reason = _judgeable(reading)
    return PageResult(url, reading, reason)


async def _read_json(fetcher: GuardedFetcher, json_url: str, currency: str) -> PageReading | None:
    try:
        page = await fetcher.get(json_url)
    except FetchError as exc:
        if exc.reason == BUDGET:
            raise
        return None
    reading = read_page(page.text, json_url, currency)
    return reading if reading.products else None


# ── delivered cost ──────────────────────────────────────────────────
def delivered(product: Product, today: date) -> LandedCost:
    """What the garment costs delivered to Latvia, as the channel map knows the shop.

    A shop the map does not know is "not known whether it ships from inside the EU", which
    ranks below every card with a known delivered price.
    """
    channel = channels.for_host(product.source or urlsplit(product.url).netloc)
    if channel is None:
        return quote(product.price, shipping=None, terms=ImportTerms(), on=today)
    return quote(
        product.price, shipping=channel.shipping_for(product.price), terms=channel.import_terms(),
        on=today,
    )


def _quote(today: date) -> Callable[[Product], LandedCost]:
    """``delivered`` for the judge, which asks it about the garment priced for the member's size."""
    return lambda product: delivered(product, today)


def shop_label(product: Product) -> str:
    channel = channels.for_host(product.source or urlsplit(product.url).netloc)
    return channel.name if channel else (product.source or urlsplit(product.url).netloc)


# ── private price memory ────────────────────────────────────────────
def _day(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).date().isoformat()


def remember(
    row: dict[str, Any] | None, product: Product, size: str, in_size: bool | None, now: datetime,
) -> dict[str, Any]:
    """The memory row after today's sighting: one price a day, at most 180 days and 120 points.

    ``in_size`` is True or False only when the page said whether the size is in stock; None
    (not stated today) keeps what was known before.
    """
    data = dict(row or {})
    points = [p for p in data.get("points") or [] if isinstance(p, list) and len(p) == 2]
    today = _day(now)
    floor = _day(now - timedelta(days=KEEP_DAYS))
    points = [p for p in points if str(p[0]) >= floor and str(p[0]) != today]
    points.append([today, round(product.price, 2)])
    data.update(
        url=product.url, size=size, points=points[-MAX_POINTS:], last_price=round(product.price, 2),
        in_size=in_size if in_size is not None else data.get("in_size"), last_seen=iso(now),
        first_seen=data.get("first_seen") or iso(now),
    )
    return data


def memory_of(row: dict[str, Any] | None, price: float, now: datetime) -> PriceMemory:
    """What the member's own sightings support saying about ``price`` (this listing only)."""
    observations = []
    for day, value in (row or {}).get("points") or []:
        try:
            at = datetime.fromisoformat(f"{day}T12:00:00+00:00")
            observations.append(Observation(url=str((row or {}).get("url") or ""), price=float(value), at=at))
        except (TypeError, ValueError):
            continue
    memory = summarise(price, observations, now)
    return replace(memory, listing=memory)


def _change(
    previous: dict[str, Any] | None, price: float, in_size: bool | None, seen_before: bool,
) -> tuple[str, float | None]:
    """What is news about a shown garment: new to this member, cheaper, or back in their size.

    Cheaper is measured on the same price basis only; back in stock needs the size to have
    been seen out of stock, not merely unstated.
    """
    if not previous:
        return ("" if seen_before else "new"), None
    last = previous.get("last_price")
    if isinstance(last, (int, float)) and price < float(last) - 0.005:
        return "price-drop", float(last)
    if in_size is True and previous.get("in_size") is False:
        return "back-in-stock", None
    return "", None


# ── one card ────────────────────────────────────────────────────────
@dataclass
class Candidate:
    finding: Finding
    landed: LandedCost
    memory: PriceMemory
    change: str = ""
    previous: float | None = None

    @property
    def order(self) -> tuple[bool, float, float]:
        unknown, floor = self.landed.rank_key
        return unknown, -self.finding.score, floor


def _memory_note(memory: PriceMemory, language: str) -> str:
    if not memory.enough_history or int(memory.span_days) < 1:
        return t(language, "note_memory_thin")
    days = int(memory.span_days)
    if memory.is_lowest:
        return t(language, "note_memory_low", days=days)
    gap = round(memory.above_low or 0.0)
    return t(language, "note_memory_above", gap=gap, days=days) if gap >= 1 else ""


def _delivered_note(landed: LandedCost, product: Product, language: str) -> str:
    if landed.total is not None:
        return ""
    if landed.undetermined:
        channel = channels.for_host(product.source or urlsplit(product.url).netloc)
        if channel is None:
            return t(language, "note_shop_unmapped")
        if landed.at_least is not None:
            return t(language, "note_landed_at_least", amount=f"{landed.at_least:.0f}")
        return t(language, "note_landed_unknown")
    return t(language, "note_plus_unknown", amount=f"{landed.floor:.0f}")


def card_for(candidate: Candidate, profile: Profile) -> Card | None:
    found = candidate.finding
    product = found.product
    if product is None or not product.url.startswith(("https://", "http://")) or len(product.url) > 1000:
        return None
    language = profile.language
    notes: list[str] = []
    if found.need is not None:
        own = next((n for n in profile.needs if n.item == found.need.item), None)
        notes.append(t(language, "note_need", need=format_need(own, language) if own else found.need.item))
        if product.category in BANDLESS:
            notes.append(t(language, "note_no_band", category=categories.label(product.category, language)))
    composition = from_materials(product.materials)
    if found.fabric == "pass" and composition is not None:
        notes.append(f"🧶 {composition.describe()}")
    elif found.fabric == "unknown":
        notes.append(t(language, "note_fabric_unknown"))
    note = _delivered_note(candidate.landed, product, language)
    if note:
        notes.append(note)
    reading = found.reading
    if reading is not None and reading.usual is not None and (reading.observed_pct or 0.0) >= MATERIAL_PCT:
        notes.append(t(language, "note_markdown", pct=f"{reading.observed_pct:.0f}",
                       usual=f"{reading.usual:.0f}", days=int(reading.usual_days or 0)))
    memory_note = _memory_note(candidate.memory, language)
    if memory_note:
        notes.append(memory_note)
    if found.favourite:
        notes.append(t(language, "note_favourite"))
    landed = candidate.landed.total
    claimed = reading.claimed_was if reading is not None else None
    return Card(
        url=product.url,
        title=" ".join(product.title.split())[:200] or product.url[:200],
        price=round(product.price, 2),
        currency="EUR",
        was=round(claimed, 2) if claimed else None,
        band=found.band if found.band in BANDS else "",
        change=candidate.change,
        previous_price=candidate.previous,
        shop=shop_label(product)[:120],
        landed=round(landed, 2) if landed is not None and landed > product.price + 0.005 else None,
        sizes=tuple(s[:12] for s in found.sizes[:20]),
        size_confirmed=found.size_state == "in-stock",
        notes=tuple(n[:200] for n in notes[:6]),
        sizes_eu=False,
    )


# ── the run ─────────────────────────────────────────────────────────
@dataclass
class RunReport:
    members: int = 0
    pages: int = 0
    read: int = 0
    failed: int = 0
    reported: int = 0
    deferred: int = 0  # pages left for a later run (budget or time)
    enriched: int = 0
    cards: int = 0
    sent: int = 0
    requests: int = 0


@dataclass
class _Member:
    chat_id: str
    profile: Profile
    person: Person
    states: dict[str, dict[str, Any]] = field(default_factory=dict)


def _active(store: Store, now: datetime) -> list[_Member]:
    """Members whose pages the run reads. A page someone stopped watching loses its state."""
    members = {m.chat_id for m in store.members()}
    found = []
    for chat_id, profile in store.profiles():
        if chat_id not in members:
            continue
        states = store.page_states(chat_id)
        watched = {page_key(page.url) for page in profile.pages} | {_HINT_KEY}
        for key in [k for k in states if k not in watched]:
            store.drop_page_state(chat_id, key)
            del states[key]
        if profile.paused or FEED in profile.muted or not profile.pages:
            _prune_prices(store, chat_id, store.prices(chat_id), now)
            continue
        found.append(_Member(chat_id, profile, person_of(profile), states))
    return found


async def _tell(telegram: Telegram, chat_id: str, text: str) -> bool:
    try:
        await telegram.send_message(chat_id, text)
    except TelegramError as exc:
        logs.event("wardrobe_notice_failed", logging.WARNING, status=str(exc.status))
        return False
    return True


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


async def _record(
    store: Store, telegram: Telegram, member: _Member, number: int, result: PageResult, now: datetime,
    report: RunReport,
) -> None:
    """Save a page's outcome for its owner, and tell them once when it cannot be read."""
    key = page_key(result.url)
    state = dict(member.states.get(key) or {})
    language = member.profile.language
    host = _host(result.url)
    if result.ok:
        if state.get("reported"):
            await _tell(telegram, member.chat_id, t(language, "page_recovered", n=number, host=host))
        products = result.reading.products if result.reading else ()
        state = {
            "url": result.url, "status": "ok", "reason": "", "failures": 0, "reported": "",
            "last_ok": iso(now), "last_checked": iso(now), "products": len(products),
            "platform": result.reading.platform if result.reading else "",
            "currency": result.reading.currency if result.reading else "",
        }
    else:
        # Failed runs in a row, whatever the reason: a site that answers 503 one day and
        # times out the next is failing every day, and its owner hears about it.
        failing = state.get("status") == "failed"
        failures = int(state.get("failures") or 0) + 1 if failing else 1
        reported = str(state.get("reported") or "") if failing else ""
        state.update(url=result.url, status="failed", reason=result.reason, failures=failures,
                     reported=reported, last_checked=iso(now))
        due = result.reason not in TRANSIENT or failures >= 2
        # Once per streak. Only a lasting reason that differs from the one already given
        # (the site now disallows us, the page is gone) is worth a second message.
        told = bool(reported) and (result.reason in TRANSIENT or reported == result.reason)
        if due and not told:
            reason = t(language, f"fail_{result.reason}")
            if await _tell(telegram, member.chat_id,
                           t(language, "page_failed", n=number, host=host, reason=reason)):
                state["reported"] = result.reason
                report.reported += 1
    member.states[key] = state
    store.save_page_state(member.chat_id, key, state, now)


def _still_watching(store: Store, chat_id: str, url: str) -> bool:
    """Re-read before writing: a member may have forgotten themselves or the page mid-run."""
    profile = store.profile(chat_id)
    return profile is not None and store.member(chat_id) is not None and profile.page_index(url) >= 0


def _judge_all(member: _Member, readings: dict[str, PageResult], rules: Rules, today: date) -> list[tuple[Product, Finding]]:
    judged = []
    for page in member.profile.pages:
        result = readings.get(page.url)
        if result is None or not result.ok or result.reading is None:
            continue
        for product in result.reading.products:
            judged.append((product, judge(product, member.person, rules, today=today, delivered=_quote(today))))
    return judged


async def _enrich(
    fetcher: GuardedFetcher, members: list[_Member], readings: dict[str, PageResult], rules: Rules,
    today: date, report: RunReport,
) -> None:
    """Read a few kept garments' own pages for the fabric or size their listing left unknown."""
    wanted: dict[str, tuple[float, str]] = {}  # product URL → (best score, page URL)
    for member in members:
        for page in member.profile.pages:
            result = readings.get(page.url)
            if result is None or not result.ok or result.reading is None:
                continue
            for product in result.reading.products:
                found = judge(product, member.person, rules, today=today, delivered=_quote(today))
                if found.keep and found.unknowns:
                    best = wanted.get(product.url, (float("-inf"), page.url))
                    if found.score > best[0]:
                        wanted[product.url] = (found.score, page.url)
    per_page: dict[str, int] = {}
    for url, (_, page_url) in sorted(wanted.items(), key=lambda item: -item[1][0]):
        if report.enriched >= ENRICH_PER_RUN or per_page.get(page_url, 0) >= ENRICH_PER_PAGE:
            continue
        per_page[page_url] = per_page.get(page_url, 0) + 1
        try:
            page = await fetcher.get(url)
        except FetchError as exc:
            if exc.reason == BUDGET:
                return
            continue
        result = readings[page_url]
        products = tuple(enrich(p, page.text) if p.url == url else p for p in result.reading.products)
        result.reading = replace(result.reading, products=products)
        report.enriched += 1


def _memories(
    store: Store, member: _Member, judged: list[tuple[Product, Finding]], rules: Rules, now: datetime,
) -> dict[str, Candidate]:
    """Update the member's private price memory; return their shown garments as candidates."""
    rows = store.prices(member.chat_id)
    today = now.date()
    seen = {canonical_url(str(row.get("url") or "")) for row in rows.values()}
    candidates: dict[str, Candidate] = {}
    touched: dict[str, dict[str, Any]] = {}
    for product, found in judged:
        if found.reason not in _REMEMBER:
            continue
        size = member.person.sizes.get(product.category, "")
        if found.need is not None:
            size = found.need.size or size
        priced = found.product or (price_for_size(product, size) if size else product)
        key = price_key(product.url, priced.priced_size or LISTING)
        if key in touched:
            continue
        previous = rows.get(key)
        in_size = True if found.size_state == "in-stock" else False if found.reason == SIZE else None
        touched[key] = remember(previous, priced, priced.priced_size, in_size, now)
        if not found.keep:
            continue
        memory = memory_of(previous, priced.price, now)
        refound = judge(product, member.person, rules, today=today, memory=memory,
                        delivered=_quote(today))
        if not refound.keep:
            continue
        change, before = _change(previous, priced.price, in_size, canonical_url(product.url) in seen)
        candidates[key] = Candidate(refound, delivered(refound.product or priced, today), memory, change, before)
    for key, data in touched.items():
        store.save_price(member.chat_id, key, data, now)
    _prune_prices(store, member.chat_id, {**rows, **touched}, now)
    return candidates


def _prune_prices(store: Store, chat_id: str, rows: dict[str, dict[str, Any]], now: datetime) -> None:
    """Forget garments not seen for 180 days, then the least recently seen beyond the cap."""
    cutoff = iso(now - timedelta(days=KEEP_DAYS))
    stale = {k for k, row in rows.items() if str(row.get("last_seen") or "") < cutoff}
    fresh = sorted((k for k in rows if k not in stale), key=lambda k: str(rows[k].get("last_seen") or ""))
    for key in [*stale, *fresh[: max(0, len(fresh) - MAX_PRICE_ROWS)]]:
        store.drop_price(chat_id, key)


async def run_wardrobe(
    store: Store,
    telegram: Telegram,
    *,
    rules: Rules,
    fetcher: GuardedFetcher | None = None,
    now: Callable[[], datetime] = utc_now,
    default_language: str = "en",
    monotonic: Callable[[], float] = time.monotonic,
    max_seconds: float = MAX_SECONDS,
) -> RunReport:
    """One wardrobe run for the whole household. Returns counts; logs counts only."""
    fetcher = fetcher or GuardedFetcher()
    moment = now()
    today = moment.date()
    report = RunReport()
    members = _active(store, moment)
    report.members = len(members)

    # Each distinct page once, longest-waiting first.
    waiting: dict[str, str] = {}
    for member in members:
        for page in member.profile.pages:
            checked = str((member.states.get(page_key(page.url)) or {}).get("last_checked") or "")
            waiting[page.url] = min(waiting.get(page.url, checked), checked)
    order = sorted(waiting, key=lambda url: (waiting[url], url))
    report.pages = len(order)
    readings: dict[str, PageResult] = {}
    started = monotonic()
    for url in order:
        if fetcher.spent or monotonic() - started > max_seconds:
            break
        state = next((m.states.get(page_key(url)) for m in members if page_key(url) in m.states), None)
        try:
            readings[url] = await read_watched_page(fetcher, url, state)
        except FetchError:
            break
        except Exception as exc:  # noqa: BLE001 — one odd page must not cost everyone their run
            logs.event("wardrobe_page_error", logging.ERROR, error=type(exc).__name__)
            readings[url] = PageResult(url, reason=UNREADABLE)
    report.deferred = len(order) - len(readings)
    report.read = sum(r.ok for r in readings.values())
    report.failed = sum(not r.ok for r in readings.values())

    for member in members:
        for number, page in enumerate(member.profile.pages, 1):
            result = readings.get(page.url)
            if result is not None and _still_watching(store, member.chat_id, page.url):
                await _record(store, telegram, member, number, result, moment, report)

    try:
        await _enrich(fetcher, members, readings, rules, today, report)
    except Exception as exc:  # noqa: BLE001 — cards from the listings still go out
        logs.event("wardrobe_enrich_error", logging.ERROR, error=type(exc).__name__)

    sender = CardSender(store, telegram, now=lambda: moment, default_language=default_language)
    for member in members:
        if store.member(member.chat_id) is None or store.profile(member.chat_id) is None:
            continue  # removed or forgotten while the run was reading
        try:
            await _deliver(store, telegram, sender, member, readings, rules, moment, report)
        except Exception as exc:  # noqa: BLE001 — one member's failure must not cost the other theirs
            logs.event("wardrobe_member_error", logging.ERROR, error=type(exc).__name__)
    report.requests = fetcher.requests
    logs.event(
        "wardrobe_run", members=report.members, pages=report.pages, read=report.read,
        failed=report.failed, reported=report.reported, deferred=report.deferred,
        enriched=report.enriched, cards=report.cards, sent=report.sent, requests=report.requests,
    )
    return report


async def _deliver(
    store: Store, telegram: Telegram, sender: CardSender, member: _Member,
    readings: dict[str, PageResult], rules: Rules, moment: datetime, report: RunReport,
) -> None:
    """Judge one member's pages, update their price memory and send their cards."""
    today = moment.date()
    judged = _judge_all(member, readings, rules, today)
    if judged and not member.person.sizes and not member.person.needs:
        await _hint_once(store, telegram, member, moment)
        return
    candidates = sorted(_memories(store, member, judged, rules, moment).values(), key=lambda c: c.order)
    cards = [c for c in (card_for(candidate, member.profile) for candidate in candidates) if c]
    report.cards += len(cards)
    if not cards:
        return
    language = member.profile.language
    pages_read = sum(1 for p in member.profile.pages if (readings.get(p.url) or PageResult(p.url)).ok)
    batch = Batch(
        feed=FEED,
        feed_label=t(language, "wardrobe_label"),
        kind="private",
        summary=t(language, "wardrobe_summary", shown=min(len(cards), MAX_CARDS), found=len(cards),
                  pages=pages_read),
        cards=tuple(cards[:MAX_CARDS]),
    )
    delivery = await sender.deliver(batch, recipients=[member.chat_id], origin="private")
    report.sent += delivery.sent


_HINT_KEY = "member-hint"


async def _hint_once(store: Store, telegram: Telegram, member: _Member, now: datetime) -> None:
    """Pages read, but no sizes or needs to match them: say so once, not every day."""
    if (member.states.get(_HINT_KEY) or {}).get("sent"):
        return
    if await _tell(telegram, member.chat_id, t(member.profile.language, "wardrobe_no_sizes")):
        store.save_page_state(member.chat_id, _HINT_KEY, {"sent": iso(now)}, now)


def page_status(state: dict[str, Any] | None, language: str) -> str:
    """One watched page's last read, for /pages."""
    from .wording import format_date

    if not state:
        return t(language, "page_state_new")
    if state.get("status") == "ok":
        when = parse_iso(str(state.get("last_ok") or ""))
        return t(language, "page_state_ok", date=format_date(when.date().isoformat(), language) if when else "—",
                 count=int(state.get("products") or 0))
    return t(language, "page_state_failed", reason=t(language, f"fail_{state.get('reason') or 'http_error'}"))


# ── /check: can the run read this page? ─────────────────────────────
CHECK_REQUESTS = 6  # robots.txt, the page, its JSON, one product page, and a redirect or two
CHECK_TIMEOUT = 8.0
CHECK_DELAY = 1.0


@dataclass(frozen=True)
class CheckReport:
    ok: bool
    reason: str = ""
    platform: str = ""
    currency: str = ""
    products: int = 0
    sized: int = 0
    fabric: int = 0
    fabric_on_page: bool | None = None  # None: not needed, or could not be checked


def check_fetcher(resolver=None) -> GuardedFetcher:
    """A fetcher sized for one live check inside a chat reply."""
    return GuardedFetcher(resolver=resolver, max_requests=CHECK_REQUESTS, timeout=CHECK_TIMEOUT, delay=CHECK_DELAY)


async def check_page(fetcher: GuardedFetcher, url: str) -> CheckReport:
    """Read ``url`` as the wardrobe run would and say what it found, or why it could not."""
    try:
        result = await read_watched_page(fetcher, url)
    except FetchError as exc:
        return CheckReport(False, exc.reason)
    except Exception as exc:  # noqa: BLE001 — the chat gets an answer, the log gets the type
        logs.event("check_page_error", logging.ERROR, error=type(exc).__name__)
        return CheckReport(False, UNREADABLE)
    reading = result.reading
    if not result.ok or reading is None:
        return CheckReport(False, result.reason or NOT_RECOGNISED, reading.platform if reading else "")
    products = reading.products
    fabric = sum(bool(p.materials) for p in products)
    on_page: bool | None = None
    if fabric < len(products):
        sample = next(p for p in products if not p.materials)
        try:
            page = await fetcher.get(sample.url)
            on_page = bool(enrich(sample, page.text).materials)
        except Exception:  # noqa: BLE001 — "could not be checked" is the honest answer
            on_page = None
    return CheckReport(
        True, platform=reading.platform, currency=reading.currency or "?", products=len(products),
        sized=sum(p.sizes_known for p in products), fabric=fabric, fabric_on_page=on_page,
    )
