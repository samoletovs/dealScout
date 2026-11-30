"""Deal cards: the payload the engine posts, how a card reads in chat, and fan-out to members.

**Wording.** The retailer's reference price is shown only as its own claim
(``shop's "was" €130 (its claim)``) and the bot never derives a percentage from it. Discount
and price-memory wording arrives in ``notes``, written by the engine's notify helpers, so the
engine stays the single source of truth for how a deal is described.

**Fan-out** (:class:`CardSender`, the only path that sends cards — the wardrobe run uses it
too, with ``origin="private"`` and one recipient). For each member:

* paused, or the feed muted → skipped (counted, never an error);
* a product anyone in the household 👎'd or bought → not posted again;
* the same card at the same price sent recently → not repeated (14 days for hunt and private
  cards, 6 for the weekly shortlist); back-in-stock always goes out;
* otherwise one header message, then the cards, each with 👍 / 👎 / ✅ Bought.

A shortlist always reports: its header goes out even when every item is already in the chat (or
the list is empty), so a member who asked "what should I buy?" is never answered with silence.

The returned :class:`DeliveryReport` lets the engine tell "delivered" and "deliberately
quiet" apart from "failed", so email is only the fallback for a real failure.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from . import logs
from .i18n import t
from .profile import Profile
from .repos import BOUGHT, DOWN, Store
from .storage import iso, parse_iso, utc_now
from .telegram import Telegram, TelegramError

KINDS = ("hunt", "shortlist", "private")
ENGINE_KINDS = ("hunt", "shortlist")
ORIGINS = ("engine", "private")
BANDS = ("must-buy", "good")
CHANGES = ("new", "price-drop", "back-in-stock")
MAX_CARDS = 25
DEDUPE_DAYS = {"hunt": 14, "shortlist": 6, "private": 14}
FEED = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
_CURRENCY = re.compile(r"^[A-Z]{3}$")
_SYMBOLS = {"EUR": "€", "GBP": "£", "USD": "$"}
_TRACKING_KEYS = {"gclid", "fbclid", "msclkid", "mc_cid", "mc_eid", "ref", "referrer", "_branch_match_id"}
_ICONS = {"hunt": "🔔", "shortlist": "🛒", "private": "🧥"}


class BatchError(ValueError):
    """An invalid payload. The message names the field, never echoes its value."""


def canonical_url(url: str) -> str:
    """Tracking parameters stripped so one product keys the same across runs (fragment kept)."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    kept = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in _TRACKING_KEYS and not k.lower().startswith("utm_")
    ]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(kept),
                       parts.fragment))


