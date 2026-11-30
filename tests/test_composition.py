"""Fibre composition in six languages, and "unknown" when a page does not say (dealscout.composition)."""

from __future__ import annotations

import pytest

from dealscout.composition import (
    FAIL,
    PASS,
    UNKNOWN,
    Composition,
    fabric_check,
    from_materials,
    plain_text,
    read_composition,
)

WOOL_70 = "70% wool, 30% polyamide"


@pytest.mark.parametrize(
    "text",
    [
        "70% wool, 30% polyamide",
        "Wool 70%, Polyamide 30%",
        "Wool 70% Polyamide 30%",
        "70% vilna, 30% poliamīds",
        "Состав: 70% шерсти, 30% полиамида",
        "шерсть 70%, полиамид 30%",
        "Obermaterial: 70 % Schurwolle, 30 % Polyamid",
        "laine 70 %, polyamide 30 %",
        "70% lana vergine, 30% poliammide",
    ],
    ids=["en", "en-fibre-first", "en-no-commas", "lv", "ru-genitive", "ru", "de", "fr", "it"],
)
def test_each_language_and_word_order_reads_the_same_composition(text):
    assert read_composition(text).describe() == WOOL_70


@pytest.mark.parametrize(
    ("text", "fibre"),
    [
        ("100% kokvilna", "cotton"),
        ("100% хлопок", "cotton"),
        ("100% Baumwolle", "cotton"),
        ("100% coton biologique", "cotton"),
        ("100% lins", "linen"),
        ("100% лён", "linen"),
        ("100% Kašmirs", "cashmere"),
        ("100% soie", "silk"),
        ("Made from 100% merino wool sourced from Australia.", "wool"),
    ],
)
def test_pure_fibres_are_named_in_any_of_the_languages(text, fibre):
    assert read_composition(text).fibres == ((fibre, 1.0),)


@pytest.mark.parametrize(
    ("text", "main"),
    [
        ("Shell: 100% polyester. Lining: 100% cotton", "100% polyester"),
        ("Lining: 100% polyester; Shell: 100% wool", "100% wool"),
        ("Virsmateriāls: 80% vilna, 20% poliamīds; odere: 100% viskoze", "80% wool, 20% polyamide"),
        ("Верх: 100% полиэстер, подкладка: 100% хлопок", "100% polyester"),
        ("100% wool 100% polyester", "100% wool"),
    ],
    ids=["shell-first", "lining-first", "lv-labels", "ru-labels", "unlabelled-shell-then-lining"],
)
def test_only_the_main_fabric_counts(text, main):
    assert read_composition(text).describe() == main


@pytest.mark.parametrize(
    ("text", "verdict"),
    [
        ("80% cotton", PASS),  # whatever the rest is, at least 80% is natural
        ("50% cotton", UNKNOWN),  # 50% to 100%: the label cannot decide
        ("35% polyester", FAIL),  # at most 65% natural
    ],
)
def test_a_partial_label_is_judged_on_the_range_it_allows(text, verdict):
    assert fabric_check(read_composition(text), 0.70) == verdict


@pytest.mark.parametrize(
    "text",
    ["Up to 70% off", "Save 30% on wool jumpers", "-50% wool coats", "100% cotton elastane", "Extra 20% off sale"],
)
def test_discounts_and_ambiguous_phrases_are_not_a_composition(text):
    assert read_composition(text) is None


def test_a_page_that_states_nothing_is_unknown_not_zero_percent_natural():
    assert fabric_check(read_composition("Relaxed fit. Machine wash."), 0.70) == UNKNOWN


def test_the_threshold_itself_passes():
    assert fabric_check(read_composition(WOOL_70), 0.70) == PASS
    assert fabric_check(read_composition(WOOL_70), 0.71) == FAIL


def test_shopify_body_html_is_read_as_text():
    html = "<p>Relaxed fit.</p><ul><li>100% organic cotton jersey</li><li>Made in Portugal</li></ul>"

    assert read_composition(plain_text(html)).fibres == (("cotton", 1.0),)


def test_materials_round_trip():
    composition = read_composition(WOOL_70)

    assert from_materials(composition.as_materials()) == composition
    assert from_materials({}) is None
    assert Composition((("wool", 0.7),)).natural_range() == pytest.approx((0.7, 1.0))
