"""Unit tests for shortlist ranking (pure — no network)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from dealscout import channels, shortlist
from dealscout.models import Hunt, Product
from dealscout.shortlist import (
    Delivery,
    delivery_for,
    expected_sources,
    import_quote,
    landed_cost,
    matched_sizes,
    pick_diverse,
    source_coverage,
    split_by_size_confidence,
    stamp_house_brands,
)

HUNT = Hunt(id="boots", sizes=("37", "37.5", "37.33"))

TABLE = {
    "prodirectsport.ie": Delivery(label="Pro:Direct", shipping=7.0),
    "teamsport.lv": Delivery(label="teamsport", shipping=5.0, free_over=50.0,
                             pickup=True, house_brand="Nike"),
    "komanda.lv": Delivery(label="komanda", shipping=0.0, pickup=True),
}


def _boot(
    title: str,
    price: float,
    source: str,
    sizes: tuple[str, ...] = (),
    sizes_known: bool = False,
    brand: str = "",
    rrp: float | None = None,
) -> Product:
    return Product(
        title=title,
        category="football_boots",
        price=price,
        reference_price=rrp,
        currency="EUR",
        url=f"https://{source}/{title.replace(' ', '-').lower()}",
        source=source,
        brand=brand,
        sizes=frozenset(sizes),
        sizes_known=sizes_known,
    )


def test_landed_cost_should_add_delivery_to_the_shelf_price():
    boot = _boot("A Elite", 45.0, "prodirectsport.ie")
    assert landed_cost(boot, delivery_for("prodirectsport.ie", TABLE)) == 52.0


def test_landed_cost_should_honour_a_free_shipping_threshold():
    cheap = _boot("A Elite", 40.0, "teamsport.lv")
    dear = _boot("B Elite", 120.0, "teamsport.lv")
    assert landed_cost(cheap, delivery_for("teamsport.lv", TABLE)) == 45.0
    assert landed_cost(dear, delivery_for("teamsport.lv", TABLE)) == 120.0


def test_landed_cost_should_not_invent_postage_for_an_unknown_source():
    # A guessed shipping figure would silently reorder the list.
    boot = _boot("A Elite", 99.0, "unknown-shop.com")
    assert landed_cost(boot, delivery_for("unknown-shop.com", TABLE)) == 99.0


def test_delivery_lookup_should_ignore_a_www_prefix():
    assert delivery_for("www.prodirectsport.ie", TABLE).label == "Pro:Direct"


def test_a_cheaper_boot_can_cost_more_to_receive_than_a_dearer_one():
    # The reason this module exists: shelf price and landed cost disagree.
    shipped = _boot("A Elite", 45.0, "prodirectsport.ie")
    local = _boot("B Elite", 50.0, "komanda.lv")
    assert shipped.price < local.price
    assert landed_cost(shipped, delivery_for("prodirectsport.ie", TABLE)) > landed_cost(
        local, delivery_for("komanda.lv", TABLE)
    )


def test_matched_sizes_should_report_only_sizes_the_hunt_wants():
    boot = _boot("A Elite", 60.0, "x", sizes=("36.67", "37.33", "44"), sizes_known=True)
    assert matched_sizes(boot, HUNT) == ["37.33"]


def test_matched_sizes_should_be_empty_when_the_shop_stated_no_sizes():
    boot = _boot("A Elite", 60.0, "x", sizes=("37",), sizes_known=False)
    assert matched_sizes(boot, HUNT) == []


def test_split_should_exclude_a_boot_the_shop_says_is_not_in_your_size():
    # Stated and absent is an answer, not an uncertainty: it belongs in neither list.
    yes = _boot("Yes Elite", 60.0, "x", sizes=("37",), sizes_known=True)
    no = _boot("No Elite", 60.0, "x", sizes=("44",), sizes_known=True)
    maybe = _boot("Maybe Elite", 60.0, "x", sizes_known=False)
    confirmed, unknown = split_by_size_confidence([yes, no, maybe], HUNT)
    assert [p.title for p in confirmed] == ["Yes Elite"]
    assert [p.title for p in unknown] == ["Maybe Elite"]


def test_pick_diverse_should_cap_how_many_rows_one_shop_can_take():
    products = [_boot(f"Elite {i}", 40.0 + i, "prodirectsport.ie") for i in range(5)]
    products.append(_boot("Local Elite", 100.0, "komanda.lv"))
    picked = pick_diverse(products, TABLE, limit=3, per_source=2)
    assert sum(1 for p in picked if p.source == "prodirectsport.ie") == 2
    assert any(p.source == "komanda.lv" for p in picked)


def test_pick_diverse_should_fill_the_list_rather_than_return_a_short_one():
    # A short list is worse than a repetitive one: being handed two rows because the
    # diversity rule could not be satisfied helps nobody.
    products = [_boot(f"Elite {i}", 40.0 + i, "prodirectsport.ie") for i in range(6)]
    assert len(pick_diverse(products, TABLE, limit=5, per_source=2)) == 5


def test_pick_diverse_should_return_the_list_in_landed_cost_order():
    # The fallback appends in catalogue order, so without a final sort a "cheapest first"
    # list can show a dearer boot above a cheaper one.
    products = [_boot(f"Elite {i}", 100.0 - i * 10, "prodirectsport.ie") for i in range(5)]
    products.append(_boot("Local", 55.0, "komanda.lv"))
    picked = pick_diverse(products, TABLE, limit=6, per_source=2)
    costs = [landed_cost(p, delivery_for(p.source, TABLE)) for p in picked]
    assert costs == sorted(costs)


def test_pick_diverse_should_give_every_shop_a_row_before_any_shop_gets_a_second():
    # Cheapest-first hands the whole cap to the deepest sale before a shop with one
    # bargain is reached at all, so a shop can be squeezed off the list entirely.
    deep = [_boot(f"Deep {i}", 40.0 + i, "deep.example") for i in range(5)]
    others = [_boot(f"Only {s}", 200.0 + s, f"shop{s}.example") for s in range(3)]

    picked = pick_diverse([*deep, *others], TABLE, limit=4, per_source=3)

    assert {p.source for p in picked} == {
        "deep.example",
        "shop0.example",
        "shop1.example",
        "shop2.example",
    }


def test_pick_diverse_should_split_the_list_between_two_shops_that_can_both_fill_it():
    # Relaxing the cap cheapest-first gave the whole remainder to the shop with the
    # deepest sale; relaxing it round-robin keeps the spread the cap was there to protect.
    deep = [_boot(f"Deep {i}", 40.0 + i, "deep.example") for i in range(10)]
    local = [_boot(f"Local {i}", 60.0 + i, "komanda.lv") for i in range(5)]

    picked = pick_diverse([*deep, *local], TABLE, limit=10, per_source=3)

    assert sum(1 for p in picked if p.source == "deep.example") == 5
    assert sum(1 for p in picked if p.source == "komanda.lv") == 5


def test_pick_diverse_should_still_take_the_cheapest_row_of_each_shop_first():
    # Round-robin spreads the rows; within one shop it must still be its cheapest.
    deep = [_boot(f"Deep {i}", 40.0 + i * 10, "deep.example") for i in range(4)]
    local = [_boot("Local", 55.0, "komanda.lv")]

    picked = pick_diverse([*deep, *local], TABLE, limit=3, per_source=3)

    assert [p.title for p in picked if p.source == "deep.example"] == ["Deep 0", "Deep 1"]


def test_source_coverage_should_count_the_rows_each_shop_contributed():
    products = [
        _boot("A Elite", 40.0, "prodirectsport.ie"),
        _boot("B Elite", 50.0, "prodirectsport.ie"),
        _boot("C Elite", 90.0, "komanda.lv"),
    ]

    coverage = source_coverage(products, TABLE)

    assert [(c.source, c.label, c.count, c.cheapest) for c in coverage] == [
        ("prodirectsport.ie", "Pro:Direct", 2, 47.0),
        ("komanda.lv", "komanda", 1, 90.0),
    ]


def test_source_coverage_should_report_how_many_candidates_a_shop_offered():
    # Six rows from one shop reads as a ranking bug until the table shows that shop had
    # fifteen candidates and the next one had two.
    picked = [_boot("A Elite", 40.0, "prodirectsport.ie")]
    pool = [_boot(f"Elite {i}", 40.0 + i, "prodirectsport.ie") for i in range(15)]

    [row] = source_coverage(picked, TABLE, pool=pool)

    assert row.count == 1
    assert row.found == 15


def test_source_coverage_should_report_a_configured_shop_that_contributed_nothing():
    # A shop goes quiet because its parser broke far more often than because it sold out,
    # and a list that merely lacks the row cannot say which happened.
    products = [_boot("A Elite", 40.0, "prodirectsport.ie")]

    coverage = source_coverage(products, TABLE, expected=["prodirectsport.ie", "komanda.lv"])

    assert [(c.source, c.count) for c in coverage] == [("prodirectsport.ie", 1), ("komanda.lv", 0)]


def test_source_coverage_should_label_a_shop_config_does_not_know():
    [row] = source_coverage([_boot("A Elite", 40.0, "unknown-shop.com")], TABLE)

    assert row.label == "unknown-shop.com"


def test_expected_sources_should_read_the_hosts_the_hunt_is_configured_to_poll():
    hunt = Hunt(
        id="boots",
        watch=(
            "https://www.prodirectsport.ie/collections/a/products.json",
            "https://www.prodirectsport.ie/collections/b/products.json",
            "https://komanda.lv/collections/c/products.json",
        ),
        catalogs=({"sitemap": "https://teamsport.lv/s.xml", "origin": "https://teamsport.lv"},),
    )

    assert expected_sources(hunt, TABLE) == ["prodirectsport.ie", "komanda.lv", "teamsport.lv"]


def test_expected_sources_should_skip_a_shop_config_states_no_delivery_terms_for():
    # A watch list keeps URLs for shops that have since been blocked, and reporting those
    # as "gone quiet" every run would train the reader to ignore the line that matters.
    hunt = Hunt(id="boots", watch=("https://www.sportsdirect.lv/football", "https://komanda.lv/c"))

    assert expected_sources(hunt, TABLE) == ["komanda.lv"]


def test_should_stamp_the_house_brand_of_a_single_brand_shop():
    # teamsport.lv is Nike's Latvian distributor and lists "ZM SUPERFLY 10 ELITE SG-PRO",
    # with no "Nike" anywhere — under brands_only that rejected the entire storefront.
    [boot] = stamp_house_brands([_boot("ZM SUPERFLY 10 ELITE SG-PRO", 125.0, "teamsport.lv")], TABLE)
    assert boot.brand == "Nike"
    assert boot.title == "ZM SUPERFLY 10 ELITE SG-PRO"  # the displayed name is untouched


def test_should_not_overwrite_a_brand_the_product_already_states():
    [boot] = stamp_house_brands(
        [_boot("Nike Phantom Elite", 125.0, "teamsport.lv", brand="adidas")], TABLE
    )
    assert boot.brand == "adidas"


def test_should_not_stamp_a_shop_with_no_declared_house_brand():
    [boot] = stamp_house_brands([_boot("Some Elite", 60.0, "prodirectsport.ie")], TABLE)
    assert boot.brand == ""


BRAND_HUNT = Hunt(
    id="boots",
    sizes=("37", "37.5"),
    sizes_by_brand={"adidas": ("37.33",), "nike": ("37.5",)},
)


def test_should_use_the_brand_specific_size_list():
    # adidas EU 37 is printed 37 1/3; Nike's equivalent for the same foot is 37.5 and Nike
    # makes no thirds. One flat list is wrong for both brands.
    adi = _boot("adidas Predator Elite FG", 90.0, "x", sizes=("37.33", "37.5"),
                sizes_known=True, brand="adidas")
    nik = _boot("Nike Phantom Elite FG", 90.0, "x", sizes=("37.33", "37.5"),
                sizes_known=True, brand="Nike")
    assert matched_sizes(adi, BRAND_HUNT) == ["37.33"]
    assert matched_sizes(nik, BRAND_HUNT) == ["37.5"]


def test_should_reject_a_boot_only_in_the_other_brands_size():
    # An adidas boot in 37.5 is not the owner's size, however close the number looks.
    adi = _boot("adidas F50 Elite", 90.0, "x", sizes=("37.5",), sizes_known=True,
                brand="adidas")
    assert matched_sizes(adi, BRAND_HUNT) == []


def test_should_read_the_brand_from_the_title_when_the_field_is_empty():
    boot = _boot("adidas Predator Elite FG", 90.0, "x", sizes=("37.33",), sizes_known=True)
    assert matched_sizes(boot, BRAND_HUNT) == ["37.33"]


def test_should_fall_back_to_the_default_sizes_for_an_unlisted_brand():
    boot = _boot("Mizuno Morelia Neo", 90.0, "x", sizes=("37", "37.33"), sizes_known=True,
                 brand="Mizuno")
    assert matched_sizes(boot, BRAND_HUNT) == ["37"]


# --- repeat colourways of one model should not take two slots --------------------------


def _p(title: str, price: float, source: str, url: str) -> Product:
    """A boot with an explicit url: two colourways share a title but never a url."""
    return replace(_boot(title, price, source), url=url)


def test_the_same_boot_twice_from_one_shop_should_take_one_slot():
    """Pro:Direct listed `adidas Kids F50 Elite x Messi FG` twice at €62, pink and red.

    The colour is in neither title, only the URL, so the email showed two rows the reader
    could not tell apart — a fifth of a ten-row list spent offering him one choice.
    """
    table = {"a.example": Delivery(label="A")}
    pink = _p("adidas Kids F50 Elite x Messi FG", 55.0, "a.example", url="https://a.example/pink")
    red = _p("adidas Kids F50 Elite x Messi FG", 55.0, "a.example", url="https://a.example/red")
    other = _p("adidas Kids Predator Elite FG", 84.0, "a.example", url="https://a.example/pred")

    picked = pick_diverse([pink, red, other], table, limit=10, per_source=10)

    assert len(picked) == 2
    assert {p.title for p in picked} == {
        "adidas Kids F50 Elite x Messi FG",
        "adidas Kids Predator Elite FG",
    }


def test_the_surviving_row_should_be_the_cheaper_of_the_two():
    table = {"a.example": Delivery(label="A")}
    dear = _p("adidas F50 Elite FG", 90.0, "a.example", url="https://a.example/dear")
    cheap = _p("adidas F50 Elite FG", 55.0, "a.example", url="https://a.example/cheap")

    picked = pick_diverse([dear, cheap], table, limit=10, per_source=10)

    assert [p.url for p in picked] == ["https://a.example/cheap"]


def test_the_same_model_at_two_different_shops_should_keep_both():
    """Not a duplicate: he is choosing between shops on landed cost and pickup, not colour."""
    table = {"a.example": Delivery(label="A"), "b.example": Delivery(label="B", shipping=7.0)}
    here = _p("adidas F50 Elite FG", 55.0, "a.example", url="https://a.example/x")
    there = _p("adidas F50 Elite FG", 55.0, "b.example", url="https://b.example/x")

    picked = pick_diverse([here, there], table, limit=10, per_source=10)

    assert len(picked) == 2


def test_boots_that_differ_only_in_a_lacing_word_should_both_survive():
    """The guard against over-merging: these share brand, silo, generation and tier, and
    are three different boots — laced, fold-over tongue, and laceless."""
    table = {"a.example": Delivery(label="A")}
    boots = [
        _p("adidas Predator Elite FG", 130.0, "a.example", url="https://a.example/1"),
        _p("adidas Predator Elite FT FG", 130.0, "a.example", url="https://a.example/2"),
        _p("adidas Predator Elite LL FG", 130.0, "a.example", url="https://a.example/3"),
    ]

    assert len(pick_diverse(boots, table, limit=10, per_source=10)) == 3


def test_a_freed_slot_should_go_to_another_boot():
    """The point of collapsing: the list stays ten long and gains an option."""
    table = {"a.example": Delivery(label="A")}
    dupes = [
        _p("adidas F50 Elite FG", 55.0, "a.example", url=f"https://a.example/dup{i}")
        for i in range(3)
    ]
    others = [
        _p(f"adidas Boot {i} Elite FG", 60.0 + i, "a.example", url=f"https://a.example/o{i}")
        for i in range(9)
    ]

    picked = pick_diverse([*dupes, *others], table, limit=10, per_source=10)

    assert len(picked) == 10
    assert len({p.title for p in picked}) == 10, "ten rows, ten distinct boots"


# --- a shop outside the EU is ranked on what it costs delivered (roadmap 1.2) -----------


class _Dec1(date):
    """Pins the shortlist's "today" inside the €3-duty and €2-fee period."""

    @classmethod
    def today(cls) -> date:
        return date(2026, 12, 1)


