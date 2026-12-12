"""Tests for the market log: the daily table, the git-history harvest and the rollups."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from dealscout import catalogue
from dealscout.marketlog import (
    COMMIT_MARKER,
    LISTING,
    SIZE,
    HistoryUnavailable,
    Rollup,
    daily_minima,
    generation_status,
    harvest,
    key_attrs,
    load_rollups,
    parse_log,
    rollups,
    write_rollups,
)
from dealscout.pricehistory import Observation

SHOP = "prodirectsport.ie"
URL = "https://www.prodirectsport.ie/products/nike-superfly-10-elite-fg-1"
KEY = "nike/mercurial superfly/10/adult-flagship/fg/adult/unknown/unknown/unknown"


def _obs(
    day: int,
    price: float,
    *,
    hour: int = 6,
    url: str = URL,
    source: str = SHOP,
    key: str = KEY,
    in_stock: bool | None = None,
    month: int = 11,
    size: str = "",
    size_priced: bool = False,
) -> Observation:
    return Observation(
        url=url,
        price=price,
        at=datetime(2026, month, day, hour, tzinfo=UTC),
        source=source,
        in_stock=in_stock,
        boot_key=key,
        size=size,
        size_priced=size_priced,
    )


def _git(repo: Path, *args: str) -> str:
    # Hermetic: no identity, signing or hooks from the machine running the tests.
    return subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _commit_shard(repo: Path, observations: list[Observation], message: str) -> None:
    shard = repo / "prices" / "2026-11.jsonl"
    shard.parent.mkdir(parents=True, exist_ok=True)
    shard.write_text("".join(o.to_json() + "\n" for o in observations), encoding="utf-8")
    _git(repo, "add", "prices")
    _git(repo, "commit", "-q", "-m", message)


@pytest.fixture
def pruned_repo(tmp_path: Path) -> Path:
    """A data branch whose second commit pruned the first day's observation away."""
    repo = tmp_path / "price-history"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "price-history")
    first, second, third = _obs(1, 150.0), _obs(2, 140.0), _obs(3, 130.0)
    _commit_shard(repo, [first, second], "run 1")
    _commit_shard(repo, [second, third], "run 2 (pruned day 1)")
    return repo


# ----------------------------------------------------------------------- daily table


def test_daily_minima_should_keep_each_listings_lowest_price_of_the_day() -> None:
    rows = daily_minima([_obs(1, 150.0, hour=6), _obs(1, 140.0, hour=17), _obs(2, 145.0)])

    assert [(r.day, r.price) for r in rows] == [
        (date(2026, 11, 1), 140.0),
        (date(2026, 11, 2), 145.0),
    ]


def test_daily_minima_should_call_a_day_in_stock_if_any_sighting_was() -> None:
    rows = daily_minima(
        [
            _obs(1, 150.0, hour=6, in_stock=False),
            _obs(1, 150.0, hour=17, in_stock=True),
            _obs(2, 150.0, hour=6, in_stock=False),
            _obs(2, 150.0, hour=17, in_stock=None),
            _obs(3, 150.0, in_stock=None),
        ]
    )

    assert [r.in_stock for r in rows] == [True, False, None]


def test_daily_minima_should_exclude_google_discovered_rows() -> None:
    google = _obs(
        1, 99.0, url="https://www.google.com/search?ibp=oshop&q=superfly", source="Sportsdirect.de"
    )

    rows = daily_minima([google, _obs(1, 150.0)])

    assert [r.source for r in rows] == [SHOP]


# ----------------------------------------------------------------------- reading keys


def test_key_attrs_should_read_a_legacy_six_field_key_without_inventing_the_rest() -> None:
    attrs = key_attrs("adidas/f50//junior-flagship/fg/junior")

    assert attrs == {
        "brand": "adidas",
        "silo": "f50",
        "generation": "",
        "tier": "junior-flagship",
        "soleplate": "fg",
        "audience": "junior",
    }


def test_generation_status_should_know_only_numbered_generations() -> None:
    boots = catalogue.load("football_boots")

    assert generation_status(boots, "nike", "mercurial superfly", "10") == "superseded"
    assert generation_status(boots, "nike", "mercurial superfly", "11") == "current"
    # Tiempo Maestro keys without a number, and so would a 2022 Tiempo: no guess either way.
    assert generation_status(boots, "nike", "tiempo", "") == "unknown"


# ------------------------------------------------------------------------- harvesting


def test_harvest_should_recover_observations_pruned_from_the_working_tree(
    pruned_repo: Path,
) -> None:
    tree_only = harvest(pruned_repo, use_history=False)
    full = harvest(pruned_repo)

    assert sorted(o.price for o in tree_only.observations) == [130.0, 140.0]
    assert sorted(o.price for o in full.observations) == [130.0, 140.0, 150.0]
    assert full.from_history and full.commits == 2


def test_harvest_should_refuse_a_shallow_checkout(pruned_repo: Path, tmp_path: Path) -> None:
    shallow = tmp_path / "shallow"
    subprocess.run(
        [
            "git",
            "clone",
            "-q",
            "--depth",
            "1",
            "--branch",
            "price-history",
            pruned_repo.resolve().as_uri(),
            str(shallow),
        ],
        check=True,
        capture_output=True,
    )

    with pytest.raises(HistoryUnavailable, match="shallow"):
        harvest(shallow)


