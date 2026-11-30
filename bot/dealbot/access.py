"""Who may use the bot, and how people are invited.

**Closed by default.** With no admins configured nobody gets in. (elvScout is open until it is
restricted; a bot that holds sizes and purchases should not be.)

* **Admins** come from ``DEALBOT_ADMINS`` (chat ids or @handles) and are re-read on every
  message, so removing someone there takes effect at once. An admin @handle is pinned to the
  first chat id that uses it: a later owner of a released username never becomes admin.
* **Members** are stored by chat id, never by name.
* **Invites:**

  - ``/invite`` makes a one-time deep link ``t.me/<bot>?start=<code>``. The code carries 128
    random bits, only its SHA-256 is stored, it expires after 48 hours and it is consumed
    atomically, so a forwarded link works exactly once.
  - ``/invite @handle`` or ``/invite <chat id>`` leaves a claim ticket. It is converted to the
    person's chat id and consumed on their first message (elvScout's rule: a handle is a
    claim ticket, not an identity, because Telegram reassigns released usernames).
"""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from .repos import Member, Store
from .storage import parse_iso

INVITE_TTL = timedelta(hours=48)
_CODE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def digest(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Identity:
    chat_id: str
    username: str = ""  # normalised @handle without '@', "" when the person has none
    language: str = ""  # Telegram's language_code, e.g. "lv"


@dataclass(frozen=True)
class Admission:
    how: str  # admin | member | link | invite
    new: bool  # True when this message created the membership


class Access:
    def __init__(self, store: Store, admins: tuple[str, ...]) -> None:
        self.store = store
        self.admins = admins

    def _admin_handles(self) -> list[str]:
        return [a for a in self.admins if not a.lstrip("-").isdigit()]

    def is_admin(self, who: Identity) -> bool:
        if who.chat_id in self.admins:
            return True
        if who.username and who.username in self.admins:
            pinned = self.store.admin_claim(who.username)
            return pinned is None or pinned == who.chat_id
        return False

    def is_admin_id(self, chat_id: str) -> bool:
        if chat_id in self.admins:
            return True
        return any(self.store.admin_claim(handle) == chat_id for handle in self._admin_handles())

    def admit(self, who: Identity, start_code: str, now: datetime) -> Admission | None:
        """How this person gets in, or None for a stranger. Converts invites as it goes."""
        if self.is_admin(who):
            if self.store.member(who.chat_id) is not None:
                return Admission("admin", False)
            if who.username in self._admin_handles():
                self.store.claim_admin(who.username, who.chat_id)
            return Admission("admin", self.store.add_member(who.chat_id, via="admin", now=now))
        if self.store.member(who.chat_id) is not None:
            return Admission("member", False)
        if start_code:
            inviter = self.redeem(start_code, now)
            if inviter is not None:
                self.store.add_member(who.chat_id, via="link", by=inviter, now=now)
                return Admission("link", True)
        for target, via in ((who.chat_id, "id"), (who.username, "handle")):
            if not target:
                continue
            ticket = self.store.take_invite(target)
            if ticket is not None:
                self.store.add_member(who.chat_id, via=via, by=str(ticket.get("by") or ""), now=now)
                for other in (who.chat_id, who.username):
                    if other and other != target:
                        self.store.cancel_invite(other)
                return Admission("invite", True)
        return None

    # ── invites ─────────────────────────────────────────────────────
    def create_link_code(self, by: str, now: datetime) -> str:
        code = secrets.token_urlsafe(16)
        self.store.add_code(digest(code), by, now + INVITE_TTL)
        return code

    def redeem(self, code: str, now: datetime) -> str | None:
        """The inviter's chat id when ``code`` is a live one-time code, consuming it; else None."""
        if not _CODE.match(code or ""):
            return None
        data = self.store.take_code(digest(code))
        if data is None:
            return None
        expires = parse_iso(str(data.get("expires") or ""))
        if expires is None or expires <= now:
            return None
        return str(data.get("by") or "")

    def invite(self, target: str, by: str, now: datetime) -> str:
        """'added', or 'already' when the target is an admin, a member or already invited."""
        if target in self.admins or self.is_admin_id(target) or self.store.member(target):
            return "already"
        return "added" if self.store.add_invite(target, by, now) else "already"

    def revoke(self, target: str) -> str:
        """'admin' (refused), 'member' (removed, data deleted), 'invite' (cancelled) or 'missing'."""
        if target in self.admins or self.is_admin_id(target):
            return "admin"
        if self.store.member(target) is not None:
            self.store.remove_member(target)
            self.store.cancel_invite(target)
            self.store.forget(target)
            return "member"
        if self.store.cancel_invite(target):
            return "invite"
        return "missing"

    def members(self) -> list[Member]:
        return self.store.members()
