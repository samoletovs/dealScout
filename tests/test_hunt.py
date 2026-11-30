"""Unit tests for the hunt judge — the domain-neutral Hunt spec evaluator."""

from __future__ import annotations

import json

import pytest

from dealscout.collector import parse_shopify_products
from dealscout.hunt import judge_hunt, priced_for, product_identity, resolve_attrs
from dealscout.models import Hunt, Product
from dealscout.pricehistory import PriceMemory

OWNED_URL = (
    "https://www.sportsdirect.lv/"
    "nike-kids-legend-10-elite-firm-ground-football-boots-084181"
)

# Mirrors the boots-junior hunt in config.example.yaml.
BOOTS = {
    "id": "boots-junior",
    "category": "football_boots",
    "for": "junior",
    "sizes": ["37", "37.5"],
    "brands": ["Nike", "adidas", "Puma"],
    "require": {"tier": ["adult-flagship", "junior-flagship"], "soleplate": ["AG", "FG"]},
    "prefer": {"soleplate": ["AG", "FG"], "fit": ["junior"]},
    "exclude": {
        "models": ["Legend 10 Elite"],
        "urls": [OWNED_URL],
        "sources": ["dhgate"],
    },
    "price": {
        "must_buy": 70,
        "good_offer": 100,
        "never_above": 100,
        "min_reference_price": 200,
    },
}


def _hunt(**overrides) -> Hunt:
    return Hunt.from_dict({**BOOTS, **overrides})


def _product(**overrides) -> Product:
    base = dict(
        title="Nike Jr. Mercurial Superfly 10 Elite AG",
        category="football_boots",
        price=65.0,
        reference_price=280.0,
        currency="EUR",
        url="https://www.sportsdirect.lv/nike-jr-superfly-10-elite-ag-123456",
        brand="Nike",
        source="sportsdirect.lv",
        sizes=frozenset({"37", "37.5"}),
        sizes_known=True,
    )
    base.update(overrides)
    return Product(**base)


def test_hunt_from_dict_should_map_the_yaml_shape():
    hunt = _hunt()
    assert hunt.for_whom == "junior"
    assert hunt.sizes == ("37", "37.5")
    assert hunt.brands == ("Nike", "adidas", "Puma")
    assert hunt.require["tier"] == ("adult-flagship", "junior-flagship")
    assert (hunt.must_buy, hunt.good_offer, hunt.never_above) == (70, 100, 100)
    assert hunt.min_reference_price == 200
    assert hunt.exclude_models == ("Legend 10 Elite",)


def test_should_call_a_cheap_fully_verified_elite_boot_a_must_buy():
    verdict = judge_hunt(_product(price=65.0), _hunt())
    assert verdict.is_deal is True
    assert verdict.band == "must-buy"
    assert not any("verify on click" in r for r in verdict.reasons)


def test_should_call_a_boot_under_the_ceiling_but_over_must_buy_a_good_offer():
    verdict = judge_hunt(_product(price=95.0), _hunt())
    assert verdict.is_deal is True
    assert verdict.band == "good"


def test_should_cap_an_unverified_boot_below_must_buy_and_say_what_to_check():
    # The title never states a soleplate: that is unknown, not failed.
    verdict = judge_hunt(_product(title="Nike Jr. Mercurial Superfly 10 Elite"), _hunt())
    assert verdict.is_deal is True
    assert verdict.band == "good"
    assert any("verify on click: soleplate" in r for r in verdict.reasons)


def test_should_penalise_each_unknown_so_a_verified_boot_ranks_higher():
    verified = judge_hunt(_product(), _hunt())
    unverified = judge_hunt(_product(title="Nike Jr. Mercurial Superfly 10 Elite"), _hunt())
    assert verified.score > unverified.score


def test_should_reject_a_takedown_model_that_is_not_the_elite_tier():
    verdict = judge_hunt(_product(title="Nike Jr. Mercurial Superfly 10 Academy AG"), _hunt())
    assert verdict.is_deal is False
    assert "tier=takedown" in verdict.reasons[0]


