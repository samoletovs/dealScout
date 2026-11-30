"""Whole conversations with the bot: profile edits, taps, /why, /bought, mute and /forget."""

from __future__ import annotations

import copy

from botfakes import resolver_for, run, tap, text
from conftest import OWNER, WIFE
from dealbot.bot import Bot
from dealbot.cards import CardSender, parse_batch
from test_bot_cards import PAYLOAD


def _household(bot):
    run(bot.handle_update(text(OWNER, "/start")))
    run(bot.handle_update(text(OWNER, f"/invite {WIFE}")))
    run(bot.handle_update(text(WIFE, "/start", language="lv")))


def _deliver(bot, payload=PAYLOAD):
    return run(CardSender(bot.store, bot.telegram, now=bot._now).deliver(parse_batch(payload)))


def _card_message(telegram, chat_id, title="adidas Predator Elite FG"):
    return next(m for m in telegram.messages if m["chat_id"] == chat_id and title in m["text"])


def test_each_member_edits_only_their_own_profile(bot, store, telegram):
    _household(bot)

    run(bot.handle_update(text(OWNER, "add Sunspel, Asket")))
    run(bot.handle_update(text(WIFE, "pievieno COS, Arket")))
    run(bot.handle_update(text(WIFE, "kleitas izmērs 38")))

    assert store.profile(OWNER).brands == ["Sunspel", "Asket"]
    assert store.profile(WIFE).brands == ["COS", "Arket"]
    assert store.profile(OWNER).sizes == {} and store.profile(WIFE).sizes == {"dress": "38"}


def test_replies_state_exactly_what_changed(bot, telegram):
    _household(bot)
    run(bot.handle_update(text(OWNER, "avoid Zara")))

    run(bot.handle_update(text(OWNER, "add Sunspel, zara, sunspel, https://x.example.com")))

    # The edit report comes first; any known sale-page offer follows after a blank line.
    assert telegram.last(OWNER).split("\n\n")[0].splitlines() == [
        "❤️ Added to favourites: Sunspel",
        "↔️ Moved from avoid to favourites: zara",
        "ℹ️ Already in favourites: Sunspel",
        "⚠️ Not saved (list full, or not a brand name): https://x.example.com",
    ]


def test_sizes_set_repeat_and_clear(bot, store, telegram):
    _household(bot)

    run(bot.handle_update(text(OWNER, "shoe size 42")))
    run(bot.handle_update(text(OWNER, "shoe size 42")))
    assert telegram.last(OWNER) == "📏 Shoes is already 42."
    run(bot.handle_update(text(OWNER, "shoe size 43")))
    assert telegram.last(OWNER) == "📏 Shoes: 43 (was 42)"
    run(bot.handle_update(text(OWNER, "remove shoe size")))
    assert store.profile(OWNER).sizes == {}


def test_a_size_without_a_category_lists_the_categories_including_dresses(bot, telegram):
    _household(bot)

    run(bot.handle_update(text(WIFE, "izmērs 38")))

    assert "Kleitas" in telegram.last(WIFE) and "Svārki" in telegram.last(WIFE)


def test_needs_are_listed_and_removed_by_number(bot, store, telegram):
    _household(bot)

    run(bot.handle_update(text(WIFE, "vajag vilnas džemperi, izmērs M, līdz 80 €, līdz 15.12.")))
    assert telegram.last(WIFE) == (
        "📝 Pievienoju vajadzību 1: vilnas džemperi · izmērs M · līdz €80 · termiņš 15.12.2026"
    )
    run(bot.handle_update(text(WIFE, "izsvītro 1")))

    assert store.profile(WIFE).needs == []
    assert telegram.last(WIFE) == "✔️ Izsvītroju 1: vilnas džemperi"


def test_a_watched_page_must_be_public(store, telegram, settings, clock):
    resolve = resolver_for({"www.cos.com": ["93.184.215.14"], "evil.example.com": ["10.0.0.4"]})
    bot = Bot(store, telegram, settings, now=clock, resolver=resolve)
    _household(bot)

    run(bot.handle_update(text(OWNER, "watch https://www.cos.com/en_eur/men/sale COS sale")))
    run(bot.handle_update(text(OWNER, "watch https://evil.example.com/")))
    run(bot.handle_update(text(OWNER, "watch http://169.254.169.254/latest")))

    assert [p.url for p in store.profile(OWNER).pages] == ["https://www.cos.com/en_eur/men/sale"]
    assert store.profile(OWNER).pages[0].note == "COS sale"
    assert telegram.texts(OWNER)[-1] == "🔗 I can't watch that link: only public websites."
    assert telegram.texts(OWNER)[-2] == "🔗 I can't watch that link: only public websites."


def test_pause_resume_and_language(bot, store, telegram):
    _household(bot)

    run(bot.handle_update(text(OWNER, "pause")))
    assert store.profile(OWNER).paused is True
    run(bot.handle_update(text(OWNER, "по-русски")))
    assert telegram.last(OWNER) == "🌐 Теперь отвечаю по-русски."
    run(bot.handle_update(text(OWNER, "продолжай")))
    assert store.profile(OWNER).paused is False
    assert telegram.last(OWNER) == "▶️ Продолжаю. Карточки снова будут приходить."


