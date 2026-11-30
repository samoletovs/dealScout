"""The engine API: how the public dealScout engine posts deal cards and reads 👍/👎 back.

Contract v1 (``docs/bot.md`` has the full reference):

* ``POST /api/engine/cards`` — a batch of cards for one feed. Responds with delivery counts.
* ``GET /api/engine/feedback?since=<ISO-8601>`` — each member's current 👍/👎 on cards that
  came from the engine. No member identity, no purchases, nothing from the private wardrobe run.

Both require ``Authorization: Bearer <DEALBOT_ENGINE_TOKEN>``, compared in constant time. With
no token configured (or one shorter than 32 characters) the API refuses everything (503):
the URL is public, and an open endpoint would let anyone message the household.
Errors never echo the request back.
"""

from __future__ import annotations

import hmac
import json
import logging
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from . import logs
from .cards import BatchError, CardSender, parse_batch
from .repos import DOWN, UP, Store
from .settings import MIN_SECRET_CHARS, Settings
from .storage import iso, parse_iso
from .telegram import Telegram

API_VERSION = 1
MAX_BODY_BYTES = 256 * 1024
DEFAULT_FEEDBACK_DAYS = 180
MAX_FEEDBACK_DAYS = 400
MAX_EVENTS = 1000


def header(headers: Mapping[str, str], name: str) -> str:
    """Case-insensitive header lookup on any mapping."""
    value = headers.get(name)
    if value is None:
        lowered = name.lower()
        for key, candidate in headers.items():
            if str(key).lower() == lowered:
                value = candidate
                break
    return str(value or "")


def check_bearer(configured: str, authorization: str) -> int:
    """0 when the bearer token matches; otherwise the HTTP status to answer with."""
    if not configured or len(configured) < MIN_SECRET_CHARS:
        return 503
    scheme, _, token = authorization.strip().partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return 401
    if not hmac.compare_digest(token.strip().encode("utf-8"), configured.encode("utf-8")):
        return 401
    return 0


def _refusal(status: int) -> tuple[int, dict[str, Any]]:
    error = "engine API not configured" if status == 503 else "unauthorized"
    logs.event("engine_refused", logging.WARNING, status=status)
    return status, {"error": error}


async def handle_cards(
    settings: Settings, store: Store, telegram: Telegram, headers: Mapping[str, str],
    body: bytes, now: datetime,
) -> tuple[int, dict[str, Any]]:
    status = check_bearer(settings.engine_token, header(headers, "Authorization"))
    if status:
        return _refusal(status)
    if not settings.bot_token:
        logs.event("engine_refused", logging.ERROR, status=503, reason="no_bot_token")
        return 503, {"error": "bot token not configured"}
    if len(body) > MAX_BODY_BYTES:
        return 413, {"error": f"body larger than {MAX_BODY_BYTES} bytes"}
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return 400, {"error": "body: invalid JSON"}
    try:
        batch = parse_batch(payload)
    except BatchError as exc:
        logs.event("engine_batch_rejected", logging.WARNING)
        return 400, {"error": str(exc)}
    sender = CardSender(store, telegram, now=lambda: now, default_language=settings.language)
    report = await sender.deliver(batch, origin="engine")
    return 200, {"version": API_VERSION, **report.to_dict()}


def handle_feedback(
    settings: Settings, store: Store, headers: Mapping[str, str], params: Mapping[str, str],
    now: datetime,
) -> tuple[int, dict[str, Any]]:
    status = check_bearer(settings.engine_token, header(headers, "Authorization"))
    if status:
        return _refusal(status)
    raw_since = str(params.get("since") or "").strip()
    since = parse_iso(raw_since) if raw_since else now - timedelta(days=DEFAULT_FEEDBACK_DAYS)
    if since is None:
        return 400, {"error": "since: expected an ISO-8601 timestamp"}
    since = max(since, now - timedelta(days=MAX_FEEDBACK_DAYS))
    floor = iso(since)
    events = sorted(
        (
            {
                "at": str(entry.get("at") or ""),
                "url": str(entry.get("url") or ""),
                "verdict": str(entry.get("verdict")),
                "feed": str(entry.get("feed") or ""),
            }
            for entry in store.current_verdicts().values()
            if entry.get("origin") == "engine"
            and entry.get("verdict") in (UP, DOWN)
            and entry.get("url")
            and str(entry.get("at") or "") >= floor
        ),
        key=lambda e: (e["at"], e["url"]),
    )
    truncated = len(events) > MAX_EVENTS
    return 200, {
        "version": API_VERSION,
        "now": iso(now),
        "events": events[-MAX_EVENTS:],
        "truncated": truncated,
    }