def test_should_reject_a_soleplate_we_do_not_want():
    verdict = judge_hunt(_product(title="Nike Jr. Mercurial Superfly 10 Elite TF"), _hunt())
    assert verdict.is_deal is False
    assert "soleplate=TF" in verdict.reasons[0]


def test_should_never_re_surface_a_boot_already_owned():
    verdict = judge_hunt(_product(title="Nike Kids' Legend 10 Elite FG"), _hunt())
    assert verdict.is_deal is False
    assert "already owned" in verdict.reasons[0]


def test_should_exclude_by_url_ignoring_any_colourway_fragment():
    verdict = judge_hunt(_product(url=f"{OWNED_URL}#colcode=08418103"), _hunt())
    assert verdict.is_deal is False
    assert "already owned" in verdict.reasons[0]


def test_should_reject_a_seller_on_the_exclude_list():
    verdict = judge_hunt(_product(source="dhgate.com"), _hunt())
    assert verdict.is_deal is False
    assert "seller" in verdict.reasons[0]


def test_should_reject_a_used_boot_when_the_hunt_requires_new():
    verdict = judge_hunt(_product(condition="used"), _hunt())
    assert verdict.is_deal is False
    assert "condition is used" in verdict.reasons[0]


def test_should_reject_a_boot_over_the_hard_ceiling():
    verdict = judge_hunt(_product(price=140.0), _hunt())
    assert verdict.is_deal is False
    assert "ceiling" in verdict.reasons[0]


def test_should_reject_a_lookalike_whose_rrp_proves_it_is_not_a_flagship():
    # The RRP proxy still fires when the tier is NOT established. `Predator Accuracy.2`
    # names no tier, so "is this the flagship?" is unanswered and price stands in for it.
    verdict = judge_hunt(
        _product(title="adidas Predator Accuracy.2 FG", reference_price=120.0), _hunt()
    )
    assert verdict.is_deal is False
    assert "not a flagship" in verdict.reasons[0]


def test_should_not_apply_the_rrp_proxy_once_the_tier_is_actually_known():
    # The junior Copa Pure Elite lists at RRP €90: genuinely the top of the junior range,
    # and rejected by any gate written for adult boots. Once the catalogue has named the
    # tier, the price proxy for that same question is not just redundant but wrong.
    verdict = judge_hunt(
        _product(title="adidas Kids Copa Pure III Elite FG", reference_price=90.0), _hunt()
    )
    assert verdict.is_deal is True
    assert not any("not a flagship" in r for r in verdict.reasons)


def test_should_not_flag_a_missing_rrp_once_the_tier_is_known():
    # RRP was only ever a stand-in for tier here, so with the tier established a missing
    # one is no longer something the human needs to verify on click.
    verdict = judge_hunt(_product(reference_price=None), _hunt())
    assert verdict.is_deal is True
    assert not any("verify on click: RRP" in r for r in verdict.reasons)


def test_should_flag_a_missing_rrp_when_the_tier_is_not_established():
    verdict = judge_hunt(
        _product(title="adidas Predator Accuracy.2 FG", reference_price=None), _hunt()
    )
    assert verdict.is_deal is True
    assert any("verify on click" in r and "RRP" in r for r in verdict.reasons)


def test_a_was_price_alone_should_not_clear_the_rrp_gate():
    # The tier is unstated, so only the shop's "was €280" says this is a flagship — and
    # Sports Direct prints an adult €300 RRP on a €130 junior boot. A claim is not proof.
    verdict = judge_hunt(
        _product(title="adidas Predator Accuracy.2 FG", reference_price=280.0), _hunt()
    )

    assert verdict.is_deal is True
    assert any("verify on click" in r and "the RRP is the shop's claim" in r for r in verdict.reasons)


