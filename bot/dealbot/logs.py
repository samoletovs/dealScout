"""Structured log events that carry no household data.

Everything the bot logs can end up in Application Insights, kept for 90 days and readable by
anyone with access to the resource group. So callers pass only operational facts: an action
name, counts, an error *type*. Never a chat id, a handle, message text, a URL, a brand, a size
or a token. ``tests/bot/test_bot_privacy.py`` runs a whole household journey and fails if any
household value reaches a log record.
"""

from __future__ import annotations

import json
import logging
import re

log = logging.getLogger("dealbot")

# Enumerated words only (action names, error class names). Anything else is replaced, so a
# careless call site cannot write free text into the log.
_SAFE_WORD = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]{0,47}$")

# The Azure SDK logs every request URL at INFO, and Table Storage URLs carry partition keys,
# which are chat ids. aiohttp can log full URLs too, and Telegram URLs carry the bot token.
NOISY_LOGGERS = (
    "azure",
    "azure.core.pipeline.policies.http_logging_policy",
    "azure.identity",
    "aiohttp",
    "aiohttp.access",
    "aiohttp.client",
    "urllib3",
)


def quiet_third_party_loggers() -> None:
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


def _safe(value: object) -> object:
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    if isinstance(value, str) and _SAFE_WORD.match(value):
        return value
    return "<redacted>"


def event(name: str, level: int = logging.INFO, **fields: object) -> None:
    """Log one event as JSON: ``{"event": name, ...}`` with only safe scalar fields."""
    payload = {"event": _safe(name), **{key: _safe(value) for key, value in fields.items()}}
    log.log(level, json.dumps(payload, sort_keys=True))
