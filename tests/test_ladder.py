"""Tests for the price ladder: rungs from observed prices, or an honest "not enough data"."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from dealscout import catalogue
from dealscout.ladder import (
    ALL_BRANDS,
    ANY,
    CANT_MISS,
    GOOD,
    HIGH,
    NORMAL,
    NOT_ENOUGH_DATA,
    LadderClass,
    build,
    classes_of,
    ladder_for,
    load_book,
    percentile,
    trailing_months,
)
from dealscout.marketlog import LISTING, SIZE, Rollup, write_rollups

BOOTS = catalogue.load("football_boots")
SUPERFLY_10 = "nike/mercurial superfly/10/adult-flagship/fg/adult/unknown/unknown/unknown"
VAPOR_16 = "nike/mercurial vapor/16/adult-flagship/ag/adult/unknown/unknown/unknown"
SUPERFLY_11 = "nike/mercurial superfly/11/adult-flagship/fg/adult/unknown/unknown/unknown"
NIKE_SUPERSEDED = LadderClass(
    brand="nike", tier="adult-flagship", status="superseded", audience="adult"
)


def _rollup(
    key: str,
    prices: dict[float, int],
    *,
    shop: str = "prodirectsport.ie",
    month: str = "2026-10",
    first: date = date(2026, 10, 1),
    last: date = date(2026, 10, 31),
    basis: str = LISTING,
) -> Rollup:
    values = sorted(prices)
    return Rollup(
        basis=basis,
        month=month,
        key=key,
        shop=shop,
        count=sum(prices.values()),
        days=(last - first).days + 1,
        listings=1,
        low=values[0],
        median=values[len(values) // 2],
        high=values[-1],
        first_day=first,
        last_day=last,
        prices=tuple(sorted(prices.items())),
    )


def _superseded_market() -> list[Rollup]:
    """100 daily prices of two superseded Nike boots at two shops, €90 to €180."""
    return [
        _rollup(SUPERFLY_10, {90.0: 10, 120.0: 15, 140.0: 25}),
        _rollup(VAPOR_16, {150.0: 25, 180.0: 25}, shop="unisportstore.com"),
    ]


def test_percentile_should_return_a_price_that_was_actually_observed() -> None:
    histogram = ((100.0, 1), (200.0, 1), (300.0, 2))

    assert percentile(histogram, 10) == 100.0
    assert percentile(histogram, 50) == 200.0
    assert percentile(histogram, 51) == 300.0


def test_rungs_should_sit_at_p10_p25_p50_and_cite_their_evidence() -> None:
    ladder = build(_superseded_market(), BOOTS)[NIKE_SUPERSEDED]

    assert ladder.enough_data
    assert [(r.name, r.ceiling) for r in ladder.rungs] == [
        (CANT_MISS, 90.0),
        (GOOD, 120.0),
        (NORMAL, 140.0),
    ]
    assert ladder.rung(CANT_MISS).evidence == "p10 of 100 daily listing prices over 30 days"


def test_a_ladder_should_be_built_on_one_price_basis_only() -> None:
    own_size = [
        _rollup(SUPERFLY_10, {200.0: 50}, basis=SIZE),
        _rollup(VAPOR_16, {220.0: 50}, shop="unisportstore.com", basis=SIZE),
    ]

    listing = build(_superseded_market() + own_size, BOOTS)[NIKE_SUPERSEDED]
    sized = build(_superseded_market() + own_size, BOOTS, basis=SIZE)[NIKE_SUPERSEDED]

    assert [r.ceiling for r in listing.rungs] == [90.0, 120.0, 140.0]
    assert listing.basis_note.startswith("listing price")
    assert sized.rung(CANT_MISS).evidence == "p10 of 100 daily own-size prices over 30 days"


@pytest.mark.parametrize(
    ("price", "rung"),
    [(85.0, CANT_MISS), (90.0, CANT_MISS), (119.0, GOOD), (140.0, NORMAL), (141.0, HIGH)],
)
def test_place_should_name_the_cheapest_rung_a_price_reaches(price: float, rung: str) -> None:
    ladder = build(_superseded_market(), BOOTS)[NIKE_SUPERSEDED]

    assert ladder.place(price).rung == rung


@pytest.mark.parametrize(
    ("rows", "shortfall"),
    [
        (
            [_rollup(SUPERFLY_10, {90.0: 20}), _rollup(VAPOR_16, {150.0: 20}, shop="b")],
            "40 daily prices (needs 50)",
        ),
        (
            [
                _rollup(SUPERFLY_10, {90.0: 60}, last=date(2026, 10, 20)),
                _rollup(VAPOR_16, {150.0: 60}, shop="b", last=date(2026, 10, 20)),
            ],
            "19 days of data (needs 28)",
        ),
        (
            [_rollup(SUPERFLY_10, {90.0: 60}), _rollup(SUPERFLY_10, {150.0: 60}, shop="b")],
            "1 boot model (needs 2)",
        ),
        ([_rollup(SUPERFLY_10, {90.0: 60}), _rollup(VAPOR_16, {150.0: 60})], "1 shop (needs 2)"),
    ],
)
def test_ladder_should_say_not_enough_data_below_each_floor(
    rows: list[Rollup], shortfall: str
) -> None:
    ladder = build(rows, BOOTS)[NIKE_SUPERSEDED]

    assert not ladder.enough_data and ladder.rungs == ()
    assert shortfall in ladder.reason
    assert ladder.place(50.0).rung == NOT_ENOUGH_DATA


def test_one_boot_under_its_legacy_key_and_another_soleplate_should_not_count_as_two() -> None:
    legacy = "nike/mercurial superfly/10/adult-flagship/fg/adult"
    ag = "nike/mercurial superfly/10/adult-flagship/ag/adult/unknown/unknown/unknown"
    rows = [
        _rollup(SUPERFLY_10, {90.0: 40}),
        _rollup(legacy, {120.0: 40}, shop="unisportstore.com"),
        _rollup(ag, {140.0: 40}, shop="voetbalshop.nl"),
    ]

    ladder = build(rows, BOOTS)[NIKE_SUPERSEDED]

    assert (ladder.enough_data, ladder.models) == (False, 1)
    assert "1 boot model (needs 2)" in ladder.reason


def test_classes_should_keep_generations_and_brands_apart_and_also_pool_them() -> None:
    superseded = classes_of(SUPERFLY_10, BOOTS)
    current = classes_of(SUPERFLY_11, BOOTS)

    assert superseded[0] == NIKE_SUPERSEDED
    assert current[0].status == "current"
    assert superseded[1] == current[1] == LadderClass("nike", "adult-flagship", ANY, "adult")
    assert superseded[3] == LadderClass(ALL_BRANDS, "adult-flagship", ANY, "adult")


def test_takedowns_should_be_laddered_by_rung() -> None:
    club = classes_of("nike/mercurial superfly/11/takedown/fg//unknown/unknown/club", BOOTS)[0]
    pro = classes_of("nike/mercurial superfly/11/takedown/fg//unknown/unknown/pro", BOOTS)[0]

    assert club.rung == "club" and pro.rung == "pro" and club != pro


def test_ladder_for_should_not_fall_back_to_a_broader_class() -> None:
    book = build(_superseded_market(), BOOTS)

    assert ladder_for(book, SUPERFLY_10, BOOTS) is book[NIKE_SUPERSEDED]
    assert ladder_for(book, SUPERFLY_11, BOOTS) is None


def test_build_should_use_only_the_requested_months() -> None:
    rows = _superseded_market() + [_rollup(SUPERFLY_10, {10.0: 500}, month="2025-10")]

    ladder = build(rows, BOOTS, months=trailing_months("2026-10", 6))[NIKE_SUPERSEDED]

    assert ladder.observations == 100 and ladder.rung(CANT_MISS).ceiling == 90.0


def test_trailing_months_should_cross_the_year_boundary() -> None:
    assert trailing_months("2027-02", 4) == ("2026-11", "2026-12", "2027-01", "2027-02")


def test_load_book_should_read_the_journals_stored_rollups(tmp_path: Path) -> None:
    write_rollups(tmp_path / "rollups", _superseded_market())

    book = load_book(tmp_path)

    assert book[NIKE_SUPERSEDED].rung(GOOD).ceiling == 120.0
    assert book[NIKE_SUPERSEDED].months == ("2026-10",)
