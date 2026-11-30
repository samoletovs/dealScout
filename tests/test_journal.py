"""Tests for the market journal: weekly events, sale-window comparison and the lesson."""

from __future__ import annotations

from datetime import date, timedelta

from dealscout import catalogue
from dealscout.journal import (
    SaleWindow,
    black_friday,
    black_friday_window,
    compare_window,
    first_sightings,
    generation_effect,
    new_lows,
    prior_from_rollups,
    render_lesson,
    shop_days,
    stock_changes,
    weeks,
)
from dealscout.marketlog import LISTING, SIZE, DailyPrice, rollups

BOOTS = catalogue.load("football_boots")
SHOP = "prodirectsport.ie"
SUPERFLY_10 = "nike/mercurial superfly/10/adult-flagship/fg/adult/unknown/unknown/unknown"
SUPERFLY_11 = "nike/mercurial superfly/11/adult-flagship/fg/adult/unknown/unknown/unknown"
START = date(2026, 9, 1)


def _row(
    day: int | date,
    price: float,
    *,
    url: str = "u1",
    key: str = SUPERFLY_10,
    shop: str = SHOP,
    stock: bool | None = None,
    basis: str = LISTING,
) -> DailyPrice:
    when = day if isinstance(day, date) else START + timedelta(days=day)
    return DailyPrice(
        day=when, url=url, source=shop, key=key, price=price, in_stock=stock, basis=basis
    )


def _series(prices: list[float], **kwargs) -> list[DailyPrice]:
    return [_row(i, p, **kwargs) for i, p in enumerate(prices)]


# ---------------------------------------------------------------------- markdown waves


def test_a_cut_should_be_more_than_two_percent_against_the_listings_previous_day() -> None:
    rows = (
        _series([100.0, 99.0], url="small")
        + _series([100.0, 90.0], url="cut")
        + _series([100.0, 110.0], url="up")
    )

    [day] = shop_days(rows)

    assert (day.cuts, day.raises, day.median_cut_pct) == (1, 1, 10.0)


def test_a_wave_should_need_both_a_share_of_listings_and_a_count() -> None:
    def market(cut: int, total: int) -> list[DailyPrice]:
        rows = []
        for i in range(total):
            rows += _series([100.0, 80.0 if i < cut else 100.0], url=f"u{i}")
        return rows

    assert shop_days(market(10, 100))[0].wave
    assert not shop_days(market(10, 101))[0].wave  # under 10% of what the shop listed
    assert not shop_days(market(9, 20))[0].wave  # 45%, but only nine listings


def test_a_partial_read_should_be_measured_against_the_listings_a_shop_usually_shows() -> None:
    # A shop that shows 200 listings is read at 30 one day, 12 of them cut: 40% of the
    # read, 6% of the shop. Pro:Direct, 11 Oct 2026: 18 cuts in a read of 116 of ~413.
    rows = []
    for i in range(200):
        prices = [100.0] * 7 + ([80.0 if i < 12 else 100.0] if i < 30 else [])
        rows += _series(prices, url=f"u{i}")

    [day] = shop_days(rows)

    assert (day.listed, day.usual, day.cuts, day.wave) == (30, 200, 12, False)


def test_a_day_with_half_as_many_raises_as_cuts_should_be_a_repricing_not_a_wave() -> None:
    # Pro:Direct, 2 Sep 2026: 62 cuts and 34 raises on one day.
    def market(raised: int) -> list[DailyPrice]:
        rows = []
        for i in range(100):
            after = 80.0 if i < 20 else 120.0 if i < 20 + raised else 100.0
            rows += _series([100.0, after], url=f"u{i}")
        return rows

    assert shop_days(market(10))[0].wave  # 20 cuts, 10 raises
    assert not shop_days(market(11))[0].wave  # 20 cuts, 11 raises


def test_cuts_first_seen_after_a_missed_read_should_name_the_previous_read() -> None:
    rows = [_row(d, 100.0 if d < 3 else 80.0, url=f"u{i}") for i in range(10) for d in (0, 1, 3)]

    [day] = shop_days(rows)
    text = render_lesson("2026-09", rows, rollups(rows), BOOTS)

    assert (day.day, day.since, day.wave) == (date(2026, 9, 4), date(2026, 9, 2), True)
    assert "| 4 Sep (since 2 Sep) | prodirectsport.ie | 10 |" in text


