"""Read recent newsletters from the newsletter mailbox via IMAP.

Configure with env: DEALSCOUT_IMAP_HOST (default imap.gmail.com),
DEALSCOUT_IMAP_USER, DEALSCOUT_IMAP_PASS (an app password — never commit).
Read-only peek at UNSEEN messages. Returns [] if not configured, so local/CI
runs never fail.

Any IMAP server works. The archive and junk folders are found by their RFC 6154
special-use flags (``\\All``, ``\\Archive``, ``\\Junk``), falling back to their usual
names, rather than by Gmail's English paths: ``[Gmail]/All Mail`` does not exist on
Fastmail, Outlook or Dovecot, nor on a Gmail account in another language, so on any of
those the subscription-health scan would always have reported 0 newsletters. The message
parsing (`extract_parts`) and the folder choice (`parse_list`, `scan_folders`) are pure
and testable.
"""

from __future__ import annotations

import email
import imaplib
import logging
import os
import re
from dataclasses import dataclass
from datetime import date, timedelta
from email.header import decode_header, make_header
from email.message import Message

from .feedback import FEEDBACK_SUBJECT

logger = logging.getLogger(__name__)


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except (ValueError, LookupError):
        return value


def _html_body(msg: Message) -> str:
    """Best-effort HTML (falling back to plain text) body of a message."""
    if not msg.is_multipart():
        payload = msg.get_payload(decode=True)
        if payload:
            return payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
        return ""

    html = ""
    text = ""
    for part in msg.walk():
        if part.get_content_disposition() == "attachment":
            continue
        payload = part.get_payload(decode=True)
        if not payload:
            continue
        body = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        if part.get_content_type() == "text/html":
            html = html or body
        elif part.get_content_type() == "text/plain":
            text = text or body
    return html or text


def extract_parts(raw_email: bytes) -> tuple[str, str, str]:
    """Parse a raw RFC822 email into (sender, subject, html_body). Pure/testable."""
    msg = email.message_from_bytes(raw_email)
    return _decode(msg.get("From")), _decode(msg.get("Subject")), _html_body(msg)


def _credentials() -> tuple[str, str, str] | None:
    user = os.getenv("DEALSCOUT_IMAP_USER")
    password = os.getenv("DEALSCOUT_IMAP_PASS")
    if not user or not password:
        logger.warning("IMAP not configured (DEALSCOUT_IMAP_USER/PASS) — inbox unavailable")
        return None
    return user, password, os.getenv("DEALSCOUT_IMAP_HOST") or "imap.gmail.com"


@dataclass(frozen=True)
class Mailbox:
    """One folder from an IMAP LIST response."""

    name: str
    flags: frozenset[str]  # lower-case, e.g. {"\\all", "\\hasnochildren"}
    delimiter: str = "/"

    @property
    def leaf(self) -> str:
        """The last path segment: "Spam" for "[Gmail]/Spam"."""
        return self.name.rsplit(self.delimiter, 1)[-1] if self.delimiter else self.name


_LIST_LINE = re.compile(rb'^\((?P<flags>[^)]*)\)\s+(?P<delim>"(?:[^"\\]|\\.)*"|NIL)\s+(?P<name>.*)$', re.I)
_NOT_SELECTABLE = frozenset({"\\noselect", "\\nonexistent"})
_JUNK_NAMES = frozenset({"junk", "spam", "junk e-mail", "junk email", "bulk mail", "bulk"})
_ARCHIVE_NAMES = frozenset({"archive", "archives"})


def _unquote(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace").strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        text = re.sub(r'\\(["\\])', r"\1", text[1:-1])
    return text