def _uk_shop(monkeypatch, route: str = "ioss", zone: str = "non-EU") -> None:
    """Map uk.example to the channel map's UK webshop, with the given import route and zone."""
    uk = replace(
        channels.load().get("uk-webshop"),
        hosts=("uk.example",),
        import_route=route,
        customs_zone=zone,
    )
    real = channels.for_host
    monkeypatch.setattr(channels, "for_host", lambda host: uk if host == "uk.example" else real(host))
    monkeypatch.setattr(shortlist, "date", _Dec1)


def test_a_uk_boot_is_ranked_on_its_delivered_cost_not_its_shelf_price(monkeypatch):
    # €100 + €15 from the UK is about €125 + clearance delivered: dearer than a €115 boot
    # from Ireland at €7 postage, though it looks cheaper on the shelf.
    _uk_shop(monkeypatch)
    table = {**TABLE, "uk.example": Delivery(label="UK shop", shipping=15.0)}
    eu = _boot("A Elite", 115.0, "prodirectsport.ie")
    uk = _boot("B Elite", 100.0, "uk.example")

    assert landed_cost(uk, delivery_for("uk.example", table)) == pytest.approx(125.03, abs=0.01)
    assert [p.title for p in pick_diverse([uk, eu], table)] == ["A Elite", "B Elite"]


