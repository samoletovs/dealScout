"""Typed access to the bot's tables: the only module that knows table names and row shapes.

| Table | Partition | Row | Holds |
|---|---|---|---|
| ``dealbotaccess`` | ``members`` | chat id | who may use the bot, how they joined |
| | ``invites`` | handle or id | pending invites (claim tickets) |
| | ``codes`` | sha256(code) | one-time invite links |
| | ``adminclaims`` | handle | which chat id an admin @handle was pinned to |
| | ``feeds`` | feed id | engine feeds seen, so members can mute them |
| ``dealbotprofiles`` | chat id | ``profile`` | brands, avoid list, sizes, needs, pages |
| ``dealbotcards`` | chat id | card key | cards sent: dedupe, ``/why``, tap lookup |
| ``dealbotledger`` | chat id | time-random | every 👍 / 👎 / ✅ tap |
| ``dealbotpages`` | chat id | page key | each watched page's last read: ok or why not, reported? |
| ``dealbotprices`` | chat id | garment key | private price memory: one price a day per garment |

Everything about a member sits in partitions keyed by their chat id, so ``/forget`` is a
partition drop per table in :func:`member_tables`. The wardrobe's price memory lives here
and never on the public ``price-history`` branch.
"""

from __future__ import annotations

import itertools
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .profile import Profile
from .settings import BOT_DIR, Settings
from .storage import Backend, Row, SqliteBackend, iso, parse_iso, utc_now

ACCESS = "dealbotaccess"
PROFILES = "dealbotprofiles"
CARDS = "dealbotcards"
LEDGER = "dealbotledger"
PAGES = "dealbotpages"
PRICES = "dealbotprices"

MEMBERS = "members"
INVITES = "invites"
CODES = "codes"
ADMIN_CLAIMS = "adminclaims"
FEEDS = "feeds"

UP, DOWN, BOUGHT = "up", "down", "bought"
VERDICTS = (UP, DOWN, BOUGHT)
# Ledger row keys sort by time; taps within one microsecond fall back to this sequence, so
# "the latest tap wins" never depends on a random suffix.
_SEQUENCE = itertools.count()

# Tables partitioned by a member's chat id. /forget and /revoke drop the member's partition in
# each. A further table registers itself with register_member_table() and is covered too.
_MEMBER_TABLES: list[str] = [PROFILES, CARDS, LEDGER, PAGES, PRICES]


def register_member_table(name: str) -> None:
    if name not in _MEMBER_TABLES:
        _MEMBER_TABLES.append(name)


def member_tables() -> tuple[str, ...]:
    return tuple(_MEMBER_TABLES)


@dataclass(frozen=True)
class Member:
    chat_id: str
    via: str  # admin | link | handle | id
    by: str = ""
    joined: str = ""