def card_key(url: str) -> str:
    return hashlib.sha256(canonical_url(url).encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class Card:
    url: str
    title: str
    price: float
    currency: str = "EUR"
    was: float | None = None
    band: str = ""
    change: str = ""
    previous_price: float | None = None
    shop: str = ""
    landed: float | None = None
    sizes: tuple[str, ...] = ()
    size_confirmed: bool = False
    notes: tuple[str, ...] = ()
    # Engine cards carry EU shoe sizes; a wardrobe card carries the shop's own labels (M, 50).
    sizes_eu: bool = True

    @property
    def key(self) -> str:
        return card_key(self.url)


@dataclass(frozen=True)
class Batch:
    feed: str
    feed_label: str
    kind: str
    cards: tuple[Card, ...]
    summary: str = ""


# ── validation ──────────────────────────────────────────────────────
def _text(value: object, field: str, limit: int, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise BatchError(f"{field}: expected text")
    cleaned = " ".join("".join(ch for ch in value if ch.isprintable()).split())
    if required and not cleaned:
        raise BatchError(f"{field}: required")
    if len(cleaned) > limit:
        raise BatchError(f"{field}: longer than {limit} characters")
    return cleaned


def _amount(value: object, field: str, required: bool = False) -> float | None:
    if value is None:
        if required:
            raise BatchError(f"{field}: required")
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BatchError(f"{field}: expected a number")
    number = float(value)
    if not math.isfinite(number) or number <= 0 or number >= 1_000_000:
        raise BatchError(f"{field}: out of range")
    return round(number, 2)


def _url(value: object, field: str) -> str:
    url = _text(value, field, 1000, required=True)
    if " " in url:
        raise BatchError(f"{field}: expected an http(s) URL")
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise BatchError(f"{field}: expected an http(s) URL") from exc
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise BatchError(f"{field}: expected an http(s) URL")
    return url


def _card(raw: object, path: str) -> Card:
    if not isinstance(raw, dict):
        raise BatchError(f"{path}: expected an object")
    band = _text(raw.get("band"), f"{path}.band", 20)
    change = _text(raw.get("change"), f"{path}.change", 20)
    if band and band not in BANDS:
        raise BatchError(f"{path}.band: unknown value")
    if change and change not in CHANGES:
        raise BatchError(f"{path}.change: unknown value")
    currency = _text(raw.get("currency") or "EUR", f"{path}.currency", 3).upper()
    if not _CURRENCY.match(currency):
        raise BatchError(f"{path}.currency: expected a 3-letter code")
    sizes = raw.get("sizes") or []
    notes = raw.get("notes") or []
    if not isinstance(sizes, list) or len(sizes) > 20:
        raise BatchError(f"{path}.sizes: expected at most 20 sizes")
    if not isinstance(notes, list) or len(notes) > 6:
        raise BatchError(f"{path}.notes: expected at most 6 notes")
    confirmed = raw.get("size_confirmed", False)
    if not isinstance(confirmed, bool):
        raise BatchError(f"{path}.size_confirmed: expected true or false")
    return Card(
        url=_url(raw.get("url"), f"{path}.url"),
        title=_text(raw.get("title"), f"{path}.title", 200, required=True),
        price=_amount(raw.get("price"), f"{path}.price", required=True) or 0.0,
        currency=currency,
        was=_amount(raw.get("was"), f"{path}.was"),
        band=band,
        change=change,
        previous_price=_amount(raw.get("previous_price"), f"{path}.previous_price"),
        shop=_text(raw.get("shop"), f"{path}.shop", 120),
        landed=_amount(raw.get("landed"), f"{path}.landed"),
        sizes=tuple(s for s in (_text(x, f"{path}.sizes", 12) for x in sizes) if s),
        size_confirmed=confirmed,
        notes=tuple(n for n in (_text(x, f"{path}.notes", 200) for x in notes) if n),
    )


def parse_batch(payload: object, kinds: tuple[str, ...] = ENGINE_KINDS) -> Batch:
    """Validate an engine payload (API contract v1) into a :class:`Batch`."""
    if not isinstance(payload, dict):
        raise BatchError("body: expected a JSON object")
    if payload.get("version") != 1:
        raise BatchError("version: expected 1")
    feed = _text(payload.get("feed"), "feed", 40, required=True)
    if not FEED.match(feed):
        raise BatchError("feed: expected lowercase letters, digits and hyphens")
    kind = _text(payload.get("kind") or "hunt", "kind", 20)
    if kind not in kinds:
        raise BatchError("kind: unknown value")
    raw_cards = payload.get("cards")
    least = 0 if kind == "shortlist" else 1
    if not isinstance(raw_cards, list) or not least <= len(raw_cards) <= MAX_CARDS:
        raise BatchError(f"cards: expected {least} to {MAX_CARDS} cards")
    return Batch(
        feed=feed,
        feed_label=_text(payload.get("feed_label"), "feed_label", 120) or feed,
        kind=kind,
        summary=_text(payload.get("summary"), "summary", 200),
        cards=tuple(_card(raw, f"cards[{i}]") for i, raw in enumerate(raw_cards)),
    )


# ── rendering ───────────────────────────────────────────────────────
def money(value: float, currency: str = "EUR") -> str:
    amount = f"{value:.0f}" if abs(value - round(value)) < 0.005 else f"{value:.2f}"
    symbol = _SYMBOLS.get(currency)
    return f"{symbol}{amount}" if symbol else f"{amount} {currency}"


def size_label(size: str) -> str:
    """'37.33' → '37⅓' and '37.67' → '37⅔', the way adidas prints thirds."""
    for decimals, glyph in ((".33", "⅓"), (".34", "⅓"), (".66", "⅔"), (".67", "⅔")):
        if size.endswith(decimals) and size[: -len(decimals)].isdigit():
            return size[: -len(decimals)] + glyph
    return size


def render_card(card: Card, language: str) -> str:
    lines: list[str] = []
    tags = []
    if card.band in BANDS:
        tags.append(t(language, f"band_{card.band}"))
    if card.change in CHANGES:
        tags.append(t(language, f"change_{card.change}"))
    if tags:
        lines.append(" · ".join(tags))
    lines.append(card.title)
    price = f"💶 {money(card.price, card.currency)}"
    if card.was and card.was > card.price:
        price += " · " + t(language, "was_claim", was=money(card.was, card.currency))
    lines.append(price)
    if card.change == "price-drop" and card.previous_price and card.previous_price > card.price:
        lines.append(t(language, "prev_price", prev=money(card.previous_price, card.currency)))
    if card.landed and card.landed > card.price + 0.005:
        delivered = t(language, "landed", landed=money(card.landed, card.currency))
        lines.append(f"{delivered} · {card.shop}" if card.shop else delivered)
    elif card.shop:
        lines.append(f"🛍 {card.shop}")
    if card.size_confirmed and card.sizes:
        key = "size_ok" if card.sizes_eu else "size_ok_as_listed"
        lines.append(t(language, key, sizes=", ".join(size_label(s) for s in card.sizes)))
    elif not card.size_confirmed:
        lines.append(t(language, "size_unknown"))
    lines.extend(f"• {note}" for note in card.notes)
    lines.append(card.url)
    return "\n".join(lines)


def card_keyboard(key: str, language: str, chosen: str = "") -> dict[str, Any]:
    buttons = []
    for code, verdict, label in (("u", "up", "btn_up"), ("d", "down", "btn_down"),
                                 ("b", "bought", "btn_bought")):
        text = t(language, label)
        buttons.append({
            "text": f"✓ {text}" if chosen == verdict else text,
            "callback_data": f"c:{code}:{key}",
        })
    return {"inline_keyboard": [buttons]}


def render_header(batch: Batch, language: str, count: int, duplicates: int) -> str:
    lines = [f"{_ICONS.get(batch.kind, '🔔')} {batch.feed_label}"]
    if batch.summary:
        lines.append(batch.summary)
    if count:
        lines.append(t(language, "header_count", count=count))
    if duplicates:
        lines.append(t(language, "header_dupes", count=duplicates))
    return "\n".join(lines)


def header_keyboard(feed: str, language: str, muted: bool = False) -> dict[str, Any]:
    label = t(language, "btn_unmute" if muted else "btn_mute")
    return {"inline_keyboard": [[{"text": label, "callback_data": f"m:{feed}"}]]}


# ── fan-out ─────────────────────────────────────────────────────────
@dataclass
class DeliveryReport:
    accepted: int = 0
    members: int = 0  # household members this batch was addressed to
    recipients: int = 0  # of those, not paused and not muted
    sent: int = 0
    duplicates: int = 0
    suppressed: int = 0  # 👎'd or bought somewhere in the household
    paused: int = 0
    muted: int = 0
    failed: int = 0

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


def _duplicate(previous: dict[str, Any], card: Card, now: datetime, window: timedelta) -> bool:
    if card.change == "back-in-stock":
        return False
    sent_at = parse_iso(str(previous.get("sent_at") or ""))
    if sent_at is None or now - sent_at > window:
        return False
    try:
        return abs(float(previous.get("price")) - card.price) < 0.01
    except (TypeError, ValueError):
        return False


class CardSender:
    """The single path that puts cards in front of household members."""

    def __init__(
        self,
        store: Store,
        telegram: Telegram,
        *,
        now: Callable[[], datetime] = utc_now,
        default_language: str = "en",
    ) -> None:
        self.store = store
        self.telegram = telegram
        self._now = now
        self.default_language = default_language

    async def deliver(
        self, batch: Batch, recipients: list[str] | None = None, origin: str = "engine"
    ) -> DeliveryReport:
        if origin not in ORIGINS:
            raise ValueError("origin must be 'engine' or 'private'")
        now = self._now()
        household = [m.chat_id for m in self.store.members()]
        targets = household if recipients is None else [r for r in recipients if r in household]
        report = DeliveryReport(accepted=len(batch.cards), members=len(targets))
        if origin == "engine":
            self.store.note_feed(batch.feed, batch.feed_label, now)
        blocked = {
            key for (_, key), entry in self.store.current_verdicts().items()
            if entry.get("verdict") in (DOWN, BOUGHT)
        }
        window = timedelta(days=DEDUPE_DAYS.get(batch.kind, 14))
        for chat_id in targets:
            profile = self.store.profile(chat_id) or Profile(language=self.default_language)
            if profile.paused:
                report.paused += 1
                continue
            if batch.feed in profile.muted:
                report.muted += 1
                continue
            report.recipients += 1
            await self._deliver_to(chat_id, profile.language, batch, origin, blocked, window, now, report)
        logs.event(
            "cards_delivered", kind=batch.kind, origin=origin, accepted=report.accepted,
            members=report.members, sent=report.sent, duplicates=report.duplicates,
            suppressed=report.suppressed, failed=report.failed,
        )
        return report

    async def _deliver_to(
        self, chat_id: str, language: str, batch: Batch, origin: str, blocked: set[str],
        window: timedelta, now: datetime, report: DeliveryReport,
    ) -> None:
        previous = self.store.cards(chat_id)
        fresh: list[Card] = []
        duplicates = 0
        for card in batch.cards:
            if card.key in blocked:
                report.suppressed += 1
            elif card.key in previous and _duplicate(previous[card.key], card, now, window):
                duplicates += 1
            elif all(card.key != other.key for other in fresh):
                fresh.append(card)
        report.duplicates += duplicates
        self.store.prune_cards(chat_id, previous, now)
        if not fresh and batch.kind != "shortlist":
            return
        try:
            await self.telegram.send_message(
                chat_id, render_header(batch, language, len(fresh), duplicates),
                reply_markup=header_keyboard(batch.feed, language) if origin == "engine" else None,
            )
        except TelegramError as exc:
            report.failed += len(fresh) or 1
            logs.event("card_send_failed", logging.WARNING, status=str(exc.status))
            return
        for index, card in enumerate(fresh):
            try:
                message = await self.telegram.send_message(
                    chat_id, render_card(card, language),
                    reply_markup=card_keyboard(card.key, language), preview_url=card.url,
                )
            except TelegramError as exc:
                logs.event("card_send_failed", logging.WARNING, status=str(exc.status))
                if exc.status == 403:  # the member blocked the bot: the rest would fail too
                    report.failed += len(fresh) - index
                    return
                report.failed += 1
                continue
            earlier = previous.get(card.key) or {}
            self.store.record_card(chat_id, card.key, {
                "feed": batch.feed,
                "feed_label": batch.feed_label,
                "kind": batch.kind,
                "origin": origin,
                "url": card.url,
                "title": card.title,
                "price": card.price,
                "currency": card.currency,
                "band": card.band,
                "change": card.change,
                "shop": card.shop,
                "notes": list(card.notes),
                "message_id": message.get("message_id"),
                "verdict": earlier.get("verdict", ""),
                "sent_at": iso(now),
            }, now)
            report.sent += 1