def test_a_price_our_log_saw_at_that_level_should_back_the_was_price():
    seen = PriceMemory(
        observations=40, span_days=30.0, enough_history=True,
        listing=PriceMemory(observations=40, span_days=30.0, enough_history=True, median=95.0, high=240.0),
    )

    verdict = judge_hunt(
        _product(title="adidas Predator Accuracy.2 FG", reference_price=280.0), _hunt(), memory=seen
    )

    assert not any("the RRP is the shop's claim" in r for r in verdict.reasons)


def test_should_reject_a_boot_that_is_not_discounted_enough():
    hunt = _hunt(price={**BOOTS["price"], "min_discount_pct": 60})
    verdict = judge_hunt(_product(price=95.0, reference_price=200.0), hunt)
    assert verdict.is_deal is False
    assert "% off" in verdict.reasons[0]


def test_should_reject_when_the_wanted_size_is_not_in_stock():
    verdict = judge_hunt(_product(sizes=frozenset({"40", "41"})), _hunt())
    assert verdict.is_deal is False
    assert "not in stock" in verdict.reasons[0]


def test_should_match_a_size_written_in_a_different_notation():
    verdict = judge_hunt(_product(sizes=frozenset({"EU 37,5", "40"})), _hunt())
    assert verdict.is_deal is True
    assert any("size 37.5 in stock" in r for r in verdict.reasons)


def test_should_flag_rather_than_drop_a_listing_that_never_stated_its_sizes():
    verdict = judge_hunt(_product(sizes=frozenset(), sizes_known=False), _hunt())
    assert verdict.is_deal is True
    assert any("verify on click: size" in r for r in verdict.reasons)


def test_should_never_claim_stock_it_did_not_see_when_the_size_gate_is_off():
    hunt = _hunt(require_size_in_stock=False)
    verdict = judge_hunt(_product(sizes=frozenset({"40"})), hunt)
    assert verdict.is_deal is True
    assert any("verify on click: size" in r for r in verdict.reasons)
    assert not any("in stock" in r for r in verdict.reasons)


def test_should_rank_the_first_choice_brand_above_the_last_at_the_same_price():
    nike = judge_hunt(_product(brand="Nike"), _hunt())
    puma = judge_hunt(
        _product(title="Puma Future 8 Ultimate Jr FG/AG", brand="Puma"), _hunt()
    )
    assert nike.is_deal and puma.is_deal
    assert nike.score > puma.score


def test_should_rank_a_cheap_second_choice_brand_above_a_pricey_first_choice():
    # Price must dominate brand preference, or the ranking stops being about deals.
    puma = judge_hunt(
        _product(title="Puma Future 8 Ultimate Jr FG/AG", brand="Puma", price=60.0), _hunt()
    )
    nike = judge_hunt(_product(brand="Nike", price=99.0), _hunt())
    assert puma.score > nike.score


def test_should_score_a_preferred_soleplate_above_an_accepted_one():
    ag = judge_hunt(_product(title="Nike Jr. Mercurial Superfly 10 Elite AG"), _hunt())
    fg = judge_hunt(_product(title="Nike Jr. Mercurial Superfly 10 Elite FG"), _hunt())
    assert ag.score > fg.score
    assert any("preferred soleplate: AG" in r for r in ag.reasons)


def test_should_not_report_a_boot_priced_above_the_good_offer_band():
    hunt = _hunt(price={**BOOTS["price"], "never_above": 200})
    verdict = judge_hunt(_product(price=150.0), hunt)
    assert verdict.is_deal is False
    assert verdict.band == "regular"
    assert "above target price" in verdict.reasons[-1]


# --- a size's price is read together with that size's stock (roadmap 0.5) -------------


def _shopify_boot(variants: list[dict]) -> Product:
    """A Shopify boot as the real reader returns it: each variant priced on its own."""
    payload = json.dumps(
        {
            "products": [
                {
                    "title": "Nike Jr. Mercurial Superfly 10 Elite AG",
                    "handle": "superfly-10-elite-ag-jr",
                    "vendor": "Nike",
                    "variants": variants,
                }
            ]
        }
    )
    [boot] = parse_shopify_products(payload, "https://prodirectsport.ie/c/products.json", "football_boots")
    return boot


