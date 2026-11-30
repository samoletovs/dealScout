"""Cards: the engine payload, how a card reads, and fan-out to the household."""

from __future__ import annotations

import copy
import json

import pytest
from botfakes import run
from conftest import OWNER, WIFE
from dealbot.cards import (
    BatchError,
    Card,
    CardSender,
    card_keyboard,
    parse_batch,
    render_card,
)
from dealbot.profile import Profile

PAYLOAD = {
    "version": 1,
    "feed": "boots-junior",
    "feed_label": "Football boots — Elite, EU 37/37.5, under €100",
    "kind": "hunt",
    "summary": "2 new or changed",
    "cards": [
        {
            "url": "https://shop.example.com/predator-elite",
            "title": "adidas Predator Elite FG",
            "price": 55.0,
            "currency": "EUR",
            "was": 130.0,
            "band": "must-buy",
            "change": "new",
            "shop": "Pro:Direct (IE)",
            "landed": 62.0,
            "sizes": ["37.33"],
            "size_confirmed": True,
            "notes": ["adult flagship · 2025", "cheapest seen in 45 days"],
        },
        {
            "url": "https://shop.example.com/mercurial",
            "title": "Nike Mercurial Superfly 10 Elite FG",
            "price": 89.99,
            "change": "price-drop",
            "previous_price": 110.0,
        },
    ],
}


def _batch(**changes):
    payload = copy.deepcopy(PAYLOAD)
    payload.update(changes)
    return parse_batch(payload)


def _members(store, *chat_ids, **profile):
    for chat_id in chat_ids:
        store.add_member(chat_id, via="admin")
        store.save_profile(chat_id, Profile(**profile))


# ── validation ──────────────────────────────────────────────────────
def test_a_valid_payload_parses():
    batch = parse_batch(PAYLOAD)

    assert (batch.feed, batch.kind, len(batch.cards)) == ("boots-junior", "hunt", 2)
    assert batch.cards[1].currency == "EUR" and batch.cards[1].size_confirmed is False


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"version": 2}, "version"),
        ({"feed": "Boots Junior!"}, "feed"),
        ({"kind": "private"}, "kind"),
        ({"cards": []}, "cards"),
        ({"cards": [PAYLOAD["cards"][1]] * 26}, "cards"),
        ({"cards": [{**PAYLOAD["cards"][1], "url": "javascript:alert(1)"}]}, "cards[0].url"),
        ({"cards": [{**PAYLOAD["cards"][1], "price": True}]}, "cards[0].price"),
        ({"cards": [{**PAYLOAD["cards"][1], "price": float("nan")}]}, "cards[0].price"),
        ({"cards": [{**PAYLOAD["cards"][1], "band": "steal"}]}, "cards[0].band"),
        ({"cards": [{**PAYLOAD["cards"][1], "notes": ["x"] * 7}]}, "cards[0].notes"),
    ],
)
def test_invalid_payloads_name_the_field_without_echoing_it(change, field):
    payload = {**copy.deepcopy(PAYLOAD), **change}

    with pytest.raises(BatchError) as refused:
        parse_batch(json.loads(json.dumps(payload, allow_nan=True)))

    assert str(refused.value).startswith(field)
    assert "javascript" not in str(refused.value) and "steal" not in str(refused.value)


# ── wording ─────────────────────────────────────────────────────────
def test_the_shops_was_price_is_shown_only_as_its_claim_with_no_derived_percentage():
    rendered = render_card(parse_batch(PAYLOAD).cards[0], "en")

    assert 'shop\'s "was" €130 (its claim)' in rendered
    assert "%" not in rendered


def test_a_card_carries_the_engines_notes_verbatim_and_reads_adidas_thirds():
    rendered = render_card(parse_batch(PAYLOAD).cards[0], "en")

    assert "• adult flagship · 2025" in rendered and "• cheapest seen in 45 days" in rendered
    assert "🚚 €62 with delivery · Pro:Direct (IE)" in rendered
    assert "📏 EU 37⅓ in stock" in rendered
    assert rendered.endswith("https://shop.example.com/predator-elite")


def test_an_unconfirmed_size_says_so_and_a_price_drop_shows_the_old_price():
    rendered = render_card(parse_batch(PAYLOAD).cards[1], "en")

    assert "❔ size not stated" in rendered
    assert "📉 €110 last time" in rendered and "💶 €89.99" in rendered


@pytest.mark.parametrize(("language", "label"), [("lv", "✅ Nopirkts"), ("ru", "✅ Куплено")])
def test_buttons_and_labels_follow_the_members_language(language, label):
    card = parse_batch(PAYLOAD).cards[0]
    keyboard = card_keyboard(card.key, language, chosen="bought")

    assert keyboard["inline_keyboard"][0][2]["text"] == f"✓ {label}"
    assert all(len(b["callback_data"].encode()) <= 64 for b in keyboard["inline_keyboard"][0])
    assert "(its claim)" not in render_card(card, language)


# ── fan-out ─────────────────────────────────────────────────────────
def _sender(store, telegram, clock):
    return CardSender(store, telegram, now=clock)


def test_every_member_gets_one_header_and_the_cards(store, telegram, clock):
    _members(store, OWNER, WIFE)

    report = run(_sender(store, telegram, clock).deliver(parse_batch(PAYLOAD)))

    assert (report.members, report.recipients, report.sent, report.failed) == (2, 2, 4, 0)
    assert len(telegram.texts(OWNER)) == 3 and "Football boots" in telegram.texts(OWNER)[0]
    assert telegram.messages[1]["preview_url"] == "https://shop.example.com/predator-elite"


