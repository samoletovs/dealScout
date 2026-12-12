"""The plain-language parser: English, Latvian and Russian, plus slash commands."""

from __future__ import annotations

from datetime import date

import pytest
from dealbot.intents import parse

TODAY = date(2026, 11, 30)


@pytest.mark.parametrize(
    ("message", "action", "expected"),
    [
        ("add Sunspel, Asket", "brands_add", {"names": ("Sunspel", "Asket")}),
        ("pievieno Sunspel, Asket", "brands_add", {"names": ("Sunspel", "Asket")}),
        ("добавь Sunspel, Asket", "brands_add", {"names": ("Sunspel", "Asket")}),
        ("I like COS", "brands_add", {"names": ("COS",)}),
        ("man patīk COS", "brands_add", {"names": ("COS",)}),
        ("мне нравится COS", "brands_add", {"names": ("COS",)}),
        ("avoid Zara, H&M", "avoid_add", {"names": ("Zara", "H&M")}),
        ("I don't like Zara", "avoid_add", {"names": ("Zara",)}),
        ("man nepatīk Zara", "avoid_add", {"names": ("Zara",)}),
        ("izvairies no Zara", "avoid_add", {"names": ("Zara",)}),
        ("мне не нравится Zara", "avoid_add", {"names": ("Zara",)}),
        ("избегай Zara", "avoid_add", {"names": ("Zara",)}),
        ("stop avoiding Zara", "avoid_remove", {"names": ("Zara",)}),
        ("vairs neizvairies no Zara", "avoid_remove", {"names": ("Zara",)}),
        ("больше не избегай Zara", "avoid_remove", {"names": ("Zara",)}),
        ("remove COS", "brands_remove", {"names": ("COS",)}),
        ("noņem COS", "brands_remove", {"names": ("COS",)}),
        ("убери COS", "brands_remove", {"names": ("COS",)}),
        ("brands", "brands_list", {}),
        ("zīmoli", "brands_list", {}),
        ("бренды", "brands_list", {}),
        ("shoe size 42", "size_set", {"category": "shoes", "size": "42"}),
        ("my jacket size is EU50", "size_set", {"category": "jacket", "size": "EU50"}),
        ("apavu izmērs 42", "size_set", {"category": "shoes", "size": "42"}),
        ("apavu izmers 42", "size_set", {"category": "shoes", "size": "42"}),
        ("mans apavu izmērs ir 42", "size_set", {"category": "shoes", "size": "42"}),
        ("размер обуви 42", "size_set", {"category": "shoes", "size": "42"}),
        ("у меня размер обуви 42", "size_set", {"category": "shoes", "size": "42"}),
        ("размер пиджака 50", "size_set", {"category": "jacket", "size": "50"}),
        ("shoes 42", "size_set", {"category": "shoes", "size": "42"}),
        ("dress size 38", "size_set", {"category": "dress", "size": "38"}),
        ("kleitas izmērs 38", "size_set", {"category": "dress", "size": "38"}),
        ("размер юбки 40", "size_set", {"category": "skirt", "size": "40"}),
        ("blūzes izmērs M", "size_set", {"category": "top", "size": "M"}),
        ("dress shirt size 41", "size_set", {"category": "shirt_formal", "size": "41"}),
        ("remove shoe size", "size_clear", {"category": "shoes"}),
        ("dzēs apavu izmēru", "size_clear", {"category": "shoes"}),
        ("удали размер обуви", "size_clear", {"category": "shoes"}),
        ("remove need 2", "need_remove", {"number": 2}),
        ("izsvītro 2", "need_remove", {"number": 2}),
        ("вычеркни 2", "need_remove", {"number": 2}),
        ("unwatch 2", "page_remove", {"number": 2}),
        ("noņem lapu 2", "page_remove", {"number": 2}),
        ("убери страницу 2", "page_remove", {"number": 2}),
        ("profile", "profile", {}),
        ("ko tu par mani zini", "profile", {}),
        ("что ты обо мне знаешь", "profile", {}),
        ("forget me", "forget", {}),
        ("aizmirsti mani", "forget", {}),
        ("забудь меня", "forget", {}),
        ("pause", "pause", {}),
        ("pauze", "pause", {}),
        ("пауза", "pause", {}),
        ("resume", "resume", {}),
        ("turpini", "resume", {}),
        ("продолжай", "resume", {}),
        ("latviski", "language", {"language": "lv"}),
        ("по-русски", "language", {"language": "ru"}),
        ("english", "language", {"language": "en"}),
        ("help", "help", {}),
        ("palīdzība", "help", {}),
        ("помощь", "help", {}),
    ],
)
def test_plain_language_in_three_languages(message, action, expected):
    intent = parse(message, TODAY)

    assert intent.action == action
    for field, value in expected.items():
        assert getattr(intent, field) == value


