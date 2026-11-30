"""The per-person wardrobe judge (dealscout.wardrobe)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from dealscout.landedcost import LandedCost
from dealscout.models import Product, SizeOffer
from dealscout.wardrobe import (
    AVOIDED,
    CURRENCY,
    FABRIC,
    LOGO,
    NO_BAND,
    NOT_YOURS,
    OVER_NEED,
    PRICE,
    SIZE,
    Need,
    Person,
    Rules,
    judge,
)

TODAY = date(2026, 12, 1)
RULES = Rules(
    natural_fibre_min=0.70,
    must_buy={"knitwear": 50.0, "trousers": 45.0},
    good_offer={"knitwear": 85.0, "trousers": 70.0},
    never_above={"knitwear": 130.0, "trousers": 100.0},
)
HIM = Person(favourites=("Qbrand",), avoid=("Zbrand",), sizes={"knitwear": "M-L", "trousers": "W32 L34"})


def _jumper(price: float = 45.0, **changes) -> Product:
    product = Product(
        title="Qbrand Merino Crew", category="knitwear", price=price, reference_price=None,
        currency="EUR", url="https://shop.example.com/products/merino", brand="Qbrand",
        source="shop.example.com", materials={"wool": 1.0}, sizes=frozenset({"M"}), sizes_known=True,
        size_offers=(SizeOffer("S", price, False), SizeOffer("M", price, True)),
    )
    return replace(product, **changes)


def _dress(price: float = 70.0, **changes) -> Product:
    return _jumper(price, title="Linen dress", category="dress", brand="Dbrand", materials={"linen": 1.0},
                   sizes=frozenset({"38"}), size_offers=(SizeOffer("38", price, True),), **changes)


def test_a_favourite_wool_jumper_in_his_size_under_the_must_buy_band_is_a_must_buy():
    found = judge(_jumper(), HIM, RULES, today=TODAY)

    assert (found.keep, found.band, found.sizes, found.fabric, found.favourite) == (
        True, "must-buy", ("M",), "pass", True,
    )


@pytest.mark.parametrize(
    ("product", "reason"),
    [
        (_jumper(brand="Zbrand", title="Zbrand Merino Crew"), AVOIDED),
        (_jumper(has_big_logo=True), LOGO),
        (_jumper(materials={"wool": 0.3, "acrylic": 0.7}), FABRIC),
        (_jumper(sizes=frozenset(), size_offers=(SizeOffer("M", 45.0, False),)), SIZE),
        (_jumper(category="shirt_casual"), NOT_YOURS),
        (_jumper(price=90.0, size_offers=(SizeOffer("M", 90.0, True),)), PRICE),
        (_jumper(currency="GBP"), CURRENCY),
    ],
    ids=["avoided-brand", "big-logo", "fabric-below-threshold", "sold-out-in-size", "no-size-for-category",
         "regular-price", "foreign-currency"],
)
def test_each_rule_rejects_with_its_reason(product, reason):
    found = judge(product, HIM, RULES, today=TODAY)

    assert (found.keep, found.reason) == (False, reason)


def test_an_unstated_fabric_is_verified_on_click_never_rejected_and_never_must_buy():
    found = judge(_jumper(materials={}), HIM, RULES, today=TODAY)

    assert (found.keep, found.fabric, found.band) == (True, "unknown", "good")
    assert found.unknowns == ("fabric",)


def test_an_unstated_size_is_verified_on_click_and_never_must_buy():
    found = judge(_jumper(sizes=frozenset(), sizes_known=False, size_offers=()), HIM, RULES, today=TODAY)

    assert (found.keep, found.size_state, found.band) == (True, "unknown", "good")


def test_the_shops_was_price_never_moves_the_score():
    honest = judge(_jumper(), HIM, RULES, today=TODAY)
    claim = (SizeOffer("S", 45.0, False, 300.0), SizeOffer("M", 45.0, True, 300.0))
    inflated = judge(_jumper(reference_price=300.0, size_offers=claim), HIM, RULES, today=TODAY)

    assert inflated.score == honest.score
    assert inflated.reading.claimed_was == 300.0


def test_a_womens_category_without_a_need_has_no_band():
    her = Person(sizes={"dress": "38"})

    found = judge(_dress(), her, RULES, today=TODAY)

    assert (found.keep, found.reason) == (False, NO_BAND)
    assert found.reasons == ("no band, shown only if it matches a need",)


def test_a_womens_category_is_priced_against_her_needs_max_price():
    her = Person(sizes={"dress": "38"}, needs=(Need("linen dress", category="dress", max_price=80.0),))

    assert judge(_dress(70.0), her, RULES, today=TODAY).band == "need"
    assert judge(_dress(90.0), her, RULES, today=TODAY).reason == OVER_NEED


def _plus_delivery(fee: float):
    def quote(product: Product) -> LandedCost:
        total = product.price + fee
        return LandedCost(floor=total, total=total, parts=(("goods", product.price), ("delivery", fee)))

    return quote


def test_a_needs_limit_is_checked_against_the_delivered_price_when_it_is_known():
    her = Person(needs=(Need("linen dress", category="dress", size="38", max_price=80.0),))

    assert judge(_dress(75.0), her, RULES, today=TODAY, delivered=_plus_delivery(13.0)).reason == OVER_NEED


def test_the_delivered_price_is_the_members_own_sizes_not_the_listings_cheapest():
    # S is sold out at €40, so the listing reads €40; XL, the size he would buy, is €75.
    offers = (SizeOffer("S", 40.0, False), SizeOffer("XL", 75.0, True))
    jumper = _jumper(40.0, sizes=frozenset({"XL"}), size_offers=offers)
    him = Person(needs=(Need("wool jumper", category="knitwear", size="XL", max_price=70.0),))

    found = judge(jumper, him, RULES, today=TODAY, delivered=_plus_delivery(11.0))

    assert found.reason == OVER_NEED
    assert found.reasons == ("€86 is over your €70 for wool jumper",)


def test_a_need_raises_priority_more_as_its_deadline_nears():
    later = Person(sizes=HIM.sizes, needs=(Need("jumper", category="knitwear", deadline=date(2027, 6, 1)),))
    soon = Person(sizes=HIM.sizes, needs=(Need("jumper", category="knitwear", deadline=date(2026, 12, 5)),))
    plain = Person(sizes=HIM.sizes)

    scores = [judge(_jumper(), p, RULES, today=TODAY).score for p in (plain, later, soon)]

    assert scores == sorted(scores) and len(set(scores)) == 3


def test_a_need_that_names_a_fibre_does_not_match_a_garment_stated_in_another():
    him = Person(needs=(Need("wool jumper", category="knitwear", size="M"),))

    assert judge(_jumper(materials={"cotton": 1.0}), him, RULES, today=TODAY).reason == NOT_YOURS
    assert judge(_jumper(), him, RULES, today=TODAY).need is not None


def test_a_passed_deadline_no_longer_counts():
    him = Person(needs=(Need("jumper", category="knitwear", size="M", deadline=date(2026, 11, 1)),))

    assert judge(_jumper(), him, RULES, today=TODAY).reason == NOT_YOURS


def test_brands_are_matched_however_they_are_typed():
    him = Person(favourites=("APC",), sizes={"knitwear": "M"})

    assert judge(_jumper(brand="A.P.C.", title="A.P.C. Merino Crew"), him, RULES, today=TODAY).favourite


def test_config_supplies_the_fibre_threshold_and_the_bands():
    rules = Rules.from_config({
        "filters": {"natural_fibre_min": 0.7, "reject_big_wordmarks": True},
        "deal": {"must_buy": {"knitwear": 50}, "good_offer": {"knitwear": 85}, "never_above": {"knitwear": 130}},
    })

    assert (rules.natural_fibre_min, rules.must_buy, rules.has_bands("knitwear"), rules.has_bands("dress")) == (
        0.7, {"knitwear": 50.0}, True, False,
    )