def parse_list(response: list) -> list[Mailbox]:
    """Parse an IMAP LIST response, as ``imaplib`` returns it, into mailboxes. Pure.

    A name the server sends as a literal arrives as a ``(line, name)`` tuple.
    """
    boxes: list[Mailbox] = []
    for item in response or []:
        literal = None
        if isinstance(item, tuple):
            item, literal = item[0], item[1]
        if not isinstance(item, (bytes, bytearray)):
            continue
        match = _LIST_LINE.match(bytes(item).strip())
        if not match:
            continue
        if literal is not None:
            name = bytes(literal).decode("utf-8", errors="replace")
        else:
            name = _unquote(match.group("name"))
        delim = match.group("delim")
        boxes.append(
            Mailbox(
                name=name,
                flags=frozenset(f.lower() for f in match.group("flags").decode().split()),
                delimiter="" if delim.upper() == b"NIL" else _unquote(delim),
            )
        )
    return boxes


def scan_folders(mailboxes: list[Mailbox]) -> list[str]:
    """The folders that together hold every message of a period, each once. Pure.

    Gmail keeps every message in one ``\\All`` folder, of which INBOX is a view, so
    ``\\All`` plus ``\\Junk`` covers everything. A server without ``\\All`` files each
    message in exactly one folder, so it is INBOX, the archive and junk. A folder is found
    by its special-use flag and, failing that, by its usual name. With no LIST answer at
    all, INBOX alone is still read.
    """
    usable = [m for m in mailboxes if not (m.flags & _NOT_SELECTABLE)]

    def flagged(flag: str) -> str:
        return next((m.name for m in usable if flag in m.flags), "")

    def named(names: frozenset[str]) -> str:
        return next((m.name for m in usable if m.leaf.lower() in names), "")

    junk = flagged("\\junk") or named(_JUNK_NAMES)
    every = flagged("\\all")
    if every:
        folders = [every, junk]
    else:
        folders = ["INBOX", flagged("\\archive") or named(_ARCHIVE_NAMES), junk]
    return list(dict.fromkeys(f for f in folders if f))