@pytest.mark.parametrize(
    "cheap",
    [
        # the €45 belongs to an adult size nobody asked for
        {"title": "44", "price": "45.00", "compare_at_price": "280.00", "available": True},
        # the €45 belongs to a wanted size, but that size is sold out
        {"title": "37", "price": "45.00", "compare_at_price": "280.00", "available": False},
    ],
    ids=["unwanted-size", "sold-out-size"],
)
def test_should_judge_the_wanted_size_on_its_own_price_not_the_cheapest_variant(cheap):
    boot = _shopify_boot(
        [cheap, {"title": "37.5", "price": "95.00", "compare_at_price": "280.00", "available": True}]
    )

    verdict = judge_hunt(boot, _hunt())

    # €95 is what EU 37.5 costs: worth it, not a "grab instantly" at someone else's €45.
    assert verdict.band == "good"
    assert any("€95 → good" in r for r in verdict.reasons)


def test_priced_for_should_name_the_size_whose_price_it_now_carries():
    boot = _shopify_boot(
        [
            {"title": "44", "price": "45.00", "available": True},
            {"title": "37.5", "price": "95.00", "available": True},
        ]
    )

    priced = priced_for(boot, _hunt())

    assert (boot.price, priced.price, priced.priced_size) == (45.0, 95.0, "37.5")


def test_a_listing_price_should_still_be_judged_but_never_passed_off_as_the_size_price():
    # Most rendered pages print one price for every size. Keep judging it, as before.
    verdict = judge_hunt(_product(price=65.0), _hunt())

    assert verdict.band == "must-buy"
    assert any("not stated for that size" in r for r in verdict.reasons)


# --- the shop's "was" price is a claim, never a ranking signal (roadmap 0.4) -----------


def _seen(usual: float) -> PriceMemory:
    """Memory whose listing reading says this listing usually sold at ``usual``."""
    listing = PriceMemory(observations=60, span_days=30.0, enough_history=True, median=usual)
    return PriceMemory(observations=60, span_days=30.0, enough_history=False, listing=listing)


def test_an_inflated_was_price_should_not_move_a_boot_up_the_list():
    honest = judge_hunt(_product(reference_price=130.0), _hunt())
    inflated = judge_hunt(_product(reference_price=300.0), _hunt())

    assert inflated.score == honest.score


def test_a_markdown_our_log_confirms_should_outrank_one_the_shop_only_claims():
    claimed = judge_hunt(_product(reference_price=300.0), _hunt(), memory=_seen(65.0))
    confirmed = judge_hunt(_product(reference_price=130.0), _hunt(), memory=_seen(100.0))

    assert confirmed.score > claimed.score
    assert any("35% below its usual €100" in r for r in confirmed.reasons)
    assert any("not a real markdown" in r for r in claimed.reasons)


def test_a_boot_that_is_simply_cheap_should_not_need_a_markdown_to_lead():
    cheap = judge_hunt(_product(price=45.0, reference_price=None), _hunt())
    claimed = judge_hunt(_product(price=95.0, reference_price=300.0), _hunt())

    assert cheap.band == "must-buy"
    assert cheap.score > claimed.score


def test_a_claimed_discount_alone_should_not_clear_a_discount_floor():
    hunt = _hunt(price={**BOOTS["price"], "min_discount_pct": 50})

    verdict = judge_hunt(_product(price=95.0, reference_price=300.0), hunt)

    assert verdict.is_deal is True
    assert any("verify on click: discount" in r for r in verdict.reasons)


def test_a_discount_floor_should_reject_what_our_own_log_shows_is_shallow():
    hunt = _hunt(price={**BOOTS["price"], "min_discount_pct": 50})

    verdict = judge_hunt(_product(price=95.0, reference_price=300.0), hunt, memory=_seen(100.0))

    assert verdict.is_deal is False
    assert "5% off its usual price here" in verdict.reasons[0]


