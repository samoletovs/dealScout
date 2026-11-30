"""Telegram webhook intake.

The route has to be anonymous (Telegram cannot send an Azure Function key), so the secret
token Telegram echoes in ``X-Telegram-Bot-Api-Secret-Token`` is the only thing separating a
real update from a forged one that rewrites someone's profile. It fails closed: no secret
configured means every call is refused.

A handled update always answers 200, even when handling failed: Telegram retries any other
status, and a poison update would then loop forever.
"""

from __future__ import annotations

import hmac
import json
import logging
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

from . import logs
from .bot import Bot
from .engine import header
from .repos import Store
from .settings import MIN_SECRET_CHARS, Settings
from .storage import utc_now
from .telegram import Telegram
from .urlguard import Resolver

SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"


def check_webhook_secret(configured: str, provided: str) -> int:
    """0 to accept; otherwise the HTTP status to answer with."""
    if not configured or len(configured) < MIN_SECRET_CHARS:
        return 503
    if not provided or not hmac.compare_digest(provided.encode("utf-8"), configured.encode("utf-8")):
        return 403
    return 0


async def handle_telegram(
    settings: Settings,
    store: Store,
    telegram: Telegram,
    headers: Mapping[str, str],
    body: bytes,
    *,
    now: Callable[[], datetime] = utc_now,
    resolver: Resolver | None = None,
) -> tuple[int, dict[str, Any]]:
    status = check_webhook_secret(settings.webhook_secret, header(headers, SECRET_HEADER))
    if status:
        logs.event("webhook_refused", logging.WARNING, status=status)
        return status, {"ok": False}
    try:
        update = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return 400, {"ok": False}
    if not isinstance(update, dict):
        return 400, {"ok": False}
    bot = Bot(store, telegram, settings, now=now, resolver=resolver)
    try:
        action = await bot.handle_update(update)
    except Exception:  # noqa: BLE001 — logged by the bot as a typed event; see module docstring
        action = "error"
    return 200, {"ok": True, "action": action}
