"""Overdue market data (dealscout.marketdata.overdue): a warning by date, never a test failure."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from dealscout.marketdata import overdue


def _market(
    root: Path,
    calendar: str = "2026-11-29",
    channels: tuple[str, ...] = ("2026-11-29",),
    customs: str = "2026-11-29",
) -> Path:
    """A data/market directory holding only what the age check reads."""
    (root / "calendar.yaml").write_text(
        f"entries:\n  - id: window\n    last_verified: {calendar}\n", encoding="utf-8"
    )
    rows = "".join(f"  - id: shop-{i}\n    last_verified: {day}\n" for i, day in enumerate(channels))
    (root / "channels.yaml").write_text(f"channels:\n{rows}", encoding="utf-8")
    (root / "customs.yaml").write_text(
        f"rules:\n  vat:\n    last_verified: {customs}\n"
        f"duty_rates:\n  footwear:\n    last_verified: {customs}\n",
        encoding="utf-8",
    )
    return root


def test_a_file_past_its_limit_is_named_with_its_oldest_date(tmp_path):
    # The boot-shop channels were checked on 2026-08-27; 184 days later they are due.
    data = _market(tmp_path, channels=("2026-08-27", "2026-11-29"))

    due = overdue(date(2027, 2, 27), data)

    assert [item.describe() for item in due] == ["data/market/channels.yaml, last verified 2026-08-27"]


def test_nothing_is_due_on_the_last_day_of_a_files_limit(tmp_path):
    data = _market(tmp_path, channels=("2026-08-27",))

    assert overdue(date(2027, 2, 26), data) == []


def test_each_file_is_judged_by_its_own_limit(tmp_path):
    # 121 days: past the calendar's 120, inside the 183 of channels and customs.
    data = _market(tmp_path, calendar="2026-08-01", channels=("2026-08-01",), customs="2026-08-01")

    due = overdue(date(2026, 11, 30), data)

    assert [item.path for item in due] == ["data/market/calendar.yaml"]


def test_several_overdue_entries_are_counted(tmp_path):
    data = _market(tmp_path, channels=("2026-05-01", "2026-04-01", "2026-11-29"))

    [due] = overdue(date(2026, 12, 1), data)

    assert due.describe() == "data/market/channels.yaml, last verified 2026-04-01 (2 entries)"


def test_the_check_reads_every_shipped_market_file():
    # A day far enough ahead that every shipped entry is due, whatever its date, so this
    # proves the real files are read without depending on today's date.
    due = overdue(date(2100, 1, 1))

    assert [item.path for item in due] == [
        "data/market/calendar.yaml",
        "data/market/channels.yaml",
        "data/market/customs.yaml",
    ]