@pytest.mark.parametrize(
    "message",
    [
        "need wool jumper, size M, under €80, by 15 Dec",
        "vajag vilnas džemperi, izmērs M, līdz 80 €, līdz 15.12.",
        "нужен шерстяной свитер, размер M, до 80 €, к 15 декабря",
        "need wool jumper size M under 80 eur by 15.12",
    ],
)
def test_a_need_reads_item_size_price_and_deadline_in_every_language(message):
    intent = parse(message, TODAY)

    assert intent.action == "need_add"
    assert intent.need.item in ("wool jumper", "vilnas džemperi", "шерстяной свитер")
    assert (intent.need.size, intent.need.max_price, intent.need.deadline) == ("M", 80.0, "2026-12-15")


def test_negation_is_never_read_as_its_positive_form():
    for message in ("man nepatīk COS", "мне не нравится COS", "I don't like COS"):
        assert parse(message, TODAY).action == "avoid_add"


def test_a_deletion_request_must_be_the_whole_message():
    assert parse("forget me", TODAY).action == "forget"
    assert parse("forget COS", TODAY).action == "unknown"
    assert parse("удали COS", TODAY).action == "brands_remove"


@pytest.mark.parametrize("message", ["Sunspel", "ну не знаю", "hmm", "maybe later"])
def test_chatter_is_not_guessed_into_an_edit(message):
    assert parse(message, TODAY).action == "unknown"


def test_plain_language_splits_on_and_but_slash_commands_keep_brand_names_whole():
    assert parse("add Sunspel and Asket", TODAY).names == ("Sunspel", "Asket")
    assert parse("/brands add Marks and Spencer, A.P.C.", TODAY).names == ("Marks and Spencer", "A.P.C.")


def test_a_size_without_a_category_asks_which_one():
    assert (parse("size 42", TODAY).action, parse("size 42", TODAY).error) == ("unknown", "size_category")


@pytest.mark.parametrize(
    "message",
    ["shoe size 42 and jacket 50", "shoes 42, jacket 50", "jacket 50 shoes 42", "apavi 42, jaka 50"],
)
def test_two_sizes_in_one_message_are_refused_rather_than_half_saved(message):
    intent = parse(message, TODAY)

    assert (intent.action, intent.error) == ("unknown", "size_one")


@pytest.mark.parametrize(
    ("message", "size"),
    [("kurpju izmērs 42,5", "42,5"), ("размер обуви 38,5", "38,5"), ("shoe size 42,5", "42,5"),
     ("apavi 42,5", "42,5"), ("/size shoes 42,5", "42,5")],
)
def test_a_decimal_comma_is_part_of_the_size_in_every_phrasing(message, size):
    intent = parse(message, TODAY)

    assert (intent.action, intent.category, intent.size) == ("size_set", "shoes", size)


@pytest.mark.parametrize("message", ["vajag kurpes, izmērs 42,5, līdz 80 €", "vajag kurpes,izmērs 42,5,līdz 80 €"])
def test_commas_between_words_still_separate_need_details(message):
    need = parse(message, TODAY).need

    assert (need.item, need.size, need.max_price) == ("kurpes", "42,5", 80.0)


@pytest.mark.parametrize(
    ("message", "item"),
    [
        ("need wool jumper, size M,L, under €80", "wool jumper, size M, L"),
        ("vajag džemperi, izmērs S vai M", "džemperi, izmērs S vai M"),
        ("нужен свитер, размер M или L", "свитер, размер M или L"),
        ("need jacket size 50, 52", "jacket size 50, 52"),
        ("need jacket size 50,52", "jacket size 50,52"),
        ("нужны ботинки 42 или 43 размера", "ботинки 42 или 43 размера"),
        ("vajag zābakus 42. vai 43. izmērā", "zābakus 42. vai 43. izmērā"),
        ("need jumper size M or L for work", "jumper size M or L for work"),
        ("нужны бутсы размер 42 или 43 для футбола", "бутсы размер 42 или 43 для футбола"),
        ("need sneakers size 10 or 10.5", "sneakers size 10 or 10.5"),
        ("нужны кроссовки 9.5 или 10 размера", "кроссовки 9.5 или 10 размера"),
    ],
)
def test_a_choice_of_sizes_stays_in_the_need_instead_of_one_being_picked(message, item):
    need = parse(message, TODAY).need

    assert (need.item, need.size) == (item, "")