def test_an_eu_shop_gets_no_customs_quote():
    assert import_quote(_boot("A Elite", 45.0, "prodirectsport.ie"), TABLE["prodirectsport.ie"]) is None


def test_a_shop_outside_the_eu_that_config_does_not_know_keeps_delivery_unknown(monkeypatch):
    # The channel map records no delivery cost for a generic UK shop. That must stay
    # unknown rather than becoming the €0 an unconfigured source otherwise contributes.
    _uk_shop(monkeypatch)

    quoted = import_quote(_boot("B Elite", 100.0, "uk.example"), Delivery())

    assert quoted is not None and quoted.total is None
    assert any(u.startswith("delivery") for u in quoted.unknowns)


def test_a_config_entry_without_a_shipping_figure_is_unknown_not_free_outside_the_eu(monkeypatch):
    # config.example.yaml documents an absent `shipping:` as unknown. Inside the EU it
    # still adds nothing to the ranking, as before; in a customs quote it must not print
    # as "€0 delivery".
    _uk_shop(monkeypatch)
    silent = Delivery.from_dict({"label": "UK shop"})

    quoted = import_quote(_boot("B Elite", 100.0, "uk.example"), silent)

    assert any(u.startswith("delivery") for u in quoted.unknowns)
    assert landed_cost(_boot("A Elite", 45.0, "prodirectsport.ie"), silent) == 45.0