# ------------------------------------------------------------------------- price basis


def test_a_shop_starting_to_price_sizes_should_not_read_as_a_price_change() -> None:
    # A listing price is the cheapest size; a size's own price is dearer, never a raise.
    started = _series([100.0] * 12) + [_row(d, 130.0, basis=SIZE) for d in range(12, 15)]
    # And the other way: a listing price under an earlier own-size low is no new low.
    stopped = [_row(d, 130.0, basis=SIZE) for d in range(12)] + [_row(12, 100.0)]

    assert shop_days(started) == [] and new_lows(started) == []
    assert new_lows(stopped) == []


def test_a_listing_read_on_both_bases_should_count_once_a_day() -> None:
    # A shop that publishes per-size prices on its product pages gives a re-read listing
    # both a listing price and a size's own price on one day. One cut, not two.
    rows = []
    for i in range(10):
        rows += _series([100.0, 80.0], url=f"u{i}") + _series([120.0, 96.0], url=f"u{i}", basis=SIZE)

    [day] = shop_days(rows)

    assert (day.listed, day.cuts) == (10, 10)


def test_a_series_catching_up_on_a_counted_cut_should_not_count_it_again() -> None:
    # The listing price shows the cut on 3 Sep. The own-size price, read only on 1 and
    # 5 Sep, shows the same cut on 5 Sep: it is the same markdown, seen late.
    rows = _series([100.0, 100.0, 80.0, 80.0]) + [
        _row(0, 120.0, basis=SIZE),
        _row(4, 96.0, basis=SIZE),
    ]

    assert [(d.day, d.cuts) for d in shop_days(rows)] == [(date(2026, 9, 3), 1)]


def test_a_cut_on_the_own_size_price_should_count_when_the_listing_read_is_stale() -> None:
    # Read at a size's own price on most runs and at the listing price only now and then.
    # On 10 Sep the listing read of 1 Sep predates the cut counted on 5 Sep, so the day's
    # new markdown is read on the own-size price, against its read of 9 Sep.
    rows = (
        [_row(0, 100.0)]
        + [_row(d, 120.0 if d < 4 else 108.0, basis=SIZE) for d in range(9)]
        + [_row(9, 72.0), _row(9, 86.0, basis=SIZE)]
    )

    assert [(d.day, d.cuts, d.median_cut_pct) for d in shop_days(rows)] == [
        (date(2026, 9, 5), 1, 10.0),
        (date(2026, 9, 10), 1, 20.4),  # €108 to €86, not the stale listing read's €100 to €72
    ]


def test_a_listing_should_be_compared_once_and_on_one_basis_in_a_sale_window() -> None:
    window = SaleWindow("sale", date(2026, 9, 20), date(2026, 9, 21), date(2026, 9, 15))
    both = (
        _series([100.0] * 12, url="both")
        + [_row(date(2026, 9, 20), 100.0, url="both")]
        + _series([120.0] * 12, url="both", basis=SIZE)
        + [_row(date(2026, 9, 20), 100.0, url="both", basis=SIZE)]
    )
    # Listing prices before the sale, only a size's own price during it: nothing to compare.
    switched = _series([100.0] * 12, url="switched") + [
        _row(date(2026, 9, 20), 130.0, url="switched", basis=SIZE)
    ]

    result = compare_window(both + switched, window)

    assert (result.compared, result.same, result.new_low) == (1, 1, 0)


def test_stock_should_flip_across_a_change_of_price_basis() -> None:
    rows = [_row(0, 100.0, stock=True), _row(1, 130.0, stock=False, basis=SIZE)]

    [change] = stock_changes(rows)

    assert (change.kind, change.day) == ("out", date(2026, 9, 2))


# --------------------------------------------------------------------------- new lows


def test_a_new_low_should_need_ten_days_of_history_and_a_real_drop() -> None:
    early = _series([150.0] * 5 + [120.0])
    settled = _series([150.0] * 10 + [148.0, 140.0])

    assert new_lows(early) == []
    # €148 is within 2%, so it is not reported, but it is still the earlier low to beat.
    [low] = new_lows(settled)
    assert (low.price, low.previous_low, low.history_days) == (140.0, 148.0, 11)