def _quote_mailbox(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _list_mailboxes(imap: imaplib.IMAP4) -> list[Mailbox]:
    typ, data = imap.list()
    if typ != "OK":
        logger.info("mailbox LIST failed — reading INBOX only")
        return []
    return parse_list(data)


def _read(
    imap: imaplib.IMAP4, criteria: str, *, mark_seen: bool, limit: int, mailbox: str
) -> list[tuple[str, str, str]]:
    """Messages matching an IMAP search in one mailbox of an open session."""
    typ, _ = imap.select(_quote_mailbox(mailbox), readonly=not mark_seen)
    if typ != "OK":
        logger.info("mailbox %s unavailable", mailbox)
        return []
    typ, data = imap.search(None, criteria)
    if typ != "OK":
        return []
    ids = data[0].split()[-limit:]
    out: list[tuple[str, str, str]] = []
    for msg_id in ids:
        typ, msg_data = imap.fetch(msg_id, "(BODY.PEEK[])")
        if typ == "OK" and msg_data and msg_data[0]:
            out.append(extract_parts(msg_data[0][1]))
    if mark_seen and ids:
        imap.store(",".join(i.decode() for i in ids), "+FLAGS", "\\Seen")
    return out


def _fetch(criteria: str, *, mark_seen: bool, limit: int, mailbox: str = "INBOX") -> list[tuple[str, str, str]]:
    """Fetch messages matching an IMAP search in `mailbox`. Optionally mark \\Seen."""
    creds = _credentials()
    if creds is None:
        return []
    user, password, host = creds
    try:
        with imaplib.IMAP4_SSL(host) as imap:
            imap.login(user, password)
            return _read(imap, criteria, mark_seen=mark_seen, limit=limit, mailbox=mailbox)
    except (imaplib.IMAP4.error, OSError) as exc:
        logger.warning("inbox read failed (%s) — skipping", exc)
        return []


def fetch_recent(limit: int = 100) -> list[tuple[str, str, str]]:
    """Fetch UNSEEN newsletters for deal alerts, then mark them read so the same
    sale isn't re-alerted next run. Feedback replies are excluded (they are read
    separately by fetch_feedback). Returns [] if IMAP is not configured.
    """
    out = _fetch(f'(UNSEEN NOT SUBJECT "{FEEDBACK_SUBJECT}")', mark_seen=True, limit=limit)
    logger.info("fetched %d new newsletter(s) for deals", len(out))
    return out


def fetch_since(days: int = 7, limit: int = 300) -> list[tuple[str, str, str]]:
    """Fetch ALL newsletters from the last `days` days, read or unread, wherever they
    were filed (see :func:`scan_folders`), for the subscription-health summary. The
    archive catches archived mail; junk catches brands the provider quarantined. The
    account's own sent digests are filtered out.
    """
    creds = _credentials()
    if creds is None:
        return []
    user, password, host = creds
    since = (date.today() - timedelta(days=days)).strftime("%d-%b-%Y")
    criteria = f"(SINCE {since})"
    own = user.lower()
    combined: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()
    folders: list[str] = []
    try:
        with imaplib.IMAP4_SSL(host) as imap:
            imap.login(user, password)
            folders = scan_folders(_list_mailboxes(imap))
            for mailbox in folders:
                for parts in _read(imap, criteria, mark_seen=False, limit=limit, mailbox=mailbox):
                    if own and own in parts[0].lower():
                        continue  # skip our own sent digests
                    if FEEDBACK_SUBJECT.lower() in parts[1].lower():
                        continue  # feedback replies aren't newsletters
                    key = (parts[0], parts[1])
                    if key not in seen:
                        seen.add(key)
                        combined.append(parts)
    except (imaplib.IMAP4.error, OSError) as exc:
        logger.warning("inbox read failed (%s) — skipping", exc)
    logger.info(
        "scanned %d newsletter(s) in the last %d days (%s)",
        len(combined),
        days,
        ", ".join(folders) or "no folder",
    )
    return combined


def fetch_feedback(limit: int = 200) -> list[tuple[str, str, str]]:
    """Fetch 👍/👎 feedback replies (subject carries the feedback marker) from the
    INBOX. Not marked \\Seen — the mailbox is the ledger, re-tallied idempotently
    each run. Returns [] if IMAP is not configured.
    """
    out = _fetch(f'(SUBJECT "{FEEDBACK_SUBJECT}")', mark_seen=False, limit=limit)
    logger.info("fetched %d feedback reply(ies)", len(out))
    return out


def mailbox_counts() -> dict[str, int]:
    """Log total message counts per mailbox — a deliverability diagnostic that
    distinguishes 'nothing arrived' from 'mail is elsewhere'.
    """
    creds = _credentials()
    if creds is None:
        return {}
    user, password, host = creds
    counts: dict[str, int] = {}
    try:
        with imaplib.IMAP4_SSL(host) as imap:
            imap.login(user, password)
            folders = dict.fromkeys(["INBOX", *scan_folders(_list_mailboxes(imap))])
            for mailbox in folders:
                typ, data = imap.status(_quote_mailbox(mailbox), "(MESSAGES)")
                if typ == "OK" and data and data[0]:
                    match = re.search(rb"MESSAGES\s+(\d+)", data[0])
                    counts[mailbox] = int(match.group(1)) if match else 0
    except (imaplib.IMAP4.error, OSError) as exc:
        logger.warning("mailbox status failed (%s)", exc)
        return {}
    logger.info("mailbox totals: %s", counts)
    return counts


def health() -> str:
    """Return mailbox login health: 'ok', 'auth_failed', or 'not_configured'.

    A monitor must never silently pass while unable to connect, so this cleanly
    separates a broken login from a genuinely empty inbox.
    """
    creds = _credentials()
    if creds is None:
        return "not_configured"
    user, password, host = creds
    try:
        with imaplib.IMAP4_SSL(host) as imap:
            imap.login(user, password)
        return "ok"
    except (imaplib.IMAP4.error, OSError) as exc:
        logger.error("IMAP login failed — update the mailbox app password (DEALSCOUT_IMAP_PASS) (%s)", exc)
        return "auth_failed"