@pytest.mark.parametrize(
    ("zone", "route"),
    [("non-EU", "unknown"), ("unknown", "unknown")],
    ids=["import-route-unknown", "customs-zone-unknown"],
)
def test_a_find_whose_delivered_price_is_unknown_ranks_below_the_priced_rows(
    monkeypatch, zone, route
):
    # €80 + €15 from a shop whose import route is unknown is €95 if the shop pays the
    # duties, and well over €110 if the parcel pays duty and 21% VAT at the border. Ranked
    # on the €95, what is not known would make it look cheaper than a €117 boot from
    # Ireland whose price is known: the rule a shop's "was" price already follows.
    _uk_shop(monkeypatch, route=route, zone=zone)
    table = {**TABLE, "uk.example": Delivery(label="UK shop", shipping=15.0)}
    eu = _boot("A Elite", 110.0, "prodirectsport.ie")
    local = _boot("B Elite", 120.0, "komanda.lv")
    unknown = [_boot("C Elite", 80.0, "uk.example"), _boot("D Elite", 90.0, "uk.example")]

    picked = pick_diverse([*unknown, local, eu], table)

    assert [p.title for p in picked] == ["A Elite", "B Elite", "C Elite", "D Elite"]


def test_a_find_whose_duty_is_unknown_ranks_below_the_priced_rows_too(monkeypatch):
    # Above €150 a UK parcel pays the normal tariff, and the map does not say which goods
    # it carries, so the duty is unknown. The floor is certain, the duty on top is not.
    _uk_shop(monkeypatch)
    table = {**TABLE, "uk.example": Delivery(label="UK shop", shipping=15.0)}
    uk = _boot("B Elite", 200.0, "uk.example")
    eu = _boot("A Elite", 230.0, "prodirectsport.ie")

    assert import_quote(uk, table["uk.example"]).phrase() == "delivered price unknown, at least €222"
    assert [p.title for p in pick_diverse([uk, eu], table)] == ["A Elite", "B Elite"]


def test_source_coverage_does_not_quote_a_floor_as_a_shops_cheapest_delivered_price(monkeypatch):
    _uk_shop(monkeypatch, route="unknown")
    table = {**TABLE, "uk.example": Delivery(label="UK shop", shipping=15.0)}
    picked = [_boot("A Elite", 110.0, "prodirectsport.ie"), _boot("C Elite", 80.0, "uk.example")]

    coverage = source_coverage(picked, table)

    assert [(c.source, c.cheapest) for c in coverage] == [
        ("prodirectsport.ie", 117.0),
        ("uk.example", None),
    ]