def test_a_new_low_should_be_across_every_shop_selling_the_boot() -> None:
    rows = _series([150.0] * 12, url="a") + _series(
        [130.0] * 11 + [140.0], url="b", shop="voetbalshop.nl"
    )

    assert new_lows(rows) == []  # 140 at one shop is not below the boot's 130 at another


def test_an_older_rollups_low_should_still_be_the_low_to_beat() -> None:
    old = rollups([_row(date(2026, 6, d), 100.0) for d in range(1, 21)])
    prior = prior_from_rollups(old, START)

    [low] = new_lows(_series([120.0, 95.0]), prior=prior)

    assert (low.previous_low, low.previous_low_day) == (100.0, None)


def test_prior_history_should_count_a_day_seen_at_several_shops_once() -> None:
    shops = ["a", "b", "c", "d", "e"]
    old = rollups([_row(date(2026, 6, d), 150.0, url=s, shop=s) for d in (1, 2) for s in shops])

    prior = prior_from_rollups(old, START)

    assert prior[(SUPERFLY_10, LISTING)] == (150.0, 2)
    assert new_lows(_series([120.0]), prior=prior) == []  # two days of history, not ten


# ----------------------------------------------------------------------- in-size stock


def test_stock_changes_should_skip_days_that_stated_nothing() -> None:
    rows = [
        _row(0, 150.0, stock=True),
        _row(1, 150.0, stock=None),
        _row(2, 150.0, stock=False),
        _row(3, 150.0, stock=True),
    ]

    changes = stock_changes(rows)

    assert [(c.kind, c.day.day, c.previous_day.day) for c in changes] == [
        ("out", 3, 1),
        ("back", 4, 3),
    ]


# ------------------------------------------------------------------- first sightings


def test_first_sightings_should_skip_the_warm_up_and_flag_an_unknown_newer_generation() -> None:
    predator_28 = "adidas/predator/28/adult-flagship/fg/adult/unknown/unknown/unknown"
    rows = [
        _row(0, 150.0),
        _row(1, 280.0, url="p26", key=SUPERFLY_11),
        _row(20, 280.0, url="p28", key=predator_28),
    ]

    [sighting] = first_sightings(rows, BOOTS)

    assert (sighting.line, sighting.generation, sighting.day) == (
        "predator",
        "28",
        START + timedelta(days=20),
    )
    assert sighting.newer_than_catalogue and sighting.status == "unknown"


def test_a_successor_the_catalogue_expects_should_be_sighted_as_upcoming() -> None:
    # Predator 27 is Predator 26's expected successor (roadmap 1.3), so the catalogue knows
    # it as upcoming. Seen at a shop, it is still newer than every current generation.
    predator_27 = "adidas/predator/27/adult-flagship/fg/adult/unknown/unknown/unknown"
    rows = [_row(0, 150.0), _row(20, 280.0, url="p27", key=predator_27)]

    [sighting] = first_sightings(rows, BOOTS)

    assert (sighting.generation, sighting.status, sighting.newer_than_catalogue) == (
        "27",
        "upcoming",
        True,
    )


def test_first_sightings_should_ignore_a_generation_seen_in_older_rollups() -> None:
    rows = [_row(0, 150.0, url="x", key=SUPERFLY_11), _row(20, 150.0)]

    assert (
        first_sightings(rows, BOOTS, seen_before=frozenset({("nike", "mercurial superfly", "10")}))
        == []
    )


# ----------------------------------------------------------------------- sale windows


def test_black_friday_should_be_the_day_after_the_fourth_thursday() -> None:
    assert black_friday(2026) == date(2026, 11, 27)
    assert black_friday(2027) == date(2027, 11, 26)
    window = black_friday_window(2026)
    assert (window.start, window.end, window.baseline_end) == (
        date(2026, 11, 27),
        date(2026, 11, 28),
        date(2026, 11, 20),
    )


