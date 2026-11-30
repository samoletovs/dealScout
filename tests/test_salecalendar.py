"""The sale calendar in data/market/calendar.yaml (pure, no network)."""

from __future__ import annotations

import re
from datetime import date, timedelta

import pytest

from dealscout import salecalendar as sc
from dealscout.marketdata import load_yaml

TODAY = date(2026, 11, 30)


def _entry(**overrides) -> dict:
    """A valid calendar row; tests change one field at a time."""
    row = {
        "id": "test-window",
        "name": "Test window",
        "market": "LV",
        "categories": ["all"],
        "when": {"dates": [{"start": date(2026, 12, 10), "end": date(2026, 12, 20)}]},
        "depth": {"pct": "unknown", "says": "depth not recorded"},
        "evidence": "V",
        "source": "https://example.com/source",
        "last_verified": date(2026, 11, 29),
    }
    row.update(overrides)
    return row


def _entries(*rows: dict) -> list[sc.Entry]:
    data = {"entries": list(rows)}
    assert sc.validate(data) == []
    return [sc._entry(row) for row in rows]


# --- France's statutory soldes, including the exception years -------------------------


@pytest.mark.parametrize(
    ("year", "start"),
    [
        (2024, date(2024, 1, 10)),
        (2025, date(2025, 1, 8)),
        (2026, date(2026, 1, 7)),  # second Wednesday is the 14th: moved to the first
        (2027, date(2027, 1, 6)),  # second Wednesday is the 13th: moved to the first
        (2028, date(2028, 1, 12)),  # second Wednesday is exactly the 12th: kept
    ],
)
def test_french_winter_soldes_start_on_the_second_wednesday_unless_it_is_after_the_12th(year, start):
    assert sc.france_winter_soldes(year) == start


@pytest.mark.parametrize(
    ("year", "start"),
    [
        (2022, date(2022, 6, 22)),  # last Wednesday is the 29th: moved to the penultimate
        (2023, date(2023, 6, 28)),  # last Wednesday is exactly the 28th: kept
        (2024, date(2024, 6, 26)),
        (2026, date(2026, 6, 24)),
        (2027, date(2027, 6, 23)),  # last Wednesday is the 30th: moved to the penultimate
    ],
)
def test_french_summer_soldes_start_on_the_last_wednesday_unless_it_is_after_the_28th(year, start):
    assert sc.france_summer_soldes(year) == start


def test_the_2027_soldes_windows_match_the_research():
    # docs/market/01 §3: "6 Jan – 2 Feb 2027; 23 Jun – 20 Jul 2027".
    entries = {e.id: e for e in sc.load()}

    winter = entries["fr-soldes-winter"].windows(2027)[0]
    summer = entries["fr-soldes-summer"].windows(2027)[0]

    assert (winter.start, winter.end) == (date(2027, 1, 6), date(2027, 2, 2))
    assert (summer.start, summer.end) == (date(2027, 6, 23), date(2027, 7, 20))


def test_black_friday_and_cyber_monday_2026_match_the_research():
    assert sc.black_friday(2026) == date(2026, 11, 27)
    assert sc.cyber_monday(2026) == date(2026, 11, 30)


# --- windows ---------------------------------------------------------------------------


def test_a_window_running_today_is_shown_as_running():
    window = sc.next_weeks(_entries(_entry(when={"dates": [{"start": date(2026, 11, 29), "end": date(2026, 12, 3)}]})), TODAY)[0]

    assert window.when(TODAY) == "now – 3 Dec"


def test_a_window_with_only_a_start_is_not_claimed_to_be_running_after_it_began():
    entries = _entries(_entry(when={"annual": {"start": "12-26", "end": None}}))

    assert sc.next_weeks(entries, date(2026, 12, 26))[0].when(date(2026, 12, 26)) == "from 26 Dec"
    assert sc.next_weeks(entries, date(2026, 12, 27)) == []


def test_an_annual_window_can_run_into_the_next_year():
    entries = _entries(_entry(when={"annual": {"start": "12-21", "end": "01-31"}}))

    window = sc.next_weeks(entries, date(2027, 1, 20))[0]

    assert (window.start, window.end) == (date(2026, 12, 21), date(2027, 1, 31))


def test_a_dated_window_does_not_come_back_the_next_year():
    entries = _entries(_entry())

    assert sc.next_weeks(entries, date(2027, 12, 1)) == []