def test_collector_supplied_attributes_should_beat_a_guess_from_the_title():
    # The page stated the soleplate even though the title did not — trust the page.
    product = _product(title="Nike Jr. Mercurial Superfly 10 Elite", attrs={"soleplate": "AG"})
    assert resolve_attrs(product, _hunt())["soleplate"] == "AG"
    assert judge_hunt(product, _hunt()).band == "must-buy"


def test_product_identity_should_put_the_soleplate_in_the_boot_key():
    # End-to-end through the real resolver (not a stub): the FG and SG of one boot must get
    # different keys, so the price log can never quote a soft-ground price for a firm-ground
    # boot. Same boot, same soleplate, two shops -> the *same* key, so their prices pool.
    firm = _product(
        title="Nike Mercurial Superfly 10 Elite FG",
        url="https://komanda.lv/superfly-fg",
        attrs={"soleplate": "FG"},
    )
    soft = _product(
        title="Nike Mercurial Superfly 10 Elite SG",
        url="https://unisportstore.com/superfly-sg",
        attrs={"soleplate": "SG"},
    )
    firm_elsewhere = _product(
        title="Nike Mercurial Superfly 10 Elite FG",
        url="https://unisportstore.com/superfly-fg",
        attrs={"soleplate": "FG"},
    )
    hunt = _hunt()

    firm_key, _ = product_identity(firm, hunt)
    soft_key, _ = product_identity(soft, hunt)
    firm_elsewhere_key, _ = product_identity(firm_elsewhere, hunt)

    assert firm_key != soft_key  # firm ground is not a substitute for soft ground
    assert "/fg/" in firm_key
    assert "/sg/" in soft_key
    assert firm_key == firm_elsewhere_key  # same boot at two shops shares one identity


def test_product_identity_should_key_a_boot_whose_shop_never_names_the_brand():
    # A single-brand shop leaves its own brand out of the title: teamsport.lv, Nike's LV
    # distributor, lists "ZM SUPERFLY 10 ELITE SG-PRO" and never the word "Nike". Before
    # the catalogue's brand was folded back in, boot_key returned "" for every one of
    # those listings, so the brand's own store — often the first to discount — had its
    # prices observed and then silently dropped from the log.
    brandless = _product(
        title="ZM Superfly 10 Elite FG",
        brand="",
        url="https://teamsport.lv/zm-superfly-10-elite-fg",
        attrs={"soleplate": "FG"},
    )

    key, _ = product_identity(brandless, _hunt())

    assert key, "a boot the catalogue can read must be loggable even with no brand in the title"
    assert key.startswith("nike/")


def test_product_identity_should_give_one_boot_the_same_key_named_or_unnamed():
    # The point is not that a brand appears — it is that the *same* boot pools its prices
    # across shops that write its name differently. If these two keys differ, "cheapest
    # seen" silently means "cheapest at the shops that spell out the brand".
    named = _product(
        title="Nike Mercurial Superfly 10 Elite FG",
        brand="Nike",
        url="https://komanda.lv/superfly-fg",
        attrs={"soleplate": "FG"},
    )
    unnamed = _product(
        title="ZM Superfly 10 Elite FG",
        brand="",
        url="https://teamsport.lv/zm-superfly-10-elite-fg",
        attrs={"soleplate": "FG"},
    )

    named_key, _ = product_identity(named, _hunt())
    unnamed_key, _ = product_identity(unnamed, _hunt())

    assert named_key == unnamed_key


