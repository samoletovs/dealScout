"""Unit tests for the inbox email parser (no live IMAP)."""

from __future__ import annotations

from dealscout import inbox
from dealscout.inbox import extract_parts, parse_list, scan_folders

RAW = (
    b"From: BOSS <news@hugoboss.com>\r\n"
    b"Subject: Summer Sale up to 50%\r\n"
    b'Content-Type: text/html; charset="utf-8"\r\n'
    b"\r\n"
    b"<html><body>Up to 50% off shirts</body></html>"
)


def test_extract_parts_reads_sender_subject_and_html():
    sender, subject, html = extract_parts(RAW)
    assert sender == "BOSS <news@hugoboss.com>"
    assert subject == "Summer Sale up to 50%"
    assert "50% off" in html


def test_health_reports_not_configured_without_credentials(monkeypatch):
    monkeypatch.delenv("DEALSCOUT_IMAP_USER", raising=False)
    monkeypatch.delenv("DEALSCOUT_IMAP_PASS", raising=False)
    assert inbox.health() == "not_configured"


# --- folders are found by what they are, not by Gmail's English names ------------------

GMAIL_LIST = [
    b'(\\HasNoChildren) "/" "INBOX"',
    b'(\\HasChildren \\Noselect) "/" "[Gmail]"',
    b'(\\All \\HasNoChildren) "/" "[Gmail]/All Mail"',
    b'(\\HasNoChildren \\Junk) "/" "[Gmail]/Spam"',
    b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"',
]
# Dovecot / Fastmail style: dot delimiter, unquoted names, no \All folder.
DOVECOT_LIST = [
    b'(\\HasNoChildren) "." INBOX',
    b'(\\HasNoChildren \\Archive) "." Archive',
    b'(\\HasNoChildren \\Junk) "." Junk',
    b'(\\HasNoChildren \\Sent) "." Sent',
]


def test_a_gmail_mailbox_is_still_scanned_through_all_mail_and_spam():
    assert scan_folders(parse_list(GMAIL_LIST)) == ["[Gmail]/All Mail", "[Gmail]/Spam"]


def test_a_mailbox_without_an_all_folder_is_scanned_through_inbox_archive_and_junk():
    assert scan_folders(parse_list(DOVECOT_LIST)) == ["INBOX", "Archive", "Junk"]


def test_a_localised_gmail_all_mail_folder_is_found_by_its_flag():
    listing = [b'(\\All \\HasNoChildren) "/" "[Gmail]/Alle Nachrichten"']

    assert scan_folders(parse_list(listing)) == ["[Gmail]/Alle Nachrichten"]


def test_folders_without_special_use_flags_are_found_by_their_usual_names():
    listing = [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren) "/" "Spam"', b'(\\HasNoChildren) "/" "Archive"']

    assert scan_folders(parse_list(listing)) == ["INBOX", "Archive", "Spam"]


def test_a_folder_name_sent_as_a_literal_is_read():
    listing = [(b'(\\HasNoChildren \\Junk) "/" {11}', b'Junk "mail"'), b""]

    assert scan_folders(parse_list(listing)) == ["INBOX", 'Junk "mail"']


def test_with_no_folder_list_inbox_is_still_read():
    assert scan_folders(parse_list([])) == ["INBOX"]


def _raw(sender: str, subject: str) -> bytes:
    return (
        f"From: {sender}\r\nSubject: {subject}\r\n"
        'Content-Type: text/html; charset="utf-8"\r\n\r\n<p>Up to 30% off</p>'
    ).encode()


class _FakeImap:
    """Just enough of an IMAP server for fetch_since: LIST, SELECT, SEARCH, FETCH."""

    def __init__(self, listing: list, folders: dict[str, list[bytes]]):
        self.listing = listing
        self.folders = folders
        self.selected: list[str] = []
        self.current = ""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def login(self, _user, _password):
        return "OK", [b"logged in"]

    def list(self):
        return "OK", self.listing

    def select(self, mailbox, readonly=False):
        name = mailbox[1:-1] if mailbox.startswith('"') else mailbox
        self.selected.append(name)
        if name not in self.folders:
            return "NO", [b"no such mailbox"]
        self.current = name
        return "OK", [str(len(self.folders[name])).encode()]

    def search(self, _charset, _criteria):
        return "OK", [b" ".join(str(i + 1).encode() for i in range(len(self.folders[self.current])))]

    def fetch(self, msg_id, _parts):
        return "OK", [(b"1 (BODY[] {0}", self.folders[self.current][int(msg_id) - 1])]


def test_fetch_since_reads_newsletters_filed_anywhere_on_a_server_that_is_not_gmail(monkeypatch):
    # The old code selected "[Gmail]/All Mail" and "[Gmail]/Spam" by name. Neither exists
    # here, so it read nothing and the subscription-health summary said "no newsletters".
    server = _FakeImap(
        DOVECOT_LIST,
        {
            "INBOX": [_raw("BOSS <news@hugoboss.com>", "Winter sale")],
            "Archive": [_raw("COS <news@cos.com>", "Members' pre-sale")],
            "Junk": [_raw("GANT <news@gant.com>", "Up to 50% off")],
        },
    )
    monkeypatch.setenv("DEALSCOUT_IMAP_USER", "newsletters@example.com")
    monkeypatch.setenv("DEALSCOUT_IMAP_PASS", "app-password")
    monkeypatch.setattr(inbox.imaplib, "IMAP4_SSL", lambda _host: server)

    found = inbox.fetch_since(7)

    assert sorted(sender for sender, _, _ in found) == [
        "BOSS <news@hugoboss.com>",
        "COS <news@cos.com>",
        "GANT <news@gant.com>",
    ]
    assert server.selected == ["INBOX", "Archive", "Junk"]
