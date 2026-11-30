"""Unit tests for the honest-discount reading (dealscout.discount)."""

from __future__ import annotations

from dealscout.discount import FAKE, GENUINE, NONE, UNVERIFIED, read_discount
from dealscout.models import PriorPrice, Product
from dealscout.pricehistory import PriceMemory


def _boot(price: float = 65.0, was: float | None = None, prior: PriorPrice | None = None) -> Product:
    return Product(
        title="Predator Elite Juniors Firm Ground Football Boots",
        category="football_boots",
        price=price,
        reference_price=was,
        currency="EUR",
        url="https://sd.example/predator",
        prior_price=prior,
    )


def _seen(usual: float, days: float = 42.0, enough: bool = True) -> PriceMemory:
    """Price memory whose listing reading says this listing usually sells at ``usual``."""
    listing = PriceMemory(
        observations=84, span_days=days, enough_history=enough, median=usual if enough else None
    )
    return PriceMemory(observations=84, span_days=days, enough_history=False, listing=listing)


def test_a_was_price_nothing_can_check_is_unverified_and_counts_for_nothing():
    reading = read_discount(_boot(was=300.0))

    assert reading.verdict == UNVERIFIED
    assert reading.markdown_pct is None


def test_our_log_should_expose_an_inflated_was_price():
    # Sports Direct's "€300" over a junior boot that has sold at €65 for six weeks.
    reading = read_discount(_boot(was=300.0), _seen(65.0))

    assert reading.verdict == FAKE
    assert reading.markdown_pct == 0.0


def test_our_log_should_find_a_markdown_the_shop_never_advertised():
    reading = read_discount(_boot(price=95.0), _seen(130.0))

    assert reading.verdict == GENUINE
    assert round(reading.markdown_pct) == 27


def test_a_price_not_below_the_shop_s_30_day_low_is_no_reduction_at_all():
    reading = read_discount(_boot(price=70.2, was=250.0, prior=PriorPrice(70.2)))

    assert reading.no_lawful_reduction is True
    assert reading.verdict == FAKE


def test_a_real_cut_is_genuine_even_when_its_was_price_overstates_it():
    reading = read_discount(_boot(price=70.0, was=260.0, prior=PriorPrice(100.0)))

    assert reading.verdict == GENUINE
    assert round(reading.legal_pct) == 30
    assert reading.claim_exceeds_prior is True  # the "-73%" headline would be misleading


def test_a_lawful_cut_our_longer_log_does_not_see_counts_only_as_far_as_both_agree():
    # Raised more than 30 days ago and then "cut": lawful against the 30-day low, but the
    # 60-day log has it back at its usual price.
    reading = read_discount(_boot(price=70.0, prior=PriorPrice(100.0)), _seen(72.0, days=60))

    assert round(reading.markdown_pct) == 3
    assert reading.basis == "its usual price here"


def test_only_the_legal_30_day_benchmark_is_read_as_the_prior_price():
    # Zalando's "median price" is a different benchmark, never L.
    reading = read_discount(_boot(was=120.0, prior=PriorPrice(100.0, benchmark="median")))

    assert reading.prior_low is None
    assert reading.verdict == UNVERIFIED


def test_a_thin_history_should_say_nothing():
    reading = read_discount(_boot(was=300.0), _seen(65.0, enough=False))

    assert reading.usual is None
    assert reading.verdict == UNVERIFIED


def test_no_claim_and_no_measured_markdown_is_simply_none():
    assert read_discount(_boot(), _seen(65.0)).verdict == NONE
