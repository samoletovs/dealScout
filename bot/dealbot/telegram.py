"""A small Telegram Bot API client (aiohttp), built so the bot token never reaches a log.

The token is part of every request path, and aiohttp repeats the full URL in its exception
text. So a failure is re-raised as :class:`TelegramError` carrying only the method name and a
status code, and it is raised *after* the ``except`` block so the original exception is not
chained onto it either.

Messages are plain text, never Markdown: product titles are full of ``_``, ``*`` and ``[``,
and one missed escape is a 400 for that card only.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp

API_ROOT = "https://api.telegram.org"
# The webhook and long polling subscribe to the same update types, so the two cannot drift.
ALLOWED_UPDATES = ("message", "callback_query")
MESSAGE_LIMIT = 3500  # below Telegram's 4096, leaving room for the AI-disclosure prefix
PER_CHAT_INTERVAL = 1.05  # Telegram allows about one message per second in a chat
MAX_RETRY_AFTER = 5


class TelegramError(RuntimeError):
    """A failed Bot API call, described without the token-bearing URL."""

    def __init__(self, method: str, status: object = None, retry_after: int | None = None) -> None:
        super().__init__(f"{method} failed: {status if status is not None else 'network error'}")
        self.method = method
        self.status = status
        self.retry_after = retry_after


def message_parts(text: str, limit: int = MESSAGE_LIMIT) -> list[str]:
    """Split long text on line boundaries into Telegram-sized parts."""
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    current = ""
    for line in text.split("\n"):
        while len(line) > limit:
            if current:
                parts.append(current)
                current = ""
            parts.append(line[:limit])
            line = line[limit:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit:
            parts.append(current)
            current = line
        else:
            current = candidate
    if current:
        parts.append(current)
    return parts


class Telegram:
    def __init__(
        self,
        token: str,
        *,
        session: aiohttp.ClientSession | None = None,
        timeout: float = 30.0,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    ) -> None:
        self.token = token
        self._session = session
        self._owns_session = False
        self._timeout = timeout
        self._monotonic = monotonic
        self._sleep = sleep
        self._last_sent: dict[str, float] = {}

    async def __aenter__(self) -> Telegram:
        if self._session is None:
            self._session = aiohttp.ClientSession()
            self._owns_session = True
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._owns_session and self._session is not None:
            await self._session.close()
            self._session = None
            self._owns_session = False

    async def call(self, method: str, payload: dict[str, Any], timeout: float | None = None) -> Any:
        if not self.token:
            raise TelegramError(method, "no token configured")
        session = self._session
        temporary = session is None
        if session is None:
            session = aiohttp.ClientSession()
        status: int | None = None
        data: Any = None
        failed = False
        try:
            async with session.post(
                f"{API_ROOT}/bot{self.token}/{method}",
                json=payload,
                timeout=aiohttp.ClientTimeout(total=timeout or self._timeout),
            ) as response:
                status = response.status
                data = await response.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            failed = True
        finally:
            if temporary:
                await session.close()
        if failed or not isinstance(data, dict):
            raise TelegramError(method, status)
        if data.get("ok") is True:
            return data.get("result")
        parameters = data.get("parameters") if isinstance(data.get("parameters"), dict) else {}
        retry_after = parameters.get("retry_after")
        raise TelegramError(
            method, data.get("error_code", status),
            int(retry_after) if isinstance(retry_after, (int, float)) else None,
        )

    async def _paced(self, chat_id: str, method: str, payload: dict[str, Any]) -> Any:
        wait = self._last_sent.get(chat_id, -1e9) + PER_CHAT_INTERVAL - self._monotonic()
        if wait > 0:
            await self._sleep(wait)
        try:
            return await self.call(method, payload)
        except TelegramError as exc:
            if exc.status != 429 or exc.retry_after is None or exc.retry_after > MAX_RETRY_AFTER:
                raise
            await self._sleep(exc.retry_after)
            return await self.call(method, payload)
        finally:
            self._last_sent[chat_id] = self._monotonic()

    async def send_message(
        self,
        chat_id: str,
        text: str,
        reply_markup: dict[str, Any] | None = None,
        preview_url: str = "",
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
        if preview_url:
            payload["link_preview_options"] = {"url": preview_url, "prefer_small_media": True}
        else:
            payload["link_preview_options"] = {"is_disabled": True}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        result = await self._paced(str(chat_id), "sendMessage", payload)
        return result if isinstance(result, dict) else {}

    async def answer_callback(self, callback_id: str, text: str = "") -> None:
        await self.call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:190]})

    async def edit_reply_markup(self, chat_id: str, message_id: int, reply_markup: dict[str, Any]) -> None:
        await self.call(
            "editMessageReplyMarkup",
            {"chat_id": chat_id, "message_id": message_id, "reply_markup": reply_markup},
        )

    async def get_me(self) -> dict[str, Any]:
        result = await self.call("getMe", {})
        return result if isinstance(result, dict) else {}

    async def set_webhook(self, url: str, secret: str) -> None:
        await self.call("setWebhook", {
            "url": url,
            "secret_token": secret,
            "allowed_updates": list(ALLOWED_UPDATES),
            # One update at a time: two quick edits can then never overwrite each other's
            # profile save. A two-person household does not need more.
            "max_connections": 1,
        })

    async def delete_webhook(self) -> None:
        await self.call("deleteWebhook", {"drop_pending_updates": False})

    async def webhook_info(self) -> dict[str, Any]:
        result = await self.call("getWebhookInfo", {})
        return result if isinstance(result, dict) else {}

    async def set_commands(self, commands: list[tuple[str, str]], language: str = "") -> None:
        payload: dict[str, Any] = {
            "commands": [{"command": c, "description": d} for c, d in commands],
            "scope": {"type": "all_private_chats"},
        }
        if language:
            payload["language_code"] = language
        await self.call("setMyCommands", payload)

    async def get_updates(self, offset: int, timeout: int = 25) -> list[dict[str, Any]]:
        result = await self.call(
            "getUpdates",
            {"offset": offset, "timeout": timeout, "allowed_updates": list(ALLOWED_UPDATES)},
            timeout=timeout + 10,
        )
        return result if isinstance(result, list) else []
