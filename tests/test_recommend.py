"""Tests for the buy / wait / watch recommender: every branch, each reason citing its evidence."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from dealscout import catalogue
from dealscout.discount import DiscountReading
from dealscout.ladder import build
from dealscout.landedcost import ImportTerms, quote
from dealscout.marketdata import Provenance
from dealscout.marketlog import LISTING, SIZE, Rollup
from dealscout.models import Hunt, Product, SizeOffer
from dealscout.pricehistory import PriceMemory
from dealscout.recommend import (
    BUY,
    HIGH,
    LOW,
    MEDIUM,
    NONE,
    WAIT,
    WATCH,
    Budget,
    Signals,
    StockDepth,
    SuccessorNews,
    read_ladder,
    recommend,
    relevant_windows,
)
from dealscout.salecalendar import Depth, Entry

BOOTS = catalogue.load("football_boots")
TODAY = date(2026, 12, 1)
SF11 = "nike/mercurial superfly/11/adult-flagship/fg/adult/unknown/unknown/unknown"
V17 = "nike/mercurial vapor/17/adult-flagship/fg/adult/unknown/unknown/unknown"
SF10 = "nike/mercurial superfly/10/adult-flagship/fg/adult/unknown/unknown/unknown"
V16 = "nike/mercurial vapor/16/adult-flagship/ag/adult/unknown/unknown/unknown"
UNCLASSIFIED = "https://shop.example/a-boot-nobody-could-classify"


def _rollup(key: str, prices: dict[float, int], shop: str, basis: str = LISTING) -> Rollup:
    values = sorted(prices)
    return Rollup(
        month="2026-10",
        key=key,
        shop=shop,
        count=sum(prices.values()),
        days=31,
        listings=1,
        low=values[0],
        median=values[len(values) // 2],
        high=values[-1],
        first_day=date(2026, 10, 1),
        last_day=date(2026, 10, 31),
        prices=tuple(sorted(prices.items())),
        basis=basis,
    )


def _books() -> dict:
    """Current Nike adult flagships at €200–260 (p10 200, p25 210, p50 230); superseded
    ones at €90–180 (p10 90, p25 120, p50 140). 100 daily listing prices each."""
    rows = [
        _rollup(SF11, {200.0: 20, 230.0: 20, 260.0: 20}, "prodirectsport.ie"),
        _rollup(V17, {210.0: 20, 250.0: 20}, "unisportstore.com"),
        _rollup(SF10, {90.0: 10, 120.0: 15, 140.0: 25}, "prodirectsport.ie"),
        _rollup(V16, {150.0: 25, 180.0: 25}, "unisportstore.com"),
    ]
    return {LISTING: build(rows, BOOTS), SIZE: build([], BOOTS)}


def _entry(
    id: str,
    start: date,
    end: date | None = None,
    *,
    market: str = "EU",
    depth: tuple[float, float] | None = (20.0, 50.0),
    says: str = "usual ladder: −20…30% first, −40…50% later",
    evidence: str = "V",
    rule: str = "",
) -> Entry:
    low, high = depth if depth else (None, None)
    return Entry(
        id=id,
        name=id.replace("-", " ").title(),
        market=market,
        categories=("all",),
        depth=Depth(low, high, says if depth else "depth not recorded"),
        provenance=Provenance("https://example.com/calendar", evidence, date(2026, 11, 29)),
        rule=rule,
        days=1,
        dates=() if rule else ((start, end or start),),
    )


def _signals(price: float, key: str = SF10, **changes) -> Signals:
    books = changes.pop("books", _books())
    basis = changes.pop("price_basis", LISTING)
    defaults = dict(
        price=price,
        today=TODAY,
        category="football_boots",
        price_basis=basis,
        ladder=read_ladder(price, basis, books, key, BOOTS),
    )
    defaults.update(changes)
    return Signals(**defaults)


def _codes(recommendation) -> list[str]:
    return [reason.code for reason in recommendation.reasons]


def _memory(price: float, *, low: float, median: float, days: float = 60.0, listing=None) -> PriceMemory:
    return PriceMemory(
        observations=120,
        span_days=days,
        enough_history=True,
        low=low,
        median=median,
        high=max(price, median),
        is_lowest=price <= low,
        above_low=max(0.0, price - low),
        above_median=price - median,
        listing=listing,
    )


SCARCE = StockDepth(asked=True, wanted=True, in_stock=2, listed=9)
PLENTY = StockDepth(asked=True, wanted=True, in_stock=8, listed=9)


# --- BUY on the ladder ------------------------------------------------------------------


def test_a_price_at_the_cant_miss_rung_should_be_a_buy_citing_its_percentile():
    rec = recommend(_signals(85.0))

    assert rec.action == BUY
    assert rec.reasons[0].code == "ladder"
    assert rec.reasons[0].says == "can't-miss rung (p10 of 100 daily prices over 30 days)"
    assert "p10 of 100 daily listing prices over 30 days" in rec.reasons[0].evidence
    assert rec.reasons[0].confidence == MEDIUM


def test_a_cant_miss_price_should_be_bought_rather_than_held_for_black_friday():
    black_friday = _entry("black-friday", TODAY, rule="black-friday", depth=(8, 25.5))
    today = date(2027, 11, 10)
    windows = relevant_windows([black_friday], today, "football_boots", "IE")

    rec = recommend(_signals(85.0, today=today, windows=windows))

    assert rec.action == BUY
    assert _codes(rec)[:2] == ["ladder", "black-friday"]
    assert "68% of 556 boots" in rec.reasons[1].says
    assert rec.reasons[1].confidence == LOW


def test_a_good_rung_price_with_the_wanted_size_nearly_gone_should_lead_with_both():
    rec = recommend(_signals(115.0, stock=SCARCE))

    assert rec.action == BUY
    assert _codes(rec)[:2] == ["ladder", "stock"]
    assert rec.line() == (
        "Buy now: good rung (p25 of 100 daily prices over 30 days); "
        "only 2 of 9 sizes left, yours among them"
    )


# --- WAIT for a dated sale, or not --------------------------------------------------------


def test_a_normal_price_should_wait_for_a_sale_ahead_whose_usual_depth_can_reach_the_good_rung():
    rebajas = _entry("es-rebajas", date(2027, 1, 7), date(2027, 2, 28), market="ES")
    windows = relevant_windows([rebajas], TODAY, "football_boots", "ES")

    rec = recommend(_signals(135.0, windows=windows))

    assert rec.action == WAIT
    assert rec.until_date == date(2027, 1, 7)
    assert rec.alert_at == 120.0
    assert _codes(rec)[:2] == ["ladder", "next-sale"]
    assert rec.headline.startswith("Wait until Es Rebajas")


def test_a_sale_in_another_country_should_not_be_waited_for():
    soldes = _entry("fr-soldes", date(2027, 1, 13), date(2027, 2, 9), market="FR")
    windows = relevant_windows([soldes], TODAY, "football_boots", "LV")

    rec = recommend(_signals(135.0, windows=windows))

    assert windows == ()
    assert rec.action == WATCH
    assert rec.alert_at == 120.0


def test_black_friday_should_never_be_the_sale_a_boot_waits_for():
    black_friday = _entry("black-friday", TODAY, rule="black-friday", depth=(8, 25.5))
    today = date(2027, 11, 10)
    windows = relevant_windows([black_friday], today, "football_boots", "IE")

    rec = recommend(_signals(135.0, today=today, windows=windows))

    assert rec.action == WATCH
    assert "black-friday" in _codes(rec)


def test_a_sale_too_shallow_to_reach_the_alert_price_should_be_watched_not_waited_for():
    shallow = _entry("small-sale", date(2026, 12, 20), depth=(5.0, 10.0), says="−5…10%")
    windows = relevant_windows([shallow], TODAY, "football_boots", "IE")

    rec = recommend(_signals(170.0, windows=windows))

    assert rec.action == WATCH
    assert rec.reasons[1].says == "next: Small Sale, 20 Dec, usually −5…10%, not enough to reach €120"


def test_a_listing_that_has_held_its_price_should_be_watched_even_with_a_sale_ahead():
    rebajas = _entry("lv-sale", date(2027, 1, 7), date(2027, 2, 28), market="LV")
    held = _memory(135.0, low=135.0, median=135.0, days=60)
    memory = _memory(135.0, low=120.0, median=135.0, listing=held)
    windows = relevant_windows([rebajas], TODAY, "football_boots", "LV")

    rec = recommend(_signals(135.0, windows=windows, memory=memory, country="LV"))

    assert rec.action == WATCH
    assert _codes(rec)[:2] == ["ladder", "held-price"]
    assert "€135 here for 60 days" in rec.reasons[1].says
    assert "113 tracked listed prices" in rec.reasons[1].evidence


# --- the successor watch -----------------------------------------------------------------

NEWS = SuccessorNews("Superfly 12", "Superfly 11", date(2026, 12, 3), "inferred", "https://example.com/nike")


def _successor_signals(price: float, **changes) -> Signals:
    books = _books()
    changes.setdefault(
        "superseded", read_ladder(price, LISTING, books, SF11, BOOTS, status="superseded")
    )
    return _signals(price, SF11, successor=NEWS, books=books, **changes)


def test_a_seen_successor_should_mean_waiting_for_the_clearance_when_above_the_superseded_ladder():
    rec = recommend(_successor_signals(200.0))

    assert rec.action == WAIT
    assert rec.until == "Superfly 11 clears"
    assert rec.alert_at == 120.0
    assert rec.line() == (
        "Wait until Superfly 11 clears: successor Superfly 12 seen 3 Dec 2026; "
        "superseded Nike adult flagships cleared at ≤ €90 (p10)"
    )


def test_a_seen_successor_with_no_superseded_ladder_should_cite_the_generation_lesson_and_name_no_price():
    rec = recommend(_successor_signals(200.0, superseded=None))

    assert rec.action == WAIT
    assert _codes(rec)[:2] == ["successor", "generation"]
    assert rec.alert_at is None
    assert "36–60%" in rec.reasons[1].says


def test_a_price_already_at_the_superseded_good_rung_should_be_bought_despite_the_successor():
    rec = recommend(_successor_signals(115.0))

    assert rec.action == BUY
    assert rec.reasons[0].code == "superseded"


def test_a_deadline_inside_the_clearance_horizon_should_take_the_wait_away_and_buy_if_acceptable():
    rec = recommend(_successor_signals(200.0, deadline=TODAY + timedelta(days=30)))

    assert rec.action == BUY
    assert _codes(rec)[: rec.decided_by] == ["deadline", "ladder"]
    assert rec.reasons[0].confidence == HIGH


def test_a_deadline_that_rules_out_the_clearance_should_not_make_a_dear_price_a_buy():
    # €255 is above the current ladder's median: without the successor it is watched, and
    # a successor (prices about to fall) must not make the advice keener to buy.
    rec = recommend(_successor_signals(255.0, deadline=TODAY + timedelta(days=30)))

    assert rec.action == WATCH
    assert rec.alert_at == 210.0
    assert _codes(rec)[: rec.decided_by] == ["ladder", "deadline"]


def test_a_scarce_wanted_size_at_an_acceptable_price_should_not_wait_for_a_clearance():
    rec = recommend(_successor_signals(200.0, stock=SCARCE))

    assert rec.action == BUY
    assert _codes(rec)[:3] == ["stock", "ladder", "successor"]


def test_a_scarce_wanted_size_should_be_named_as_the_risk_of_waiting():
    rec = recommend(_successor_signals(250.0, stock=SCARCE))

    assert rec.action == WAIT
    stock = next(r for r in rec.reasons if r.code == "stock")
    assert stock.says.endswith("it may sell out first")


# --- deadlines ---------------------------------------------------------------------------


def test_a_deadline_before_the_sale_should_rule_out_waiting_for_it():
    rebajas = _entry("es-rebajas", date(2027, 1, 7), date(2027, 2, 28), market="ES")
    windows = relevant_windows([rebajas], TODAY, "football_boots", "ES")

    rec = recommend(_signals(135.0, windows=windows, deadline=date(2027, 1, 10)))

    assert rec.action == WATCH
    assert rec.alert_at == 120.0
    assert rec.reasons[1].says == "needed by 10 Jan 2027: Es Rebajas starts too late"


def test_a_deadline_that_has_passed_should_decide_nothing():
    rec = recommend(_signals(170.0, deadline=TODAY - timedelta(days=90)))

    assert rec.action == WATCH
    deadline = next(r for r in rec.reasons if r.code == "deadline")
    assert deadline.says == "needed by 2 Sep 2026, which has passed"
    assert deadline.leans == ""


def test_a_bare_ceiling_should_never_become_an_alert_above_todays_price():
    rebajas = _entry("es-rebajas", date(2027, 1, 7), date(2027, 2, 28), market="ES")
    windows = relevant_windows([rebajas], TODAY, "football_boots", "ES")

    rec = recommend(_signals(120.0, UNCLASSIFIED, budget=Budget(never_above=150.0), windows=windows))

    assert rec.action == WATCH
    assert rec.alert_at is None


def test_a_deadline_far_after_the_sale_should_leave_the_wait_alone():
    rebajas = _entry("es-rebajas", date(2027, 1, 7), date(2027, 2, 28), market="ES")
    windows = relevant_windows([rebajas], TODAY, "football_boots", "ES")

    rec = recommend(_signals(135.0, windows=windows, deadline=date(2027, 3, 1)))

    assert rec.action == WAIT


def test_a_deadline_days_away_should_buy_rather_than_watch():
    rec = recommend(_signals(170.0, deadline=TODAY + timedelta(days=5)))

    assert rec.action == BUY
    assert rec.reasons[0].says.startswith("needed by 6 Dec 2026")


# --- the household budget ------------------------------------------------------------------


def test_a_sold_out_wanted_size_should_be_watched_whatever_the_price():
    rec = recommend(_signals(85.0, stock=StockDepth(asked=True, wanted=False, in_stock=4)))

    assert rec.action == WATCH
    assert rec.reasons[0].says == "your size is sold out here"
    assert rec.alert_at is None


def test_a_price_over_the_household_ceiling_should_be_watched_at_the_lower_of_rung_and_ceiling():
    rec = recommend(_signals(135.0, budget=Budget(never_above=100.0)))

    assert rec.action == WATCH
    assert rec.reasons[0].says == "over your ceiling (€100)"
    assert rec.alert_at == 100.0


def test_without_a_ladder_the_household_must_buy_price_should_decide():
    rec = recommend(_signals(65.0, UNCLASSIFIED, budget=Budget(70.0, 100.0, 100.0)))

    assert rec.action == BUY
    assert _codes(rec)[:2] == ["budget", "ladder"]
    assert rec.reasons[1].says == "price ladder: not enough data: the boot's tier is not known"
    assert rec.reasons[1].confidence == NONE


def test_without_a_ladder_a_good_offer_should_be_watched_at_the_must_buy_price():
    rec = recommend(_signals(90.0, UNCLASSIFIED, budget=Budget(70.0, 100.0, 100.0)))

    assert rec.action == WATCH
    assert rec.alert_at == 70.0
    assert rec.reasons[0].says == "within your good-offer price (€100), not yet your must-buy (€70)"


def test_without_a_ladder_a_good_offer_in_a_nearly_gone_size_should_be_bought():
    rec = recommend(_signals(90.0, UNCLASSIFIED, budget=Budget(70.0, 100.0, 100.0), stock=SCARCE))

    assert rec.action == BUY
    assert _codes(rec)[:2] == ["budget", "stock"]


def test_without_a_ladder_the_lowest_price_this_boot_has_had_anywhere_should_be_a_buy():
    memory = _memory(95.0, low=95.0, median=120.0, days=45)

    rec = recommend(_signals(95.0, UNCLASSIFIED, memory=memory))

    assert rec.action == BUY
    assert rec.reasons[0].says == "cheapest this boot has been in 45 days, all shops, below its usual €120"


def test_with_nothing_known_the_answer_should_be_watch_with_no_invented_price():
    rec = recommend(Signals(price=95.0, today=TODAY))

    assert rec.action == WATCH
    assert rec.alert_at is None
    assert rec.headline == "Watch"
    assert rec.reasons[0].says == "price ladder: not enough data (no market data)"


def test_an_uncapped_hunt_should_not_count_an_infinite_band_as_a_budget():
    hunt = Hunt(id="boots", must_buy=70.0, good_offer=float("inf"))

    assert Budget.from_hunt(hunt) == Budget(must_buy=70.0)
    assert Budget.from_hunt(Hunt(id="open")) is None


# --- the ladder reading --------------------------------------------------------------------


def test_a_size_price_should_fall_back_to_the_listing_ladder_and_say_so():
    reading = read_ladder(85.0, SIZE, _books(), SF10, BOOTS)

    assert reading.rung == "cant-miss"
    assert reading.basis == LISTING and reading.price_basis == SIZE
    assert "tends to understate a deal" in reading.basis_note


def test_a_class_priced_above_its_whole_rrp_band_should_read_as_not_enough_data():
    # Adult "Vini Jr" Elites at €280, keyed as junior before the catalogue knew the name.
    junior = "nike/mercurial vapor/17/junior-flagship/fg/junior/unknown/unknown/unknown"
    other = "nike/mercurial superfly/11/junior-flagship/fg/junior/unknown/unknown/unknown"
    rows = [
        _rollup(junior, {280.0: 40, 150.0: 10}, "prodirectsport.ie"),
        _rollup(other, {280.0: 50}, "unisportstore.com"),
    ]

    reading = read_ladder(150.0, LISTING, {LISTING: build(rows, BOOTS)}, junior, BOOTS)

    assert reading.rung == "not-enough-data"
    assert reading.reason == (
        "not enough data: its usual price (€280) is above a junior flagship's whole RRP band "
        "(€110–€175), so the class holds boots logged under the wrong identity"
    )


def test_black_friday_already_past_should_not_be_cited():
    cyber_monday = _entry("cyber-monday", TODAY, rule="cyber-monday", depth=None)
    today = date(2026, 11, 30)  # Cyber Monday itself
    windows = relevant_windows([cyber_monday], today, "football_boots", "IE")

    rec = recommend(_signals(85.0, today=today, windows=windows))

    assert "black-friday" not in _codes(rec)


def test_a_listing_price_should_never_borrow_the_own_size_ladder():
    books = {LISTING: build([], BOOTS), SIZE: _books()[LISTING]}

    reading = read_ladder(85.0, LISTING, books, SF10, BOOTS)

    assert reading.rung == "not-enough-data"


# --- stock, discounts, delivery and the calendar -------------------------------------------


def test_stock_depth_should_count_sizes_and_call_a_broken_run_scarce():
    boot = Product(
        title="boot",
        category="football_boots",
        price=90.0,
        reference_price=None,
        currency="EUR",
        url="https://shop.example/b",
        sizes=frozenset({"37.5", "44"}),
        sizes_known=True,
        size_offers=tuple(
            SizeOffer(s, 90.0, s in {"37.5", "44"}) for s in ("37.5", "38", "39", "40", "44")
        ),
    )

    depth = StockDepth.of(boot, ["37.5"])

    assert depth == StockDepth(asked=True, wanted=True, in_stock=2, listed=5)
    assert depth.scarce
    assert not StockDepth(asked=True, wanted=True, in_stock=3, listed=4).scarce


def test_a_price_not_below_the_shops_own_30_day_low_should_be_said_to_be_no_reduction():
    reading = DiscountReading(price=70.2, claimed_was=250.0, prior_low=70.2)

    rec = recommend(_signals(70.2, discount=reading))

    prior = next(r for r in rec.reasons if r.code == "prior-price")
    claim = next(r for r in rec.reasons if r.code == "discount")
    assert prior.says == "not a reduction: not below the shop's 30-day low €70.20"
    assert claim.says == "the shop says “was €250”: not a real markdown"
    assert claim.confidence == HIGH


def test_an_unknown_delivered_price_should_read_not_enough_data():
    cost = quote(95.0, shipping=12.0, terms=ImportTerms(zone="non-EU"), on=TODAY)

    rec = recommend(_signals(85.0, delivered=cost))

    delivered = next(r for r in rec.reasons if r.code == "delivered")
    assert delivered.says.startswith("delivered price unknown")
    assert delivered.confidence == NONE


def test_a_leaked_calendar_window_should_carry_low_confidence():
    leak = _entry("leaked-sale", date(2027, 1, 7), market="EU", evidence="L")
    windows = relevant_windows([leak], TODAY, "football_boots", "IE")

    rec = recommend(_signals(135.0, windows=windows))

    assert rec.action == WAIT
    assert rec.reasons[1].confidence == LOW


def test_a_recommendation_should_serialise_to_json_with_every_reason():
    rec = recommend(_successor_signals(200.0))

    data = json.loads(json.dumps(rec.to_dict()))

    assert data["action"] == "wait"
    assert data["alert_at"] == 120.0
    assert data["reasons"][0]["code"] == "successor"
    assert {"code", "says", "confidence", "evidence", "source", "leans"} <= set(data["reasons"][0])


@pytest.mark.parametrize("price", [85.0, 135.0, 200.0])
def test_every_reason_should_carry_a_known_confidence(price):
    rec = recommend(_successor_signals(price, stock=SCARCE, budget=Budget(70.0, 100.0, 300.0)))

    assert {r.confidence for r in rec.reasons} <= {HIGH, MEDIUM, LOW, NONE}