def test_taps_go_into_the_ledger_and_the_latest_one_wins(bot, store, telegram):
    _household(bot)
    _deliver(bot)
    card = _card_message(telegram, OWNER)
    key = card["reply_markup"]["inline_keyboard"][0][0]["callback_data"].split(":")[2]

    run(bot.handle_update(tap(OWNER, f"c:d:{key}", message_id=card["message_id"])))
    run(bot.handle_update(tap(OWNER, f"c:u:{key}", message_id=card["message_id"])))

    assert store.current_verdicts()[(OWNER, key)]["verdict"] == "up"
    assert len(store.backend.partition("dealbotledger", OWNER)) == 2
    assert telegram.toasts[-1] == "👍 Noted"
    assert telegram.edits[-1]["reply_markup"]["inline_keyboard"][0][0]["text"] == "✓ 👍"


def test_bought_is_listed_for_the_member_who_bought(bot, telegram):
    _household(bot)
    _deliver(bot)
    card = _card_message(telegram, WIFE)
    key = card["reply_markup"]["inline_keyboard"][0][2]["callback_data"].split(":")[2]

    run(bot.handle_update(tap(WIFE, f"c:b:{key}", message_id=card["message_id"])))
    run(bot.handle_update(text(WIFE, "/bought")))
    run(bot.handle_update(text(OWNER, "/bought")))

    assert "adidas Predator Elite FG" in telegram.last(WIFE) and "€55" in telegram.last(WIFE)
    assert telegram.last(OWNER).startswith("No purchases recorded yet")


def test_a_tap_on_an_unknown_card_expires_quietly(bot, store, telegram):
    _household(bot)

    assert run(bot.handle_update(tap(OWNER, "c:u:0123456789abcdef"))) == "expired"
    assert telegram.toasts[-1] == "This card has expired."
    assert store.current_verdicts() == {}


def test_why_explains_the_last_card(bot, telegram, clock):
    _household(bot)
    _deliver(bot)

    run(bot.handle_update(text(OWNER, "/why")))

    reply = telegram.last(OWNER)
    assert "Nike Mercurial Superfly 10 Elite FG" in reply or "adidas Predator Elite FG" in reply
    assert "Football boots" in reply and "30 Nov 2026" in reply


def test_the_header_button_mutes_the_feed_and_later_batches_skip_it(bot, store, telegram):
    _household(bot)
    _deliver(bot)
    header = telegram.texts(OWNER).index(next(t for t in telegram.texts(OWNER) if t.startswith("🔔")))
    message_id = [m for m in telegram.messages if m["chat_id"] == OWNER][header]["message_id"]

    run(bot.handle_update(tap(OWNER, "m:boots-junior", message_id=message_id)))
    cheaper = copy.deepcopy(PAYLOAD)
    cheaper["cards"][0]["price"] = 40.0
    report = _deliver(bot, cheaper)

    assert store.profile(OWNER).muted == ["boots-junior"]
    assert (report.muted, report.sent) == (1, 1)


def test_forget_asks_first_and_then_deletes_everything_but_access(bot, store, telegram):
    _household(bot)
    run(bot.handle_update(text(OWNER, "add COS")))
    _deliver(bot)

    run(bot.handle_update(text(OWNER, "forget me")))
    assert store.profile(OWNER) is not None
    assert telegram.messages[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "f:yes"
    run(bot.handle_update(tap(OWNER, "f:no")))
    assert store.profile(OWNER).brands == ["COS"]
    run(bot.handle_update(tap(OWNER, "f:yes")))

    assert store.profile(OWNER) is None and store.cards(OWNER) == {}
    assert store.member(OWNER) is not None
    assert store.profile(WIFE) is not None


def test_profile_shows_everything_stored(bot, telegram):
    _household(bot)
    for message in ("add COS", "avoid Zara", "shoe size 42", "need chinos, size W32 L34",
                    "watch https://www.cos.com/sale"):
        run(bot.handle_update(text(OWNER, message)))

    run(bot.handle_update(text(OWNER, "/profile")))

    profile = telegram.last(OWNER)
    for fragment in ("COS", "Zara", "Shoes 42", "chinos · size W32 L34", "https://www.cos.com/sale",
                     "Ratings: 👍 0 · 👎 0 · ✅ 0", "/forget"):
        assert fragment in profile


def test_groups_and_non_text_messages(bot, telegram):
    _household(bot)

    assert run(bot.handle_update(text(OWNER, "add COS", chat_type="group"))) == "ignored"
    sticker = text(OWNER, "")
    assert run(bot.handle_update(sticker)) == "non_text"


def test_strangers_cannot_tap(bot, store, telegram):
    _household(bot)

    assert run(bot.handle_update(tap("1999", "c:u:0123456789abcdef"))) == "stranger"
    assert store.current_verdicts() == {}


def test_a_long_profile_is_split_into_telegram_sized_messages(bot, telegram):
    _household(bot)
    for i in range(30):
        run(bot.handle_update(text(OWNER, f"watch https://shop{i}.example.com/{'x' * 150}")))

    run(bot.handle_update(text(OWNER, "/profile")))

    parts = telegram.texts(OWNER)[-2:]
    assert all(len(p) <= 3500 for p in parts)
    assert parts[-1].endswith("/forget deletes all of it.")
