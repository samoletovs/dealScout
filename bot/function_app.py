"""Azure Functions entry point: the Telegram webhook, the engine API and the wardrobe timer.

The handlers live in ``dealbot/`` and are tested without the Functions runtime; this module
only adapts HTTP requests and the timer to them. State is Azure Table Storage reached through
the app's managed identity (``DEALBOT_TABLE_URL``); see ``docs/bot.md``.

The engine (``dealscout/``, ``data/``, ``config.example.yaml``) is copied into the package
by ``python bot/manage.py package``; the wardrobe run imports it from there.
"""

from __future__ import annotations

import json
import logging

import azure.functions as func
from dealbot import logs
from dealbot.engine import handle_cards, handle_feedback
from dealbot.repos import Store, open_store
from dealbot.settings import Settings
from dealbot.storage import utc_now
from dealbot.telegram import Telegram
from dealbot.wardroberun import load_rules, run_wardrobe
from dealbot.webhook import handle_telegram

# The Azure SDK logs table URLs (which carry chat ids) and aiohttp can log Telegram URLs (which
# carry the bot token). Both are pinned to WARNING before anything else runs.
logs.quiet_third_party_loggers()

# 05:15 UTC, 07:15 or 08:15 in Riga: once a day, before the household's morning.
WARDROBE_SCHEDULE = "0 15 5 * * *"

app = func.FunctionApp()
_stores: dict[tuple[str, str, str, str], Store] = {}


def _store(settings: Settings) -> Store:
    """One Store per process and configuration, so tables are created once per cold start."""
    key = (settings.table_url, settings.table_connection, settings.table_prefix, settings.db_path)
    if key not in _stores:
        _stores[key] = open_store(settings)
    return _stores[key]


def _json(status: int, payload: dict) -> func.HttpResponse:
    return func.HttpResponse(json.dumps(payload), status_code=status, mimetype="application/json")


def _unavailable(error: Exception) -> func.HttpResponse:
    logs.event("storage_unavailable", logging.ERROR, error=type(error).__name__)
    return _json(503, {"error": "storage not configured"})


@app.route(route="telegram", methods=["POST"], auth_level=func.AuthLevel.ANONYMOUS)
async def telegram_webhook(req: func.HttpRequest) -> func.HttpResponse:
    settings = Settings.from_env()
    try:
        store = _store(settings)
    except Exception as exc:  # noqa: BLE001 — reported as 503 without detail
        return _unavailable(exc)
    async with Telegram(settings.bot_token) as telegram:
        status, payload = await handle_telegram(settings, store, telegram, req.headers, req.get_body())
    return _json(status, payload)


@app.route(route="engine/cards", methods=["POST"], auth_level=func.AuthLevel.ANONYMOUS)
async def engine_cards(req: func.HttpRequest) -> func.HttpResponse:
    settings = Settings.from_env()
    try:
        store = _store(settings)
    except Exception as exc:  # noqa: BLE001
        return _unavailable(exc)
    async with Telegram(settings.bot_token) as telegram:
        status, payload = await handle_cards(
            settings, store, telegram, req.headers, req.get_body(), utc_now()
        )
    return _json(status, payload)


@app.route(route="engine/feedback", methods=["GET"], auth_level=func.AuthLevel.ANONYMOUS)
async def engine_feedback(req: func.HttpRequest) -> func.HttpResponse:
    settings = Settings.from_env()
    try:
        store = _store(settings)
    except Exception as exc:  # noqa: BLE001
        return _unavailable(exc)
    status, payload = handle_feedback(settings, store, req.headers, req.params, utc_now())
    return _json(status, payload)


@app.timer_trigger(schedule=WARDROBE_SCHEDULE, arg_name="timer", run_on_startup=False, use_monitor=True)
async def wardrobe_timer(timer: func.TimerRequest) -> None:
    """Read every member's watched pages and send each member their own wardrobe cards."""
    settings = Settings.from_env()
    if not settings.bot_token:
        logs.event("wardrobe_skipped", logging.WARNING, reason="no_bot_token")
        return
    try:
        store = _store(settings)
        rules = load_rules(settings)
    except Exception as exc:  # noqa: BLE001 — reported by type, never by content
        logs.event("wardrobe_unavailable", logging.ERROR, error=type(exc).__name__)
        raise
    async with Telegram(settings.bot_token) as telegram:
        await run_wardrobe(store, telegram, rules=rules, default_language=settings.language)
