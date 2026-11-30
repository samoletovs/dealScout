"""Test doubles for the household bot: Telegram, a clock, DNS and Azure Table Storage."""

from __future__ import annotations

import asyncio
import itertools
from datetime import datetime, timedelta, timezone
from typing import Any

from dealbot.pagefetch import RawResponse
from dealbot.telegram import TelegramError


class Clock:
    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


class FakeTelegram:
    """Records every call; ``fail_for`` makes sends to those chats fail with ``fail_status``."""

    def __init__(self, username: str = "dealscout_test_bot") -> None:
        self.messages: list[dict[str, Any]] = []
        self.toasts: list[str] = []
        self.edits: list[dict[str, Any]] = []
        self.fail_for: set[str] = set()
        self.fail_status: int = 500
        self.username = username
        self._ids = itertools.count(100)

    async def send_message(self, chat_id, text, reply_markup=None, preview_url=""):
        if str(chat_id) in self.fail_for:
            raise TelegramError("sendMessage", self.fail_status)
        message = {
            "chat_id": str(chat_id), "text": text, "reply_markup": reply_markup,
            "preview_url": preview_url, "message_id": next(self._ids),
        }
        self.messages.append(message)
        return {"message_id": message["message_id"]}

    async def answer_callback(self, callback_id, text=""):
        self.toasts.append(text)

    async def edit_reply_markup(self, chat_id, message_id, reply_markup):
        self.edits.append({"chat_id": str(chat_id), "message_id": message_id, "reply_markup": reply_markup})

    async def get_me(self):
        return {"username": self.username} if self.username else {}

    def texts(self, chat_id: str) -> list[str]:
        return [m["text"] for m in self.messages if m["chat_id"] == str(chat_id)]

    def last(self, chat_id: str) -> str:
        return self.texts(chat_id)[-1]


async def public_resolver(host: str) -> list[str]:
    return ["93.184.215.14"]


def resolver_for(answers: dict[str, list[str]]):
    async def resolve(host: str) -> list[str]:
        if host not in answers:
            raise OSError("no such host")
        return answers[host]

    return resolve


def text(chat_id: str, body: str, language: str = "en", username: str = "", chat_type: str = "private") -> dict:
    return {
        "update_id": 1,
        "message": {
            "message_id": 1,
            "chat": {"id": int(chat_id), "type": chat_type},
            "from": {"id": int(chat_id), "is_bot": False, "language_code": language, "username": username},
            "text": body,
        },
    }


def tap(chat_id: str, data: str, message_id: int = 101, callback_id: str = "cb") -> dict:
    return {
        "update_id": 2,
        "callback_query": {
            "id": callback_id,
            "from": {"id": int(chat_id), "is_bot": False},
            "data": data,
            "message": {"message_id": message_id, "chat": {"id": int(chat_id), "type": "private"}},
        },
    }


def run(coroutine):
    return asyncio.run(coroutine)


# ── a stand-in for azure-data-tables' service client ────────────────
class _Entity(dict):
    def __init__(self, data: dict, etag: str) -> None:
        super().__init__(data)
        self.metadata = {"etag": etag}


class FakeTableClient:
    """The slice of TableClient the backend uses, with the real SDK's quirks and exceptions.

    Notably ``delete_entity`` returns normally when the row is already gone, even with an
    ETag condition, exactly as azure-data-tables does; only a transaction reports that.
    """

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], tuple[dict, str]] = {}
        self._etags = itertools.count(1)

    def _etag(self) -> str:
        return f'W/"{next(self._etags)}"'

    def get_entity(self, partition_key, row_key):
        from azure.core.exceptions import ResourceNotFoundError

        if (partition_key, row_key) not in self.rows:
            raise ResourceNotFoundError("not found")
        data, etag = self.rows[(partition_key, row_key)]
        return _Entity(data, etag)

    def upsert_entity(self, entity, mode=None):
        self.rows[(entity["PartitionKey"], entity["RowKey"])] = (dict(entity), self._etag())

    def create_entity(self, entity):
        from azure.core.exceptions import ResourceExistsError

        key = (entity["PartitionKey"], entity["RowKey"])
        if key in self.rows:
            raise ResourceExistsError("exists")
        self.rows[key] = (dict(entity), self._etag())

    def delete_entity(self, partition_key, row_key, etag=None, match_condition=None):
        from azure.core.exceptions import ResourceModifiedError

        key = (partition_key, row_key)
        if key not in self.rows:
            return  # the SDK swallows 404 here
        if etag is not None and self.rows[key][1] != etag:
            raise ResourceModifiedError("etag mismatch")
        del self.rows[key]

    def submit_transaction(self, operations):
        from azure.data.tables import TableTransactionError

        for operation, entity, options in operations:
            assert operation == "delete", f"unexpected transaction operation {operation!r}"
            key = (entity["PartitionKey"], entity["RowKey"])
            if key not in self.rows:
                raise TableTransactionError(message="0:The specified resource does not exist.")
            if options.get("etag") is not None and self.rows[key][1] != options["etag"]:
                raise TableTransactionError(message="0:The update condition specified was not satisfied.")
            del self.rows[key]
        return []

    def query_entities(self, query_filter, parameters=None, select=None):
        parameters = parameters or {}
        if query_filter == "PartitionKey eq @pk":
            keep = lambda data: data["PartitionKey"] == parameters["pk"]  # noqa: E731
        elif query_filter == "ts ge @since":
            keep = lambda data: str(data.get("ts", "")) >= parameters["since"]  # noqa: E731
        else:
            raise AssertionError(f"unexpected filter {query_filter!r}")
        return [_Entity(data, etag) for data, etag in self.rows.values() if keep(data)]

    def list_entities(self):
        return [_Entity(data, etag) for data, etag in self.rows.values()]


class FakeTableService:
    def __init__(self) -> None:
        self.tables: dict[str, FakeTableClient] = {}

    def create_table_if_not_exists(self, name):
        self.tables.setdefault(name, FakeTableClient())

    def get_table_client(self, name):
        return self.tables[name]


# ── the web, as the wardrobe run's fetcher sees it ──────────────────
def html(body: str = "<html></html>") -> RawResponse:
    return RawResponse(200, {"content-type": "text/html; charset=utf-8"}, body.encode())


def json_body(data) -> RawResponse:
    import json

    return RawResponse(200, {"content-type": "application/json"}, json.dumps(data).encode())


class FakeWeb:
    """A transport serving canned responses by URL (404 otherwise), recording every request."""

    def __init__(self, routes: dict | None = None) -> None:
        self.routes: dict[str, RawResponse | Exception] = dict(routes or {})
        self.calls: list[tuple[str, tuple[str, ...], str]] = []

    async def get(self, url, addresses, headers, timeout, limit):
        self.calls.append((url, tuple(addresses), headers.get("User-Agent", "")))
        found = self.routes.get(url, RawResponse(404, {}, b""))
        if isinstance(found, Exception):
            raise found
        if len(found.body) > limit:
            from dataclasses import replace

            return replace(found, body=found.body[:limit], truncated=True)
        return found

    @property
    def urls(self) -> list[str]:
        return [url for url, _, _ in self.calls]


async def no_sleep(_seconds: float) -> None:
    return None
