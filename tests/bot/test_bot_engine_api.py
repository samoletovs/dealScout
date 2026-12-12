"""The engine API: bearer auth, card intake and the feedback read-back."""

from __future__ import annotations

import json

import pytest
from botfakes import run
from conftest import OWNER, WIFE
from dealbot.engine import MAX_BODY_BYTES, check_bearer, handle_cards, handle_feedback
from dealbot.profile import Profile
from dealbot.settings import Settings
from test_bot_cards import PAYLOAD

TOKEN = "e" * 40
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.mark.parametrize(
    ("configured", "header", "status"),
    [
        ("", f"Bearer {TOKEN}", 503),
        ("short-token", "Bearer short-token", 503),
        (TOKEN, "", 401),
        (TOKEN, f"Basic {TOKEN}", 401),
        (TOKEN, "Bearer " + "f" * 40, 401),
        (TOKEN, f"Bearer {TOKEN}", 0),
        (TOKEN, f"bearer {TOKEN}", 0),
    ],
)
def test_bearer_auth_fails_closed(configured, header, status):
    assert check_bearer(configured, header) == status


def _household(store):
    for chat_id in (OWNER, WIFE):
        store.add_member(chat_id, via="admin")
        store.save_profile(chat_id, Profile())


def test_cards_are_delivered_and_counted(store, telegram, settings, clock):
    _household(store)

    status, body = run(handle_cards(settings, store, telegram, AUTH, json.dumps(PAYLOAD).encode(), clock()))

    assert status == 200
    assert {k: body[k] for k in ("version", "accepted", "members", "sent", "failed")} == {
        "version": 1, "accepted": 2, "members": 2, "sent": 4, "failed": 0,
    }


@pytest.mark.parametrize(
    ("body", "status"),
    [(b"{not json", 400), (json.dumps({"version": 1}).encode(), 400), (b"x" * (MAX_BODY_BYTES + 1), 413)],
)
def test_bad_bodies_are_refused_without_delivering(store, telegram, settings, clock, body, status):
    _household(store)

    assert run(handle_cards(settings, store, telegram, AUTH, body, clock()))[0] == status
    assert telegram.messages == []


def test_cards_need_the_token_and_a_telegram_token(store, telegram, settings, clock):
    raw = json.dumps(PAYLOAD).encode()

    assert run(handle_cards(settings, store, telegram, {}, raw, clock()))[0] == 401
    no_bot = Settings(engine_token=TOKEN)
    assert run(handle_cards(no_bot, store, telegram, AUTH, raw, clock()))[0] == 503


def test_feedback_returns_current_engine_thumbs_only(store, settings, clock):
    store.add_ledger(OWNER, {"verdict": "down", "card_key": "k1", "origin": "engine", "url": "https://a/1",
                             "feed": "boots-junior"}, clock())
    clock.advance(minutes=1)
    store.add_ledger(OWNER, {"verdict": "up", "card_key": "k1", "origin": "engine", "url": "https://a/1",
                             "feed": "boots-junior"}, clock())
    store.add_ledger(WIFE, {"verdict": "down", "card_key": "k2", "origin": "engine", "url": "https://a/2"}, clock())
    store.add_ledger(WIFE, {"verdict": "bought", "card_key": "k3", "origin": "engine", "url": "https://a/3"}, clock())
    store.add_ledger(WIFE, {"verdict": "down", "card_key": "k4", "origin": "private", "url": "https://a/4"}, clock())

    status, body = handle_feedback(settings, store, AUTH, {}, clock())

    assert status == 200
    assert [(e["url"], e["verdict"]) for e in body["events"]] == [("https://a/1", "up"), ("https://a/2", "down")]
    assert set(body["events"][0]) == {"at", "url", "verdict", "feed"}
    assert OWNER not in json.dumps(body) and WIFE not in json.dumps(body)


def test_feedback_since_filters_and_rejects_nonsense(store, settings, clock):
    store.add_ledger(OWNER, {"verdict": "down", "card_key": "k", "origin": "engine", "url": "https://a/1"}, clock())

    later = handle_feedback(settings, store, AUTH, {"since": "2026-12-01T00:00:00Z"}, clock())
    assert later[1]["events"] == []
    assert handle_feedback(settings, store, AUTH, {"since": "yesterday"}, clock())[0] == 400
    assert handle_feedback(settings, store, {}, {}, clock())[0] == 401
