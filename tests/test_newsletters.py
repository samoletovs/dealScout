"""Unit tests for the newsletter parser (no live inbox)."""

from __future__ import annotations

import pytest

from dealscout.models import SaleEvent
from dealscout.newsletters import event_band, parse_newsletter, sale_phase

BRANDS = {"worse": ["Jack & Jones"], "basket": ["BOSS", "COS"], "better": ["Sunspel"]}
CONFIG = {"filters": {"min_brand_tier": "basket"}, "brands": BRANDS}

BOSS_EMAIL = (
    "BOSS <news@hugoboss.com>",
    "Summer Sale — up to 50% off shirts & knitwear",
    '<html><body>Enjoy <b>up to 50% off</b> shirts and knitwear. '
    '<a href="https://hugoboss.com/sale">Shop now</a></body></html>',
)


def test_parse_extracts_discount_categories_and_link():
    event = parse_newsletter(*BOSS_EMAIL)
    assert event is not None
    assert event.max_discount_pct == 50.0
    assert "shirt" in event.categories
    assert "knitwear" in event.categories
    assert event.brand == "BOSS"
    assert event.url == "https://hugoboss.com/sale"


def test_parse_returns_none_without_a_sale():
    event = parse_newsletter(
        "BOSS <news@hugoboss.com>",
        "New arrivals for spring",
        "<p>See the new collection</p>",
    )
    assert event is None


def test_event_band_must_look_for_deep_sale():
    assert event_band(parse_newsletter(*BOSS_EMAIL), CONFIG) == "must-look"


def test_event_band_good_for_moderate_sale():
    event = SaleEvent("COS", "30% off knitwear", 30.0, ("knitwear",), "http://x", "cos@x")
    assert event_band(event, CONFIG) == "good"


def test_event_band_skips_below_tier_brand():
    event = SaleEvent("Jack & Jones", "70% off everything", 70.0, ("tee",), "http://x", "jj@x")
    assert event_band(event, CONFIG) == "skip"


# --- which phase of its sale a brand is in (roadmap 3.3) --------------------------------


@pytest.mark.parametrize(
    ("subject", "body", "phase"),
    [
        # docs/market/04 §4: members and pre-sales open first.
        ("Members' pre-sale: up to 40% off", "", "early"),
        ("Early access to the sale starts tonight at 20:00", "", "early"),
        ("Members get early access from 18 Nov", "<p>Up to 40% off selected styles</p>", "early"),
        # "Up to X% off" on its own is the public sale.
        ("Summer Sale — up to 50% off shirts", "", "main"),
        # An extra cut on already-reduced stock is the late, second-stage markdown.
        ("Extra 20% off sale", "", "late"),
        ("Take an extra 30% off already reduced styles", "", "late"),
        ("Up to 50% + EXTRA10 over €90", "", "late"),
        ("Extra 10–50% on OUTLET", "", "late"),
        ("Members: +10% on reduced items", "", "late"),
        ("Final reductions: up to 70% off", "", "late"),
    ],
)
def test_sale_phase_reads_the_research_examples(subject, body, phase):
    assert sale_phase(subject, body).phase == phase


def test_a_members_extra_on_sale_stock_is_late_not_early():
    reading = sale_phase("Black Friday", "<p>Up to 40% off</p><p>Members get an extra 10% off sale items</p>")

    assert (reading.phase, reading.evidence) == ("late", "extra 10% off sale")


@pytest.mark.parametrize(
    ("subject", "body"),
    [
        # Run together, the banner and the "Shop the sale" button under it would read as
        # an extra cut on sale stock.
        ("New season", "<div>Extra 10% off your first order</div><div>Shop the sale</div>"),
        # The qualifier comes after the words that look like a late markdown.
        ("Outlet store opening: get an extra 10% off your first order", ""),
    ],
)
def test_a_sign_up_code_is_not_a_second_markdown(subject, body):
    assert sale_phase(subject, body).phase != "late"


def test_early_access_to_a_new_collection_is_not_an_early_sale():
    assert sale_phase("Get early access to our new collection", "<p>Sign up today</p>").phase == "unknown"


def test_parse_newsletter_records_the_phase_and_the_words_that_set_it():
    event = parse_newsletter("BOSS <news@hugoboss.com>", "Extra 20% off sale", "<p>Shop now</p>")

    assert (event.phase, event.phase_evidence) == ("late", "Extra 20% off sale")


def test_a_footer_offering_members_pre_sales_does_not_make_a_public_sale_early():
    body = "<p>Shop now</p><footer><p>Become a member for pre-sale access and free delivery.</p></footer>"

    assert sale_phase("Sale: up to 50% off", body).phase == "main"


def test_a_sale_link_in_the_navigation_does_not_make_new_collection_access_a_sale():
    body = "<table><tr><td>New In</td><td>Sale</td></tr></table><h1>The new collection</h1>"

    assert sale_phase("Get early access to our new collection", body).phase == "unknown"


@pytest.mark.parametrize(
    "subject",
    [
        "Extra 25% off – excludes sale",
        "Extra 20% off new-season styles, sale items excluded",
        "Take an extra 15% off everything except sale",
        "Extra 20% off all non-sale items",
        "Extra 25% off everything but sale",
    ],
)
def test_an_extra_discount_that_leaves_sale_stock_out_is_not_late(subject):
    assert sale_phase(subject, "").phase != "late"


@pytest.mark.parametrize(
    ("subject", "body"),
    [
        ("EXTRA 20% OFF", "<h1>Take an extra 20% off sale styles</h1>"),
        ("Extra 10% off", "<p>Up to 50% off + an extra 10% with code EXTRA10</p>"),
        ("Black Friday: up to 40% off", "<p>Up to 40% off</p><p>Members get an extra 10% off sale items</p>"),
    ],
)
def test_an_extra_cut_is_late_even_when_the_subject_quotes_a_figure(subject, body):
    assert sale_phase(subject, body).phase == "late"


@pytest.mark.parametrize(
    "footer",
    [
        "Join the club: 10% off your first order, early access and free returns.",
        "Not a member? Sign up for early access to the sale.",
    ],
)
def test_a_membership_pitch_in_the_footer_does_not_make_a_public_sale_early(footer):
    body = f"<h1>Up to 50% off everything</h1><footer><p>{footer}</p></footer>"

    assert sale_phase("Black Friday is here", body).phase == "main"
