"""Engine → household bot: post deal cards, read 👍/👎 back.

The household bot (``bot/``, ``docs/bot.md``) is a private Azure Function holding every
household member's chat, profile and ledger. This public engine only ever sends it public market
data — deals from hunts already in the public config — and reads back one thing: which product
URLs a member currently rates 👍 or 👎. Members, purchases and anything private never cross.

Configured by two repository secrets, passed to the workflows as environment variables:

* ``DEALSCOUT_BOT_URL`` — ``https://<app>.azurewebsites.net/api/engine``
* ``DEALSCOUT_BOT_ENGINE_TOKEN`` — the bot's engine API token. **Not** the Telegram bot
  token, which lives only in the Function's app settings.

Unconfigured is a normal state (local runs, forks, CI): every call returns at once and the
caller falls back to email. Delivery is reported in three states so email stays a *fallback*:

* ``DELIVERED`` — at least one card reached a member;
* ``HANDLED`` — the bot was reached and chose silence on purpose (paused, muted, already sent
  at that price, or 👎/bought in the household). Not an error, and no email;
* ``UNAVAILABLE`` — unconfigured, unreachable, an API error, no members yet, or a send failed.
  Only this sends the email, and only this can fail the run (if the email fails too).

Logs never carry the URL, the token, the payload or a response body: Actions logs are public.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from urllib.parse import urlsplit

import aiohttp

from .hunt import resolve_attrs
from .models import Change, Feedback, Hunt, Product, Verdict
from .monitor import canonical_url
from .notify import _row_facts
from .pricehistory import PriceMemory
from .shortlist import Delivery, delivery_for, import_quote, matched_sizes

logger = logging.getLogger("dealscout.botclient")

URL_ENV = "DEALSCOUT_BOT_URL"
TOKEN_ENV = "DEALSCOUT_BOT_ENGINE_TOKEN"
MAX_CARDS = 25  # per request, the bot's limit
POST_TIMEOUT = 200  # seconds: a full batch to two members is paced at ~1 message/second
GET_TIMEOUT = 30
FEEDBACK_DAYS = 180
_FEED_JUNK = re.compile(r"[^a-z0-9-]+")
_HTTP_URL = re.compile(r"^https?://[^\s]+$", re.IGNORECASE)
_CURRENCY = re.compile(r"^[A-Z]{3}$")
_CHANGES = ("new", "price-drop", "back-in-stock")
_BANDS = ("must-buy", "good")


class BotDelivery(str, Enum):
    DELIVERED = "delivered"
    HANDLED = "handled"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class BotBatch:
    """One feed's cards, in the bot's API contract v1 (see docs/bot.md)."""

    feed: str
    feed_label: str
    kind: str  # hunt | shortlist
    summary: str
    cards: tuple[dict, ...]

    def payload(self, cards: Iterable[dict] | None = None) -> dict:
        return {
            "version": 1,
            "feed": self.feed,
            "feed_label": self.feed_label[:120],
            "kind": self.kind,
            "summary": self.summary[:200],
            "cards": list(self.cards if cards is None else cards),
        }


def feed_id(text: str) -> str:
    """A hunt id as a bot feed id: lowercase letters, digits and hyphens, at most 40."""
    cleaned = _FEED_JUNK.sub("-", text.lower()).strip("-")[:40].strip("-")
    return cleaned or "feed"


def _plain(text: object) -> str:
    """Helper output is markdown for email; cards are plain text."""
    return " ".join(str(text or "").replace("**", "").split()).strip("_ ")[:200]


def _phrases(value: object) -> list[str]:
    """notify's wording as plain lines: one phrase, or a list of phrases or (phrase, emphasis)."""
    if not value:
        return []
    if isinstance(value, str):
        return [_plain(value)]
    phrases = (item[0] if isinstance(item, (tuple, list)) and item else item for item in value)
    return [_plain(phrase) for phrase in phrases if phrase]


