"""The engine API served by aiohttp, for local mode (``manage.py poll --serve``) and tests.

The Azure Function (``function_app.py``) and this server call the same handlers, so an
end-to-end test against this server exercises the real HTTP contract the engine relies on.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from aiohttp import web

from .engine import MAX_BODY_BYTES, handle_cards, handle_feedback
from .repos import Store
from .settings import Settings
from .storage import utc_now
from .telegram import Telegram


def make_app(
    settings: Settings, store: Store, telegram: Telegram, now: Callable[[], datetime] = utc_now
) -> web.Application:
    async def cards(request: web.Request) -> web.Response:
        body = await request.read()  # aiohttp answers 413 itself above client_max_size
        status, payload = await handle_cards(settings, store, telegram, request.headers, body, now())
        return web.json_response(payload, status=status)

    async def feedback(request: web.Request) -> web.Response:
        status, payload = handle_feedback(settings, store, request.headers, request.query, now())
        return web.json_response(payload, status=status)

    app = web.Application(client_max_size=MAX_BODY_BYTES)
    app.router.add_post("/api/engine/cards", cards)
    app.router.add_get("/api/engine/feedback", feedback)
    return app