def test_compare_window_should_sort_listings_into_same_new_low_and_cheaper_before() -> None:
    window = SaleWindow("sale", date(2026, 9, 20), date(2026, 9, 21), date(2026, 9, 15))
    before = [100.0] * 12

    def listing(url: str, sale: float, history: list[float] = before) -> list[DailyPrice]:
        return _series(history, url=url) + [_row(date(2026, 9, 20), sale, url=url)]

    rows = (
        listing("same", 101.0)
        + listing("new", 90.0)
        + listing("dearer", 110.0)
        + listing("young", 50.0, history=[100.0] * 9)  # nine days of history: not compared
        + _series(before, url="gone")  # sold out before the sale: not in the sample
    )

    result = compare_window(rows, window)

    assert (result.compared, result.same, result.new_low, result.cheaper_before) == (3, 1, 1, 1)
    assert result.median_cheaper_pct == round(10 / 110 * 100, 1)


# ----------------------------------------------------------------- generation effect


def test_generation_effect_should_compare_the_newest_superseded_with_the_current() -> None:
    superfly_9 = "nike/mercurial superfly/9/adult-flagship/fg/adult/unknown/unknown/unknown"
    rows = (
        _series([150.0] * 30, url="sf10")
        + _series([300.0] * 30, url="sf11", key=SUPERFLY_11)
        + _series([60.0] * 30, url="sf9", key=superfly_9)  # discontinued: never the comparison
    )

    [gap] = generation_effect(rows, BOOTS)

    assert (gap.superseded, gap.superseded_median, gap.current, gap.current_median) == (
        "Superfly 10",
        150.0,
        "Superfly 11",
        300.0,
    )
    assert gap.gap_pct == 50.0
    assert generation_effect(rows, BOOTS, min_count=31) == []


def test_generation_effect_should_pool_only_listing_prices() -> None:
    rows = (
        _series([150.0] * 30, url="sf10")
        + _series([300.0] * 30, url="sf11", key=SUPERFLY_11)
        + [_row(d, 400.0, url="sf11-own", key=SUPERFLY_11, basis=SIZE) for d in range(40)]
    )

    [gap] = generation_effect(rows, BOOTS)

    assert (gap.current_median, gap.current_count) == (300.0, 30)


# ------------------------------------------------------------------------------ weeks


def test_weeks_should_cover_only_weeks_closed_by_the_given_day() -> None:
    rows = _series([150.0] * 14)  # Tue 1 Sep to Mon 14 Sep 2026

    closed = weeks(rows, BOOTS, through=date(2026, 9, 13))

    assert [w.name for w in closed] == ["2026-W36", "2026-W37"]
    assert [w.observed_days for w in closed] == [6, 7]


# ----------------------------------------------------------------------------- lesson


def _november(extra_after_month: bool = False) -> list[DailyPrice]:
    """30 listings at €150 from 1 to 19 Nov, then €120 to the end of the month."""
    first = date(2026, 11, 1)
    rows = [
        _row(first + timedelta(days=d), 150.0 if d < 19 else 120.0, url=f"l{i}")
        for i in range(30)
        for d in range(30)
    ]
    if extra_after_month:
        rows += [_row(date(2026, 12, 2), 50.0, url=f"l{i}") for i in range(30)]
    return rows


def test_lesson_should_compare_black_friday_and_state_its_method() -> None:
    rows = _november()

    text = render_lesson("2026-11", rows, rollups(rows), BOOTS)

    assert "## Black Friday 2026 against earlier lows" in text
    assert "Of 30 listings with 10+ days of history before 20 Nov" in text
    assert "## Method and caveats" in text
    assert "Survivorship" in text and "±2%" in text and "cheapest size" in text


def test_lesson_should_not_change_when_later_data_arrives() -> None:
    first = render_lesson("2026-11", _november(), rollups(_november()), BOOTS)

    later = render_lesson("2026-11", _november(True), rollups(_november(True)), BOOTS)

    assert later == first


def test_lesson_should_compare_with_the_same_month_last_year_when_the_record_has_it() -> None:
    this_year = _november()
    last_year = [
        DailyPrice(
            day=r.day - timedelta(days=365),
            url=r.url,
            source=r.source,
            key=r.key,
            price=r.price + 30,
            in_stock=None,
        )
        for r in this_year
    ]

    without = render_lesson("2026-11", this_year, rollups(this_year), BOOTS)
    with_record = render_lesson("2026-11", this_year, rollups(last_year + this_year), BOOTS)

    assert "Not in the record yet" in without
    row = "| all brands · adult flagship · superseded generation | €180 (n=900) | €150 (n=900) |"
    assert row in with_record, with_record