def test_harvest_should_read_only_the_tree_of_a_folder_that_is_not_a_checkout(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "copied"
    (folder / "prices").mkdir(parents=True)
    (folder / "prices" / "2026-11.jsonl").write_text(
        _obs(1, 150.0).to_json() + "\n", encoding="utf-8"
    )

    result = harvest(folder)

    assert not result.from_history
    assert [o.price for o in result.observations] == [150.0]


def test_harvest_should_keep_one_listings_two_price_bases_from_the_same_run(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "copied"
    (folder / "prices").mkdir(parents=True)
    lines = [_obs(1, 150.0), _obs(1, 150.0, size="44.5", size_priced=True)]
    (folder / "prices" / "2026-11.jsonl").write_text(
        "".join(o.to_json() + "\n" for o in lines), encoding="utf-8"
    )

    result = harvest(folder)

    assert sorted(o.size_priced for o in result.observations) == [False, True]


def test_parse_log_should_return_only_added_observations_and_count_commits() -> None:
    added = _obs(2, 140.0).to_json()
    log = [
        f"{COMMIT_MARKER}abc\n",
        "diff --git a/prices/2026-11.jsonl b/prices/2026-11.jsonl\n",
        "+++ b/prices/2026-11.jsonl\n",
        f"-{_obs(1, 150.0).to_json()}\n",
        f"+{added}\n",
        f"{COMMIT_MARKER}def\n",
    ]

    lines, commits = parse_log(log)

    assert lines == [added]
    assert commits == 2


# --------------------------------------------------------------------------- rollups


def test_rollups_should_summarise_identity_shop_and_month_in_daily_prices() -> None:
    other = "https://www.prodirectsport.ie/products/nike-superfly-10-elite-fg-2"
    daily = daily_minima(
        [
            _obs(1, 150.0),
            _obs(1, 140.0, hour=17),
            _obs(2, 140.0),
            _obs(2, 160.0, url=other),
            _obs(3, 130.0, key=""),  # unclassified: no identity to roll up under
        ]
    )

    [row] = rollups(daily)

    assert (row.month, row.key, row.shop) == ("2026-11", KEY, SHOP)
    assert (row.count, row.days, row.listings) == (3, 2, 2)
    assert (row.low, row.median, row.high) == (140.0, 140.0, 160.0)
    assert row.prices == ((140.0, 2), (160.0, 1))


def test_a_listing_price_and_a_sizes_own_price_should_stay_apart_in_the_record() -> None:
    # The listing's cheapest size and the wanted size's own price are different
    # measurements of one listing on one day: neither may become the other's daily minimum.
    daily = daily_minima([_obs(1, 120.0), _obs(1, 150.0, hour=17, size="44.5", size_priced=True)])

    rows = rollups(daily)

    assert [(d.basis, d.price) for d in daily] == [(LISTING, 120.0), (SIZE, 150.0)]
    assert [(r.basis, r.low) for r in rows] == [(LISTING, 120.0), (SIZE, 150.0)]


def test_a_rollup_stored_before_prices_had_a_basis_should_read_as_a_listing_price() -> None:
    [row] = rollups(daily_minima([_obs(1, 120.0)]))
    stored = json.loads(row.to_json())
    del stored["basis"]

    assert Rollup.from_dict(stored) == row


def test_write_rollups_should_never_replace_a_month_with_less_data(tmp_path: Path) -> None:
    full = rollups(daily_minima([_obs(1, 150.0), _obs(2, 140.0), _obs(3, 130.0)]))
    thinner = rollups(daily_minima([_obs(3, 130.0)]))
    write_rollups(tmp_path, full)

    kept = write_rollups(tmp_path, thinner)
    stored = load_rollups(tmp_path)
    rebuilt = write_rollups(tmp_path, thinner, rebuild=True)

    assert kept.kept == ("2026-11",) and stored == full
    assert rebuilt.written == ("2026-11",) and load_rollups(tmp_path) == thinner


def test_write_rollups_should_keep_a_month_whose_rewrite_would_lose_early_days(
    tmp_path: Path,
) -> None:
    stored = rollups(daily_minima([_obs(d, 150.0) for d in (1, 2, 3)]))
    write_rollups(tmp_path, stored)
    # More daily prices than stored, but days 1 and 2 are gone, as after a history loss.
    later_but_thinner = rollups(daily_minima([_obs(d, 150.0) for d in range(3, 11)]))

    result = write_rollups(tmp_path, later_but_thinner)

    assert result.kept == ("2026-11",) and load_rollups(tmp_path) == stored


def test_rollup_files_should_be_identical_when_rewritten_from_the_same_data(tmp_path: Path) -> None:
    rows = rollups(daily_minima([_obs(1, 150.0), _obs(2, 140.0)]))
    write_rollups(tmp_path, rows)
    first = (tmp_path / "2026-11.jsonl").read_text(encoding="utf-8")

    again = write_rollups(tmp_path, rows)

    assert again.written == () and again.kept == ()
    assert (tmp_path / "2026-11.jsonl").read_text(encoding="utf-8") == first
    assert json.loads(first.splitlines()[0])["prices"] == [[140.0, 1], [150.0, 1]]