def test_paused_and_muted_members_are_skipped_without_counting_as_failures(store, telegram, clock):
    _members(store, OWNER)
    store.add_member(WIFE, via="link")
    store.save_profile(WIFE, Profile(muted=["boots-junior"]))
    store.add_member("1003", via="link")
    store.save_profile("1003", Profile(paused=True))

    report = run(_sender(store, telegram, clock).deliver(parse_batch(PAYLOAD)))

    assert (report.members, report.recipients, report.muted, report.paused, report.failed) == (3, 1, 1, 1, 0)
    assert telegram.texts(WIFE) == [] and telegram.texts("1003") == []


def test_the_same_card_at_the_same_price_is_not_repeated_within_the_window(store, telegram, clock):
    _members(store, OWNER)
    sender = _sender(store, telegram, clock)
    run(sender.deliver(parse_batch(PAYLOAD)))

    clock.advance(days=3)
    again = run(sender.deliver(parse_batch(PAYLOAD)))
    clock.advance(days=12)
    later = run(sender.deliver(parse_batch(PAYLOAD)))

    assert (again.sent, again.duplicates) == (0, 2)
    assert (later.sent, later.duplicates) == (2, 0)


def test_a_new_price_or_back_in_stock_is_news_again(store, telegram, clock):
    _members(store, OWNER)
    sender = _sender(store, telegram, clock)
    run(sender.deliver(parse_batch(PAYLOAD)))
    cheaper = copy.deepcopy(PAYLOAD)
    cheaper["cards"][0]["price"] = 49.0
    cheaper["cards"][1]["change"] = "back-in-stock"

    report = run(sender.deliver(parse_batch(cheaper)))

    assert report.sent == 2
    assert "already in this chat" not in telegram.texts(OWNER)[-3]


def test_a_household_thumbs_down_or_purchase_stops_the_card_for_everyone(store, telegram, clock):
    _members(store, OWNER, WIFE)
    batch = parse_batch(PAYLOAD)
    store.add_ledger(WIFE, {"verdict": "down", "card_key": batch.cards[0].key}, clock())
    store.add_ledger(OWNER, {"verdict": "bought", "card_key": batch.cards[1].key}, clock())

    report = run(_sender(store, telegram, clock).deliver(batch))

    assert (report.sent, report.suppressed) == (0, 4)
    assert telegram.messages == []


def test_a_blocked_bot_counts_every_remaining_card_as_failed(store, telegram, clock):
    _members(store, OWNER, WIFE)
    telegram.fail_for = {WIFE}
    telegram.fail_status = 403

    report = run(_sender(store, telegram, clock).deliver(parse_batch(PAYLOAD)))

    assert (report.sent, report.failed) == (2, 2)
    assert store.cards(WIFE) == {}, "an unsent card must stay unsent so it is retried"


def test_private_cards_go_to_one_member_only(store, telegram, clock):
    _members(store, OWNER, WIFE)
    batch = parse_batch({**PAYLOAD, "kind": "private", "feed": "wardrobe"}, kinds=("private",))

    report = run(_sender(store, telegram, clock).deliver(batch, recipients=[WIFE], origin="private"))

    assert (report.members, report.sent) == (1, 2)
    assert telegram.texts(OWNER) == []
    assert all(row["origin"] == "private" for row in store.cards(WIFE).values())


def test_recipients_outside_the_household_are_ignored(store, telegram, clock):
    _members(store, OWNER)

    report = run(_sender(store, telegram, clock).deliver(parse_batch(PAYLOAD), recipients=["9999"]))

    assert (report.members, report.sent) == (0, 0)


def test_a_resent_card_keeps_its_rating(store, telegram, clock):
    _members(store, OWNER)
    sender = _sender(store, telegram, clock)
    batch = parse_batch(PAYLOAD)
    run(sender.deliver(batch))
    store.set_card_verdict(OWNER, batch.cards[0].key, "up")
    cheaper = copy.deepcopy(PAYLOAD)
    cheaper["cards"][0]["price"] = 45.0

    run(sender.deliver(parse_batch(cheaper)))

    assert store.card(OWNER, batch.cards[0].key)["verdict"] == "up"
    assert store.card(OWNER, batch.cards[0].key)["price"] == 45.0


def test_card_keys_ignore_tracking_parameters():
    plain = Card(url="https://shop.example.com/boot?colour=red", title="x", price=1.0)
    tracked = Card(url="https://SHOP.example.com/boot?colour=red&utm_source=mail&gclid=1", title="x", price=1.0)

    assert plain.key == tracked.key


def test_a_shortlist_always_reports_even_when_everything_is_already_in_the_chat(store, telegram, clock):
    _members(store, OWNER)
    sender = _sender(store, telegram, clock)
    shortlist = _batch(kind="shortlist", feed="boots-junior-shortlist", summary="2 in your size, 0 to check")
    run(sender.deliver(shortlist))

    clock.advance(days=1)
    repeat = run(sender.deliver(shortlist))

    assert (repeat.sent, repeat.duplicates, repeat.failed) == (0, 2, 0)
    assert telegram.last(OWNER).splitlines()[1:] == [
        "2 in your size, 0 to check", "2 already in this chat at the same price — not repeated.",
    ]


def test_an_empty_shortlist_is_a_header_and_a_failed_header_is_a_failure(store, telegram, clock):
    _members(store, OWNER)
    empty = _batch(kind="shortlist", feed="boots-junior-shortlist", summary="0 in your size, 0 to check", cards=[])

    report = run(_sender(store, telegram, clock).deliver(empty))
    telegram.fail_for = {OWNER}
    failed = run(_sender(store, telegram, clock).deliver(empty))

    assert (report.sent, report.failed) == (0, 0)
    assert "0 in your size, 0 to check" in telegram.last(OWNER)
    assert failed.failed == 1
    with pytest.raises(BatchError):
        _batch(cards=[])
