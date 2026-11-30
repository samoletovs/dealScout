"""Delivered cost to Latvia, including customs from outside the EU (pure, no network).

The fixture is the worked example in docs/market/02 §7.2: a €100 shoe lands at about
€111.6 from Germany, €125 + clearance from the UK and €163 + clearance from the US.
Every condition on the €3 flat duty gets its own test, because each is easy to drop.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from dealscout.landedcost import ImportTerms, quote, stale, validate
from dealscout.marketdata import load_yaml

ON = date(2026, 12, 1)  # after the €3 flat duty (1 Jul 2026) and the €2 fee (1 Nov 2026)
UK = ImportTerms(zone="non-EU", route="ioss", price_vat=0.20, origin="UK")
US = ImportTerms(zone="non-EU", route="postal", origin="US")


def _part(landed, name: str) -> float:
    return dict(landed.parts).get(name, 0.0)


# --- the worked example --------------------------------------------------------------


def test_a_german_shoe_lands_at_the_worked_example_figure():
    landed = quote(100, shipping=9.90, terms=ImportTerms(zone="EU", price_vat=0.19), on=ON)

    assert landed.total == pytest.approx(111.58, abs=0.01)


def test_a_uk_shoe_lands_at_125_plus_a_clearance_fee_nobody_stated():
    landed = quote(100, shipping=15, terms=UK, on=ON)

    assert landed.total is None
    assert landed.floor == pytest.approx(125.03, abs=0.01)
    assert landed.unknowns == ("clearance fee",)
    assert landed.phrase() == "≈€125 + clearance fee"


def test_a_us_shoe_lands_at_163_plus_a_clearance_fee_nobody_stated():
    landed = quote(100, shipping=30, terms=US, on=ON)

    assert landed.floor == pytest.approx(163.35, abs=0.01)
    assert landed.unknowns == ("clearance fee",)


def test_a_stated_clearance_fee_completes_the_delivered_price():
    landed = quote(100, shipping=30, terms=replace(US, clearance_fee=10.0), on=ON)

    assert landed.total == pytest.approx(173.35, abs=0.01)
    assert landed.phrase() == "€173"


def test_the_us_break_even_example_lands_where_the_research_says():
    # "A €68 US item, for example, lands at about €124.6 and loses to Germany's €111.6."
    assert quote(68, shipping=30, terms=US, on=ON).floor == pytest.approx(124.63, abs=0.01)


def test_a_quote_lists_every_condition_it_relied_on():
    text = " ".join(quote(100, shipping=15, terms=UK, on=ON).assumptions)

    assert "UK VAT (20%) taken off" in text
    assert "€3 flat duty per tariff line" in text and "IOSS" in text and "€150" in text
    assert "1 Jul 2026 – 1 Jul 2028" in text
    assert "€2 EU handling fee per declaration line" in text
    assert "21% Latvian VAT on goods + delivery + duty + fee" in text
    assert "clearance fee unknown" in text


# --- the €3 flat duty, conditions intact ----------------------------------------------


def test_vat_is_charged_on_goods_delivery_duty_and_fee():
    landed = quote(100, shipping=30, terms=US, on=ON)

    assert _part(landed, "VAT") == pytest.approx(0.21 * (100 + 30 + 3 + 2))


def test_a_courier_parcel_outside_ioss_pays_the_normal_tariff_not_the_flat_duty():
    courier = replace(UK, route="courier", goods="footwear-textile-sport")

    landed = quote(100, shipping=15, terms=courier, on=ON)

    assert _part(landed, "duty") == pytest.approx(0.169 * (100 / 1.2 + 15))


def test_a_courier_parcel_of_unrecorded_goods_is_unknown_but_ranked_on_its_certain_part():
    # The route is known and is not duties-paid, so VAT and the EU fee are certain and
    # only the duty is open. Ranking it at the bare price would make knowing less look
    # cheaper.
    landed = quote(100, shipping=15, terms=replace(UK, route="courier"), on=ON)

    assert landed.undetermined and landed.total is None
    assert landed.floor == pytest.approx((100 / 1.2 + 15 + 2) * 1.21)
    assert landed.phrase() == "delivered price unknown, at least €121"


def test_just_over_150_the_floor_still_includes_the_certain_vat_and_fee():
    landed = quote(151, shipping=30, terms=US, on=ON)

    assert landed.undetermined
    assert landed.floor == pytest.approx((151 + 30 + 2) * 1.21)


def test_an_unknown_import_route_gives_unknown_never_the_cheaper_guess():
    landed = quote(100, shipping=15, terms=replace(UK, route="unknown"), on=ON)

    assert landed.total is None
    assert "route not stated" in landed.undetermined
    assert landed.phrase() == "delivered price unknown"
    assert landed.floor == 115  # price + delivery only: nothing guessed into the ranking


@pytest.mark.parametrize(
    ("price", "on"),
    [(160.0, ON), (100.0, date(2028, 7, 1)), (100.0, date(2026, 6, 30))],
)
def test_an_unknown_route_ranks_on_price_and_delivery_whatever_the_value_or_date(price, on):
    # A duties-paid shop's price is final, so with the route unknown not even VAT is
    # certain: above €150, after the flat-duty period and before it alike.
    terms = ImportTerms(zone="non-EU", route="unknown", goods="footwear-leather-upper")

    landed = quote(price, shipping=20, terms=terms, on=on)

    assert landed.undetermined and landed.floor == price + 20
    assert landed.phrase() == "delivered price unknown"


@pytest.mark.parametrize(
    ("goods", "duty"),
    [("footwear-leather-upper", 14.40), ("footwear-textile-sport", 30.42)],
)
def test_above_150_the_normal_tariff_applies_whatever_the_route(goods, duty):
    # "€160 of goods + €20 shipping pays €14.40 (8%) or €30.42 (16.9%) duty instead of €3."
    terms = ImportTerms(zone="non-EU", route="ioss", goods=goods)

    landed = quote(160, shipping=20, terms=terms, on=ON)

    assert _part(landed, "duty") == pytest.approx(duty)


def test_above_150_goods_with_no_recorded_rate_are_unknown():
    # Apparel rates were not researched, so they are not guessed.
    terms = ImportTerms(zone="non-EU", route="ioss", goods="apparel")

    assert quote(160, shipping=20, terms=terms, on=ON).undetermined


def test_three_pairs_over_150_pay_the_normal_tariff_on_everything():
    # "Three €100 pairs (€300) pay the normal tariff on everything."
    terms = replace(US, goods="footwear-textile-sport")

    landed = quote(300, shipping=30, terms=terms, on=ON)

    assert _part(landed, "duty") == pytest.approx(0.169 * 330)


def test_the_flat_duty_is_paid_once_per_tariff_line():
    assert _part(quote(140, shipping=15, terms=US, on=ON), "duty") == 3
    assert _part(quote(140, shipping=15, terms=replace(US, tariff_lines=2), on=ON), "duty") == 6


def test_the_handling_fee_is_paid_per_declaration_line():
    landed = quote(100, shipping=30, terms=replace(US, declaration_lines=2), on=ON)

    assert _part(landed, "EU fee") == 4


def test_the_150_line_is_measured_on_the_goods_and_says_so_when_it_matters():
    # €140 of goods + €20 delivery: under the line only if delivery does not count.
    near = quote(140, shipping=20, terms=US, on=ON)
    clear = quote(100, shipping=20, terms=US, on=ON)

    assert _part(near, "duty") == 3
    assert any("excluding delivery" in a for a in near.assumptions)
    assert not any("excluding delivery" in a for a in clear.assumptions)


# --- the dates the rules run between --------------------------------------------------


@pytest.mark.parametrize(
    ("on", "duty"),
    [(date(2026, 6, 30), 0.0), (date(2026, 7, 1), 3.0), (date(2028, 6, 30), 3.0)],
)
def test_the_flat_duty_applies_from_1_jul_2026_and_before_that_there_was_relief(on, duty):
    assert _part(quote(100, shipping=30, terms=US, on=on), "duty") == duty


def test_from_1_jul_2028_no_rule_is_recorded_for_a_low_value_parcel():
    assert quote(100, shipping=30, terms=US, on=date(2028, 7, 1)).undetermined


@pytest.mark.parametrize(("on", "fee"), [(date(2026, 10, 31), 0.0), (date(2026, 11, 1), 2.0)])
def test_the_handling_fee_starts_on_1_nov_2026(on, fee):
    assert _part(quote(100, shipping=30, terms=US, on=on), "EU fee") == fee


# --- what cannot be known -------------------------------------------------------------


def test_a_shop_that_pays_the_duties_charges_a_final_price():
    landed = quote(100, shipping=10, terms=ImportTerms(zone="unknown", route="ddp"), on=ON)

    assert landed.total == 110


def test_a_shop_whose_customs_zone_is_unknown_has_an_unknown_delivered_price():
    landed = quote(100, shipping=10, terms=ImportTerms(), on=ON)

    assert landed.undetermined
    assert landed.floor == 110


def test_a_price_in_another_currency_is_not_converted_by_guesswork():
    assert quote(100, shipping=30, terms=US, on=ON, currency="USD").undetermined


def test_an_unknown_delivery_cost_leaves_a_floor_and_is_named():
    landed = quote(100, shipping=None, terms=US, on=ON)

    assert landed.total is None
    assert landed.floor == pytest.approx(1.21 * (100 + 3 + 2))
    assert any(u.startswith("delivery") for u in landed.unknowns)


def test_an_unrecognised_route_is_an_error_not_a_silent_default():
    with pytest.raises(ValueError):
        quote(100, shipping=10, terms=ImportTerms(zone="non-EU", route="drone"), on=ON)


def test_a_quote_without_a_delivered_price_ranks_after_every_quote_with_one():
    # Anything that ranks finds by quote (the shortlist, the wardrobe runs) shares this
    # rule: an undetermined quote's floor is only what is certain, so it never outranks
    # a delivered price, however low that floor is.
    unknown = quote(80, shipping=15, terms=ImportTerms(zone="non-EU", route="unknown"), on=ON)
    priced = quote(110, shipping=7, terms=ImportTerms(zone="EU"), on=ON)

    assert unknown.floor < priced.floor
    assert sorted([unknown, priced], key=lambda q: q.rank_key) == [priced, unknown]


# --- the shipped rules ------------------------------------------------------------------


def test_the_shipped_customs_rules_are_sourced_and_dated():
    # Every last_verified is present, a full day and not in the future. Its age is not
    # tested: overdue data is a warning in the shortlist and the job summary instead.
    assert validate(load_yaml("customs.yaml"), date.today()) == []


@pytest.mark.parametrize("field", ["source", "last_verified", "evidence"])
def test_a_rule_missing_its_provenance_is_rejected(field):
    data = load_yaml("customs.yaml")
    del data["rules"]["flat_duty"][field]

    assert any(p.startswith("customs.flat_duty: no ") for p in validate(data))


def test_a_rule_checked_too_long_ago_is_stale():
    data = load_yaml("customs.yaml")
    data["rules"]["vat"]["last_verified"] = date(2026, 1, 1)

    assert ("customs.rules.vat", date(2026, 1, 1)) in stale(data, date(2026, 11, 30))
