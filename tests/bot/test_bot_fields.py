"""Sizes, prices and dates — read only when they are unmistakable."""

from __future__ import annotations

from datetime import date

import pytest
from dealbot.fields import clean_size, parse_date, parse_price

TODAY = date(2026, 11, 30)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-12-15", date(2026, 12, 15)),
        ("15.12.2026", date(2026, 12, 15)),
        ("15.12.", date(2026, 12, 15)),
        ("15/12", date(2026, 12, 15)),
        ("15 Dec", date(2026, 12, 15)),
        ("Dec 15", date(2026, 12, 15)),
        ("15th December 2026", date(2026, 12, 15)),
        ("15. decembrī", date(2026, 12, 15)),
        ("15 декабря", date(2026, 12, 15)),
        ("1 мая", date(2027, 5, 1)),
        ("3. martā", date(2027, 3, 3)),
    ],
)
def test_dates_in_three_languages_roll_to_the_next_occurrence(text, expected):
    assert parse_date(text, TODAY) == expected


@pytest.mark.parametrize("text", ["31.02.2027", "tomorrow", "15", "Christmas", "13.13."])
def test_impossible_or_vague_dates_are_refused(text):
    assert parse_date(text, TODAY) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("42", "42"), ("EU50", "EU50"), ("m-l", "M-L"), ("37⅓", "37⅓"), ("W32 L34", "W32 L34"),
     ("xl", "XL"), ("М", "M"), ("UK 8", "UK 8")],
)
def test_sizes_keep_their_form_and_letter_sizes_are_upper_cased(raw, expected):
    assert clean_size(raw) == expected


@pytest.mark.parametrize("raw", ["37,5", "W32/L34", "M/L", "3XL", "EU 50", "10.5", "128cm", "34B"])
def test_other_common_size_forms_are_kept(raw):
    assert clean_size(raw) is not None


@pytest.mark.parametrize(
    "raw", ["big", "is", "", "x" * 20, "42!", "42, jacket 50", "42 jacket", "42, 43", "42,43", "50,52"]
)
def test_words_and_junk_are_not_sizes(raw):
    assert clean_size(raw) is None


@pytest.mark.parametrize(("raw", "expected"), [("80", 80.0), ("€80", 80.0), ("79,90 eur", 79.9)])
def test_prices(raw, expected):
    assert parse_price(raw) == expected


@pytest.mark.parametrize("raw", ["0", "abc", "1000000"])
def test_non_prices(raw):
    assert parse_price(raw) is None