@pytest.mark.parametrize(
    ("message", "size", "item", "max_price", "deadline"),
    [
        ("need boots size 42, 45 €", "42", "boots", 45.0, ""),
        ("need boots size 42, 45eur", "42", "boots", 45.0, ""),
        ("need boots size 42, 39.90", "42", "boots, 39.90", None, ""),
        ("нужны ботинки до 45, 42 размера", "42", "ботинки", 45.0, ""),
        ("vajag kurpes izmērs 37, 31.12.", "37", "kurpes", None, "2026-12-31"),
        ("need jeans size W32 L34, 31.12.", "W32 L34", "jeans", None, "2026-12-31"),
        ("need kids boots size 16, 15 Dec", "16", "kids boots", None, "2026-12-15"),
        ("need socks size 3, 2 pairs", "3", "socks, 2 pairs", None, ""),
    ],
)
def test_a_price_count_or_date_beside_a_size_is_not_taken_for_a_second_size(message, size, item, max_price, deadline):
    need = parse(message, TODAY).need

    assert (need.item, need.size, need.max_price, need.deadline) == (item, size, max_price, deadline)


@pytest.mark.parametrize(
    ("message", "size", "item", "deadline"),
    [
        ("нужны ботинки 42 размера 15.12.", "42", "ботинки", "2026-12-15"),
        ("нужны ботинки 28 размера 15 декабря", "28", "ботинки", "2026-12-15"),
        ("нужны ботинки 42 размера 2 пары", "42", "ботинки 2 пары", ""),
        ("vajag zābakus 42. izmērā 15.12.", "42", "zābakus", "2026-12-15"),
        ("need boots 42 size 15.6.", "42", "boots", "2027-06-15"),
        ("нужны ботинки 42 размера 15.5.", "42", "ботинки", "2027-05-15"),
        ("нужны ботинки 42 размера 80", "42", "ботинки 80", ""),
        ("need 2 size 42 shirts", "42", "2 shirts", ""),
    ],
)
def test_the_size_on_the_side_of_its_word_that_holds_one_is_saved(message, size, item, deadline):
    need = parse(message, TODAY).need

    assert (need.item, need.size, need.deadline) == (item, size, deadline)


@pytest.mark.parametrize(
    ("message", "item", "deadline"),
    [
        ("нужны ботинки к 15.6. размера 42", "ботинки", "2027-06-15"),
        ("нужны ботинки к 1.5 размера 42", "ботинки", "2027-05-01"),
        ("vajag zābakus termiņš 1.5. izmērā 42", "zābakus", "2027-05-01"),
        ("vajag zābakus uz 1.5. izmērā 42", "zābakus uz", "2027-05-01"),
    ],
)
def test_a_date_just_before_a_size_word_stays_a_date(message, item, deadline):
    need = parse(message, TODAY).need

    assert (need.item, need.size, need.deadline) == (item, "42", deadline)


@pytest.mark.parametrize(
    ("message", "item", "size"),
    [
        ("нужен свитер к 1.5. размера M/L", "свитер", "M/L"),
        ("vajag zābakus uz 1.5. izmērā 42/43", "zābakus uz", "42/43"),
    ],
)
def test_a_date_before_a_size_word_loses_to_any_size_after_it(message, item, size):
    need = parse(message, TODAY).need

    assert (need.item, need.size, need.deadline) == (item, size, "2027-05-01")


def test_a_price_and_a_date_around_a_size_word_save_no_size():
    need = parse("need boots under 20 size 15 Dec", TODAY).need

    assert (need.item, need.size, need.max_price, need.deadline) == ("boots size", "", 20.0, "2026-12-15")


def test_text_cut_out_of_a_need_never_joins_its_neighbours_into_a_date():
    need = parse("need boots 2 size 42 Dec 20", TODAY).need

    assert (need.item, need.size, need.deadline) == ("boots 2", "42", "2026-12-20")