def test_only_entries_for_the_hunts_category_are_shown():
    boots = _entry(id="boots", name="Boots window", categories=["football_boots"])
    mens = _entry(id="mens", name="Menswear window", categories=["menswear"])
    every = _entry(id="every", name="Everyone's window", categories=["all"])

    shown = {w.entry.id for w in sc.next_weeks(_entries(boots, mens, every), TODAY, "football_boots")}

    assert shown == {"boots", "every"}


# --- the block the shortlist prints -------------------------------------------------------


def test_the_shortlist_block_for_now_shows_the_coming_sales_each_with_its_source():
    block = sc.next_weeks_block("football_boots", TODAY)
    lines = [ln for ln in block.splitlines() if ln.startswith("- **")]

    assert "**6 Jan – 2 Feb** · France: winter soldes" in block
    assert "Latvia: winter clearance (working assumption)" in block
    assert lines and all(re.search(r"\]\(https?://[^)]+\)", ln) for ln in lines)
    assert "Menswear" not in block


def test_a_guess_is_never_linked_as_if_it_were_verified():
    block = sc.render_block(sc.next_weeks(_entries(_entry(evidence="I")), TODAY), TODAY)

    assert "[inference](https://example.com/source)" in block
    assert "[source]" not in block


def test_a_stale_entry_says_when_it_was_last_checked():
    old = _entry(last_verified=date(2026, 1, 5))

    block = sc.render_block(sc.next_weeks(_entries(old), TODAY), TODAY)

    assert "not re-checked since 2026-01-05" in block


def test_an_empty_six_weeks_is_said_rather_than_left_blank():
    assert "Nothing recorded" in sc.render_block([], TODAY)


def test_a_long_list_is_capped_and_says_how_many_more():
    rows = [
        _entry(id=f"w{i}", name=f"Window {i}", when={"dates": [{"start": TODAY + timedelta(days=i), "end": None}]})
        for i in range(12)
    ]

    block = sc.render_block(sc.next_weeks(_entries(*rows), TODAY), TODAY, limit=10)

    assert "…and 2 more" in block


# --- the shipped data, and what makes an entry unacceptable -------------------------------


def test_the_shipped_calendar_is_sourced_and_dated():
    assert sc.validate(load_yaml("calendar.yaml"), date.today()) == []


def test_the_shipped_calendar_is_not_overdue_for_its_quarterly_check():
    overdue = sc.stale(load_yaml("calendar.yaml"), date.today())

    assert not overdue, (
        "sale dates rot every season: re-check these against their sources and bump "
        "last_verified:\n" + "\n".join(overdue)
    )


@pytest.mark.parametrize("field", ["source", "last_verified", "evidence"])
def test_an_entry_missing_its_provenance_is_rejected(field):
    row = _entry()
    del row[field]

    assert any(p.startswith("calendar.test-window: no ") for p in sc.validate({"entries": [row]}))


def test_a_month_is_not_precise_enough_to_age_an_entry_by():
    problems = sc.validate({"entries": [_entry(last_verified="2026-08")]})

    assert any("full date" in p for p in problems)


def test_a_verification_date_in_the_future_is_rejected():
    problems = sc.validate({"entries": [_entry(last_verified=date(2027, 1, 1))]}, TODAY)

    assert any("in the future" in p for p in problems)


def test_an_entry_checked_too_long_ago_is_stale():
    data = {"entries": [_entry(last_verified=TODAY - timedelta(days=sc.MAX_AGE_DAYS + 1))]}

    assert sc.stale(data, TODAY) != []
    assert sc.stale({"entries": [_entry(last_verified=TODAY - timedelta(days=sc.MAX_AGE_DAYS))]}, TODAY) == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"depth": {"says": "no range"}}, "depth.pct is required"),
        ({"depth": {"pct": [50, 20], "says": "backwards"}}, "depth.pct must be"),
        ({"when": {"rule": "boxing-day"}}, "unknown rule"),
        ({"when": {"annual": {"start": "02-30"}}}, "annual.start"),
        ({"when": {"dates": [{"start": date(2027, 1, 5), "end": date(2027, 1, 1)}]}}, "on or after"),
    ],
)
def test_a_malformed_entry_is_rejected(change, message):
    assert any(message in p for p in sc.validate({"entries": [_entry(**change)]}))