class Store:
    """Repositories over one backend. Every method is small and does exactly one thing."""

    def __init__(self, backend: Backend) -> None:
        self.backend = backend

    # ── members ─────────────────────────────────────────────────────
    def member(self, chat_id: str) -> Member | None:
        data = self.backend.get(ACCESS, MEMBERS, chat_id)
        return self._member(chat_id, data) if data is not None else None

    @staticmethod
    def _member(chat_id: str, data: dict[str, Any]) -> Member:
        return Member(chat_id, str(data.get("via") or ""), str(data.get("by") or ""),
                      str(data.get("joined") or ""))

    def add_member(self, chat_id: str, via: str, by: str = "", now: datetime | None = None) -> bool:
        """True when this created the membership, False when it already existed."""
        return self.backend.insert(
            ACCESS, MEMBERS, chat_id, {"via": via, "by": by, "joined": iso(now or utc_now())}
        )

    def members(self) -> list[Member]:
        return [self._member(row.rk, row.data) for row in self.backend.partition(ACCESS, MEMBERS)]

    def remove_member(self, chat_id: str) -> bool:
        return self.backend.delete(ACCESS, MEMBERS, chat_id)

    # ── invites (claim tickets) ─────────────────────────────────────
    def invites(self) -> dict[str, dict[str, Any]]:
        return {row.rk: row.data for row in self.backend.partition(ACCESS, INVITES)}

    def add_invite(self, target: str, by: str, now: datetime | None = None) -> bool:
        return self.backend.insert(ACCESS, INVITES, target, {"by": by, "at": iso(now or utc_now())})

    def take_invite(self, target: str) -> dict[str, Any] | None:
        return self.backend.take(ACCESS, INVITES, target)

    def cancel_invite(self, target: str) -> bool:
        return self.backend.delete(ACCESS, INVITES, target)

    # ── one-time invite links ───────────────────────────────────────
    def add_code(self, digest: str, by: str, expires: datetime) -> None:
        self.backend.put(ACCESS, CODES, digest, {"by": by, "expires": iso(expires)})

    def take_code(self, digest: str) -> dict[str, Any] | None:
        return self.backend.take(ACCESS, CODES, digest)

    def drop_codes(self, now: datetime) -> int:
        """Cancel every invite link; returns how many were still usable."""
        live = 0
        for row in self.backend.partition(ACCESS, CODES):
            expires = parse_iso(str(row.data.get("expires") or ""))
            live += bool(expires and expires > now)
            self.backend.delete(ACCESS, CODES, row.rk)
        return live

    def active_codes(self, now: datetime) -> int:
        """Unexpired invite links; expired ones are deleted on the way."""
        count = 0
        for row in self.backend.partition(ACCESS, CODES):
            expires = parse_iso(str(row.data.get("expires") or ""))
            if expires and expires > now:
                count += 1
            else:
                self.backend.delete(ACCESS, CODES, row.rk)
        return count

    # ── admin @handle pinning ───────────────────────────────────────
    def admin_claim(self, handle: str) -> str | None:
        data = self.backend.get(ACCESS, ADMIN_CLAIMS, handle)
        return str(data.get("chat_id")) if data else None

    def claim_admin(self, handle: str, chat_id: str) -> bool:
        return self.backend.insert(ACCESS, ADMIN_CLAIMS, handle, {"chat_id": chat_id})

    # ── feeds ───────────────────────────────────────────────────────
    def note_feed(self, feed: str, label: str, now: datetime | None = None) -> None:
        self.backend.put(ACCESS, FEEDS, feed, {"label": label[:120], "last": iso(now or utc_now())})

    def feeds(self) -> dict[str, dict[str, Any]]:
        return {row.rk: row.data for row in self.backend.partition(ACCESS, FEEDS)}

    # ── profiles ────────────────────────────────────────────────────
    def profile(self, chat_id: str) -> Profile | None:
        data = self.backend.get(PROFILES, chat_id, "profile")
        return Profile.from_dict(data) if data is not None else None

    def save_profile(self, chat_id: str, profile: Profile, now: datetime | None = None) -> None:
        stamp = iso(now or utc_now())
        profile.updated = stamp
        if not profile.created:
            profile.created = stamp
        self.backend.put(PROFILES, chat_id, "profile", profile.to_dict(), ts=stamp)

    def profiles(self) -> list[tuple[str, Profile]]:
        """Every member's profile — what the wardrobe run reads its pages, sizes and brands from."""
        return [
            (row.pk, Profile.from_dict(row.data))
            for row in self.backend.scan(PROFILES)
            if row.rk == "profile"
        ]

    # ── sent cards ──────────────────────────────────────────────────
    def cards(self, chat_id: str) -> dict[str, dict[str, Any]]:
        return {row.rk: row.data for row in self.backend.partition(CARDS, chat_id)}

    def card(self, chat_id: str, key: str) -> dict[str, Any] | None:
        return self.backend.get(CARDS, chat_id, key)

    def record_card(self, chat_id: str, key: str, data: dict[str, Any], now: datetime) -> None:
        self.backend.put(CARDS, chat_id, key, data, ts=iso(now))

    def set_card_verdict(self, chat_id: str, key: str, verdict: str) -> None:
        data = self.card(chat_id, key)
        if data is not None:
            data["verdict"] = verdict
            self.backend.put(CARDS, chat_id, key, data)

    def latest_card(self, chat_id: str) -> dict[str, Any] | None:
        rows = self.cards(chat_id).values()
        return max(rows, key=lambda d: str(d.get("sent_at") or ""), default=None)

    def prune_cards(self, chat_id: str, cards: dict[str, dict[str, Any]], now: datetime,
                    days: int = 90) -> int:
        """Forget unrated cards older than ``days``; rated ones stay for the ledger's context."""
        cutoff = iso(now - timedelta(days=days))
        stale = [
            key for key, data in cards.items()
            if not data.get("verdict") and str(data.get("sent_at") or "") < cutoff
        ]
        for key in stale:
            self.backend.delete(CARDS, chat_id, key)
        return len(stale)

    # ── ledger ──────────────────────────────────────────────────────
    def add_ledger(self, chat_id: str, entry: dict[str, Any], now: datetime) -> str:
        row_key = f"{now.strftime('%Y%m%dT%H%M%S%fZ')}-{next(_SEQUENCE):012d}-{secrets.token_hex(3)}"
        self.backend.put(LEDGER, chat_id, row_key, {**entry, "at": iso(now)}, ts=iso(now))
        return row_key

    def current_verdicts(self) -> dict[tuple[str, str], dict[str, Any]]:
        """Each member's latest tap per card: ``(chat id, card key) → ledger entry``."""
        latest: dict[tuple[str, str], Row] = {}
        for row in self.backend.scan(LEDGER):
            key = (row.pk, str(row.data.get("card_key") or ""))
            if key[1] and (key not in latest or row.rk > latest[key].rk):
                latest[key] = row
        return {key: row.data for key, row in latest.items()}

    # ── wardrobe: watched-page state and private price memory ───────
    def page_states(self, chat_id: str) -> dict[str, dict[str, Any]]:
        return {row.rk: row.data for row in self.backend.partition(PAGES, chat_id)}

    def save_page_state(self, chat_id: str, key: str, data: dict[str, Any], now: datetime) -> None:
        self.backend.put(PAGES, chat_id, key, data, ts=iso(now))

    def drop_page_state(self, chat_id: str, key: str) -> None:
        self.backend.delete(PAGES, chat_id, key)

    def prices(self, chat_id: str) -> dict[str, dict[str, Any]]:
        return {row.rk: row.data for row in self.backend.partition(PRICES, chat_id)}

    def save_price(self, chat_id: str, key: str, data: dict[str, Any], now: datetime) -> None:
        self.backend.put(PRICES, chat_id, key, data, ts=iso(now))

    def drop_price(self, chat_id: str, key: str) -> None:
        self.backend.delete(PRICES, chat_id, key)

    # ── privacy ─────────────────────────────────────────────────────
    def forget(self, chat_id: str) -> int:
        """Delete everything stored about one member (membership is separate; see revoke)."""
        return sum(self.backend.drop_partition(table, chat_id) for table in member_tables())


def open_store(settings: Settings, environ: dict[str, str] | None = None) -> Store:
    """Table Storage when configured; SQLite on a laptop; refuse on Azure without durable state."""
    import os

    env = os.environ if environ is None else environ
    if settings.table_url or settings.table_connection:
        from .tablestorage import TableBackend

        return Store(TableBackend(
            account_url=settings.table_url,
            connection_string="" if settings.table_url else settings.table_connection,
            prefix=settings.table_prefix,
        ))
    if env.get("WEBSITE_INSTANCE_ID"):
        # A serverless instance has no durable disk: SQLite there would forget every profile on
        # the next recycle while looking healthy. Refusing is the honest failure.
        raise RuntimeError("DEALBOT_TABLE_URL is not set; refusing non-durable storage on Azure")
    path = settings.db_path or str(Path(BOT_DIR) / "data" / "dealbot.sqlite")
    return Store(SqliteBackend(path))