@pytest.mark.parametrize(
    ("message", "size"),
    [("need jumper sizes M", "M"), ("need football boots size 37 1/3", "37 1/3"),
     ("нужны бутсы 37 1/3 размера", "37 1/3"), ("нужны носки 39/42 размера", "39/42")],
)
def test_a_need_size_is_read_whole_and_only_from_its_own_words(message, size):
    assert parse(message, TODAY).need.size == size


@pytest.mark.parametrize(
    ("message", "size"),
    [("need sneakers size 10.5.", "10.5"), ("vajag kedas izmērs 8.5.", "8.5"), ("need sneakers size 10 or 10.5.", "")],
)
def test_a_half_size_ending_a_sentence_is_not_read_again_as_a_date(message, size):
    need = parse(message, TODAY).need

    assert (need.size, need.deadline) == (size, "")


@pytest.mark.parametrize("message", ["shoes 42 please", "/size shoes 42 jacket"])
def test_words_after_a_size_are_never_saved_as_part_of_it(message):
    assert parse(message, TODAY).action != "size_set"


def test_an_unreadable_deadline_stays_in_the_item_instead_of_being_guessed():
    need = parse("need jumper by Christmas", TODAY).need

    assert need.item == "jumper by Christmas"
    assert need.deadline == ""


def test_a_bare_decimal_is_not_taken_for_a_date():
    need = parse("vajag zābakus 10.5", TODAY).need

    assert need.deadline == ""
    assert "10.5" in need.item


def test_latvian_lidz_means_a_date_before_a_date_and_a_price_before_a_price():
    by_date = parse("vajag mēteli līdz 15.12.", TODAY).need
    by_price = parse("vajag mēteli līdz 80 €", TODAY).need

    assert (by_date.deadline, by_date.max_price) == ("2026-12-15", None)
    assert (by_price.deadline, by_price.max_price) == ("", 80.0)


def test_a_page_keeps_its_url_case_and_note():
    intent = parse("watch https://www.COS.com/Sale?x=1 COS sale", TODAY)

    assert (intent.action, intent.url, intent.note) == ("page_add", "https://www.COS.com/Sale?x=1", "COS sale")
    assert parse("seko https://www.cos.com/sale", TODAY).action == "page_add"
    assert parse("следи за https://www.cos.com/sale", TODAY).action == "page_add"


def test_a_bare_link_is_a_hint_not_a_saved_page():
    assert parse("https://www.cos.com/sale", TODAY).action == "url_hint"


@pytest.mark.parametrize(
    ("command", "action", "expected"),
    [
        ("/size apavi 42", "size_set", {"category": "shoes", "size": "42"}),
        ("/size shoes clear", "size_clear", {"category": "shoes"}),
        ("/needs remove 3", "need_remove", {"number": 3}),
        ("/pages remove 3", "page_remove", {"number": 3}),
        ("/pages add https://example.com/x a note", "page_add", {"url": "https://example.com/x", "note": "a note"}),
        ("/language lv", "language", {"language": "lv"}),
        ("/mute boots-junior", "mute", {"feed": "boots-junior"}),
        ("/unmute boots-junior", "unmute", {"feed": "boots-junior"}),
        ("/invite", "invite_link", {}),
        ("/invite @Wife_Handle", "invite", {"target": "wife_handle"}),
        ("/revoke 123456789", "revoke", {"target": "123456789"}),
        ("/start abcDEF123", "start", {"payload": "abcDEF123"}),
        ("/help@dealscout_test_bot", "help", {}),
        ("/frobnicate", "unknown", {"error": "command"}),
    ],
)
def test_slash_commands(command, action, expected):
    intent = parse(command, TODAY)

    assert intent.action == action
    for field, value in expected.items():
        assert getattr(intent, field) == value


def test_positional_needs_command_keeps_empty_fields_empty():
    full = parse("/needs add wool jumper; M; 80; 2026-12-15", TODAY).need
    partial = parse("/needs add wool jumper; ; 80", TODAY).need

    assert (full.item, full.size, full.max_price, full.deadline) == ("wool jumper", "M", 80.0, "2026-12-15")
    assert (partial.size, partial.max_price, partial.deadline) == ("", 80.0, "")
    assert parse("/needs add wool jumper; M; lots", TODAY).error == "need_fields"
