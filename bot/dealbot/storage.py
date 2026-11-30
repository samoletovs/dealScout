"""Persistence: one small contract, two backends.

| Where | Backend | Why |
|---|---|---|
| tests, a laptop, ``manage.py poll`` | :class:`SqliteBackend` | stdlib, nothing to run |
| Azure | ``tablestorage.TableBackend`` | Flex Consumption persists no local disk |

Every row is ``(table, partition, row, ts, data)`` with ``data`` a JSON object. That is all the
bot needs, and keeping the contract this small is what lets one suite
(``tests/bot/test_bot_storage.py``) hold every backend to identical behaviour: a difference
between them would only ever show up in production, on the machine nobody watches.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

KEY = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
TABLE = re.compile(r"^[A-Za-z][A-Za-z0-9]{2,62}$")
# Azure Table Storage caps one string property at 32K UTF-16 characters. Profiles stay far
# below this because every list in them is capped; the guard turns a future slip into an
# error here rather than a 400 from the service.
MAX_DATA_CHARS = 30_000


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(moment: datetime) -> str:
    """UTC timestamp as sortable text: ``2026-11-30T09:28:40Z``."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def check_key(value: str) -> str:
    text = str(value)
    if not KEY.match(text):
        raise ValueError("storage key has unsupported characters")
    return text


def check_table(name: str) -> str:
    if not TABLE.match(name):
        raise ValueError("table names are 3-63 letters and digits, starting with a letter")
    return name


def encode(data: dict[str, Any]) -> str:
    text = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if len(text) > MAX_DATA_CHARS:
        raise ValueError("row data too large")
    return text


def decode(text: str | None) -> dict[str, Any]:
    try:
        data = json.loads(text or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


@dataclass(frozen=True)
class Row:
    pk: str
    rk: str
    ts: str
    data: dict[str, Any]


class Backend(Protocol):
    """The storage contract. ``ts`` defaults to now; ``since`` compares ``ts`` as text."""

    def get(self, table: str, pk: str, rk: str) -> dict[str, Any] | None: ...
    def put(self, table: str, pk: str, rk: str, data: dict[str, Any], ts: str | None = None) -> None: ...
    def insert(self, table: str, pk: str, rk: str, data: dict[str, Any], ts: str | None = None) -> bool: ...
    def take(self, table: str, pk: str, rk: str) -> dict[str, Any] | None: ...
    def delete(self, table: str, pk: str, rk: str) -> bool: ...
    def partition(self, table: str, pk: str) -> list[Row]: ...
    def scan(self, table: str, since: str | None = None) -> list[Row]: ...
    def drop_partition(self, table: str, pk: str) -> int: ...


_SCHEMA = """
CREATE TABLE IF NOT EXISTS rows (
    tbl  TEXT NOT NULL,
    pk   TEXT NOT NULL,
    rk   TEXT NOT NULL,
    ts   TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (tbl, pk, rk)
);
CREATE INDEX IF NOT EXISTS rows_ts ON rows (tbl, ts);
"""


class SqliteBackend:
    """SQLite implementation. ``:memory:`` keeps one connection; a file opens one per operation."""

    def __init__(self, path: str = ":memory:") -> None:
        self.path = path
        self._lock = threading.Lock()
        self._memory: sqlite3.Connection | None = None
        if path != ":memory:":
            Path(path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self.path == ":memory:":
            with self._lock:
                if self._memory is None:
                    self._memory = sqlite3.connect(":memory:", isolation_level=None,
                                                   check_same_thread=False)
                yield self._memory
            return
        conn = sqlite3.connect(self.path, isolation_level=None, timeout=30)
        try:
            yield conn
        finally:
            conn.close()

    def get(self, table: str, pk: str, rk: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT data FROM rows WHERE tbl = ? AND pk = ? AND rk = ?",
                (check_table(table), check_key(pk), check_key(rk)),
            ).fetchone()
        return decode(row[0]) if row else None

    def put(self, table: str, pk: str, rk: str, data: dict[str, Any], ts: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO rows (tbl, pk, rk, ts, data) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (tbl, pk, rk) DO UPDATE SET ts = excluded.ts, data = excluded.data",
                (check_table(table), check_key(pk), check_key(rk), ts or iso(utc_now()), encode(data)),
            )

    def insert(self, table: str, pk: str, rk: str, data: dict[str, Any], ts: str | None = None) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO rows (tbl, pk, rk, ts, data) VALUES (?, ?, ?, ?, ?)",
                (check_table(table), check_key(pk), check_key(rk), ts or iso(utc_now()), encode(data)),
            )
            return cursor.rowcount == 1

    def take(self, table: str, pk: str, rk: str) -> dict[str, Any] | None:
        """Read and delete in one transaction, so two callers can never both consume a row."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT data FROM rows WHERE tbl = ? AND pk = ? AND rk = ?",
                    (check_table(table), check_key(pk), check_key(rk)),
                ).fetchone()
                if row:
                    conn.execute(
                        "DELETE FROM rows WHERE tbl = ? AND pk = ? AND rk = ?", (table, pk, rk)
                    )
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        return decode(row[0]) if row else None

    def delete(self, table: str, pk: str, rk: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM rows WHERE tbl = ? AND pk = ? AND rk = ?",
                (check_table(table), check_key(pk), check_key(rk)),
            )
            return cursor.rowcount == 1

    def partition(self, table: str, pk: str) -> list[Row]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT pk, rk, ts, data FROM rows WHERE tbl = ? AND pk = ? ORDER BY rk",
                (check_table(table), check_key(pk)),
            ).fetchall()
        return [Row(r[0], r[1], r[2], decode(r[3])) for r in rows]

    def scan(self, table: str, since: str | None = None) -> list[Row]:
        query = "SELECT pk, rk, ts, data FROM rows WHERE tbl = ?"
        params: list[str] = [check_table(table)]
        if since:
            query += " AND ts >= ?"
            params.append(since)
        with self._connect() as conn:
            rows = conn.execute(query + " ORDER BY pk, rk", params).fetchall()
        return [Row(r[0], r[1], r[2], decode(r[3])) for r in rows]

    def drop_partition(self, table: str, pk: str) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM rows WHERE tbl = ? AND pk = ?", (check_table(table), check_key(pk))
            )
            return cursor.rowcount