def _card(
    product: Product,
    hunt: Hunt,
    table: dict[str, Delivery],
    vocab: dict | None,
    memory: PriceMemory | None,
    *,
    band: str = "",
    change: Change | None = None,
    caveat: str = "",
) -> dict | None:
    """One product as a card. Wording comes from notify's row facts, as in the email."""
    # The bot refuses a whole batch over one bad card, so anything it would refuse stays out.
    if product.price <= 0 or len(product.url) > 1000 or not _HTTP_URL.match(product.url):
        return None
    facts = _row_facts(product, hunt, table, resolve_attrs(product, hunt, vocab), memory)
    total = float(facts.get("total") or product.price)
    landed = round(total, 2) if total > product.price + 0.005 else None
    # Outside the EU the landed cost is a customs quote. When its delivered price is not
    # known, the figure above is only its floor: the card says "unknown" as the email does,
    # rather than presenting the floor as what the find costs delivered.
    customs = import_quote(product, delivery_for(product.source, table))
    notes: list[str] = []
    if customs is not None and customs.total is None:
        landed = None
        notes.append(_plain(facts.get("delivered") or customs.phrase()))
    # The shop's "was" travels as `was` and the bot prints it as the shop's claim; the
    # discount and memory lines are notify's own wording, whatever shape notify gives them.
    notes += [phrase for key in ("tier", "discount", "memory") for phrase in _phrases(facts.get(key))]
    if (landed is None or customs is not None) and facts.get("cost_note"):
        notes.append(_plain(facts.get("cost_note")))
    if caveat:
        notes.append(_plain(caveat))
    currency = (product.currency or "EUR").upper()
    confirmed = bool(facts.get("size_confirmed"))
    kind = change.kind if change is not None and change.kind in _CHANGES else ""
    return {
        "url": product.url,
        "title": _plain(product.title) or product.url[:200],
        "price": round(product.price, 2),
        "currency": currency if _CURRENCY.match(currency) else "EUR",
        "was": round(product.reference_price, 2)
        if product.reference_price and product.reference_price > product.price
        else None,
        "band": band if band in _BANDS else "",
        "change": kind,
        "previous_price": round(change.previous_price, 2)
        if kind == "price-drop" and change is not None and change.previous_price
        else None,
        "shop": _plain(facts.get("where") or product.source)[:120],
        "landed": landed,
        "sizes": [str(s)[:12] for s in matched_sizes(product, hunt)][:20] if confirmed else [],
        "size_confirmed": confirmed,
        "notes": [n for n in notes if n][:6],
    }


def hunt_batch(
    hunt: Hunt,
    results: list[tuple[Product, Verdict, Change | None]],
    vocab: dict | None = None,
    memory: dict[str, PriceMemory] | None = None,
    table: dict[str, Delivery] | None = None,
) -> BotBatch:
    """A hunt's reportable finds (new, cheaper or back in stock), best first."""
    cards = []
    for product, verdict, change in results:
        caveats = [r for r in verdict.reasons if r.startswith("verify on click")]
        card = _card(
            product, hunt, table or {}, vocab, (memory or {}).get(canonical_url(product.url)),
            band=verdict.band, change=change, caveat=caveats[0] if caveats else "",
        )
        if card:
            cards.append(card)
    return BotBatch(
        feed=feed_id(hunt.id),
        feed_label=hunt.label or hunt.id,
        kind="hunt",
        summary=f"{len(cards)} new or changed",
        cards=tuple(cards),
    )


def shortlist_batch(
    hunt: Hunt,
    confirmed: list[Product],
    unconfirmed: list[Product],
    table: dict[str, Delivery],
    vocab: dict | None = None,
    memory: dict[str, PriceMemory] | None = None,
) -> BotBatch:
    """The shortlist as cards: in-size boots first, then those whose size the shop never stated."""
    cards = []
    for product in [*confirmed, *unconfirmed]:
        card = _card(product, hunt, table, vocab, (memory or {}).get(canonical_url(product.url)))
        if card:
            cards.append(card)
    return BotBatch(
        feed=feed_id(f"{hunt.id}-shortlist"),
        feed_label=f"Shortlist · {hunt.label or hunt.id}",
        kind="shortlist",
        summary=f"{len(confirmed)} in your size, {len(unconfirmed)} to check",
        cards=tuple(cards),
    )