def test_the_catalogue_brand_should_fill_a_gap_but_never_overrule_the_shop():
    # The shop's own brand field wins over the model line. A Copa is an adidas boot, but if
    # a shop files one under Puma the catalogue reports Puma, because the declared field is
    # a statement about this listing and the line is only an inference from its name. The
    # value is the catalogue's canonical brand key ("puma", not "Puma"), which is what makes
    # it poolable: two shops shouting the same brand in different case must not become two
    # boots. Requirement matching lowercases both sides, so `require: {brand: [Puma]}` is
    # unaffected by the canonical form.
    mislabelled = _product(
        title="Copa Pure 2 Elite FG",
        brand="Puma",
        url="https://example.test/copa",
        attrs={"soleplate": "FG"},
    )

    assert resolve_attrs(mislabelled, _hunt())["brand"] == "puma"
    # ...while a listing that states nothing gets the brand its model line proves.
    silent = _product(
        title="Copa Pure 2 Elite FG",
        brand="",
        url="https://example.test/copa",
        attrs={"soleplate": "FG"},
    )
    assert resolve_attrs(silent, _hunt())["brand"] == "adidas"


def test_a_boot_the_catalogue_cannot_read_should_stay_unkeyed():
    # The fallback must not become a way to invent an identity. A title the catalogue
    # declines to classify has no tier, and a keyless observation is the honest outcome —
    # far better than pooling every unreadable listing under one shared key.
    unreadable = _product(
        title="Sondico Strike Astro Turf Trainers",
        brand="",
        url="https://example.test/sondico",
        attrs={},
    )

    key, _ = product_identity(unreadable, _hunt())

    assert key == ""


def test_an_empty_requirement_should_gate_nothing():
    hunt = _hunt(require={})
    verdict = judge_hunt(_product(title="Nike Jr. Mercurial Superfly 10 Academy TF"), hunt)
    assert verdict.is_deal is True


def test_a_brand_list_should_only_rank_by_default():
    # Skechers is not on the list, but brands_only is off — it still scores as a deal.
    verdict = judge_hunt(_product(title="Skechers SKX 01 Elite FG", brand="Skechers"), _hunt())
    assert verdict.is_deal is True


def test_brands_only_should_reject_a_brand_off_the_list():
    hunt = _hunt(brands_only=True)
    verdict = judge_hunt(_product(title="Skechers SKX 01 Elite FG", brand="Skechers"), hunt)
    assert verdict.is_deal is False
    assert "brand not in" in verdict.reasons[0]


def test_brands_only_should_keep_a_brand_named_in_the_title_alone():
    # sportsdirect splits brand and name, so a collector may supply an empty brand.
    hunt = _hunt(brands_only=True)
    verdict = judge_hunt(
        _product(title="Puma Ultra 5 Ultimate Firm Ground Football Boots Juniors", brand=""), hunt
    )
    assert verdict.is_deal is True


def test_an_unstated_attribute_is_flagged_by_default():
    verdict = judge_hunt(_product(title="adidas Predator Accuracy.2 FG"), _hunt())
    assert verdict.is_deal is True
    assert any(r.startswith("verify on click:") and "tier" in r for r in verdict.reasons)


def test_require_stated_should_reject_an_attribute_the_title_never_states():
    # A title cannot be made to state a tier by clicking, so flagging it would resurface
    # the same takedown on every run.
    hunt = _hunt(require_stated=["tier"])
    verdict = judge_hunt(_product(title="adidas Predator Accuracy.2 FG"), hunt)
    assert verdict.is_deal is False
    assert "tier not stated" in verdict.reasons[0]


def test_require_stated_should_still_accept_an_attribute_that_is_stated():
    hunt = _hunt(require_stated=["tier"])
    assert judge_hunt(_product(), hunt).is_deal is True


def test_require_stated_should_not_affect_an_attribute_it_does_not_name():
    # soleplate is unstated here, but only tier must be stated — so it is flagged.
    hunt = _hunt(require_stated=["tier"])
    verdict = judge_hunt(_product(title="Nike Jr. Mercurial Superfly 10 Elite"), hunt)
    assert verdict.is_deal is True
    assert any("verify on click: soleplate" in r for r in verdict.reasons)