def _config() -> tuple[str, str]:
    """(base URL, token), or ("", "") when unconfigured or unsafe to use."""
    url = os.getenv(URL_ENV, "").strip().rstrip("/")
    token = os.getenv(TOKEN_ENV, "").strip()
    if not url or not token:
        return "", ""
    parts = urlsplit(url)
    local = parts.hostname in ("localhost", "127.0.0.1")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        # Never send the token over plain HTTP to a remote host.
        logger.warning("%s is not an https URL — household bot disabled for this run", URL_ENV)
        return "", ""
    return url, token


def configured() -> bool:
    return bool(_config()[0])


def classify(report: object) -> BotDelivery:
    """Turn the bot's delivery counts into delivered / handled / unavailable."""
    if not isinstance(report, dict):
        logger.warning("household bot answered without delivery counts — falling back to email")
        return BotDelivery.UNAVAILABLE
    try:
        members = int(report.get("members", 0))
        sent = int(report.get("sent", 0))
        failed = int(report.get("failed", 0))
    except (TypeError, ValueError):
        logger.warning("household bot answered with malformed counts — falling back to email")
        return BotDelivery.UNAVAILABLE
    if members <= 0:
        logger.warning("household bot has no members yet — falling back to email")
        return BotDelivery.UNAVAILABLE
    if failed > 0:
        logger.warning("household bot could not send %d card(s) — falling back to email", failed)
        return BotDelivery.UNAVAILABLE
    if sent > 0:
        return BotDelivery.DELIVERED
    return BotDelivery.HANDLED


async def _post(session: aiohttp.ClientSession, url: str, token: str, payload: dict) -> BotDelivery:
    try:
        async with session.post(
            f"{url}/cards",
            json=payload,
            headers={"Authorization": f"Bearer {token}"},
            timeout=aiohttp.ClientTimeout(total=POST_TIMEOUT),
        ) as response:
            if response.status != 200:
                logger.warning("household bot refused the cards: HTTP %s — falling back to email",
                               response.status)
                return BotDelivery.UNAVAILABLE
            report = await response.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
        logger.warning("household bot unreachable (%s) — falling back to email", type(exc).__name__)
        return BotDelivery.UNAVAILABLE
    return classify(report)


async def deliver_to_bot(batches: list[BotBatch]) -> BotDelivery:
    """Post every batch (25 cards per request) and summarise how it went."""
    url, token = _config()
    if not url:
        logger.info("household bot not configured — email is the channel")
        return BotDelivery.UNAVAILABLE
    outcomes: list[BotDelivery] = []
    async with aiohttp.ClientSession() as session:
        for batch in batches:
            # At least one request per batch: an empty shortlist still reports, as a header.
            for start in range(0, max(len(batch.cards), 1), MAX_CARDS):
                outcome = await _post(session, url, token, batch.payload(batch.cards[start:start + MAX_CARDS]))
                if outcome is BotDelivery.UNAVAILABLE:
                    return outcome
                outcomes.append(outcome)
    result = BotDelivery.DELIVERED if BotDelivery.DELIVERED in outcomes else BotDelivery.HANDLED
    cards = sum(len(b.cards) for b in batches)
    logger.info("household bot: %d card(s) posted — %s", cards, result.value)
    return result


async def read_bot_feedback(days: int = FEEDBACK_DAYS) -> list[Feedback]:
    """Members' current 👍/👎 on engine cards from the last ``days``; [] when unavailable."""
    url, token = _config()
    if not url:
        return []
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{url}/feedback",
                params={"since": since},
                headers={"Authorization": f"Bearer {token}"},
                timeout=aiohttp.ClientTimeout(total=GET_TIMEOUT),
            ) as response:
                if response.status != 200:
                    logger.warning("household bot feedback unavailable: HTTP %s", response.status)
                    return []
                data = await response.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
        logger.warning("household bot feedback unavailable (%s)", type(exc).__name__)
        return []
    events = data.get("events") if isinstance(data, dict) else None
    out = [
        Feedback(url=str(e["url"]), verdict=str(e["verdict"]), when=str(e.get("at") or ""))
        for e in events or []
        if isinstance(e, dict) and e.get("url") and e.get("verdict") in ("up", "down")
    ]
    logger.info("household bot: %d rating(s) read", len(out))
    return out
