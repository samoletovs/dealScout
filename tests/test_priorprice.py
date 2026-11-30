"""Tests for the prior-price reader (roadmap 1.4).

Since May 2022 an announced reduction in the EU must print the lowest price of the 30 days
before it (L). The reader must find it in each language a tracked shop writes, refuse
everything that is not an explicit 30-day low, tie it to the first place this product's own
price is printed (not a neighbour's, even at the same price), and store it on the
observation without carrying a size.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

import dealscout.run_hunt as run_hunt
from dealscout.collector import collect, enrich, parse_product_tiles
from dealscout.collector.priorprice import LOWEST_HISTORICAL, MEDIAN, read_prior_price
from dealscout.discount import UNVERIFIED, read_discount
from dealscout.models import LOWEST_PRIOR, Hunt, PriorPrice, Product, WatchItem
from dealscout.pricehistory import Observation, observe
from dealscout.variants import price_for_sizes

PRICE = 59.99
PRICE_BOX = '<div class="price"><span class="now">59,99 €</span></div>'


def _low(label: str, price: float = PRICE, was: tuple[float, ...] = ()) -> PriorPrice | None:
    """Read ``label`` printed under the product's own price box."""
    return read_prior_price(PRICE_BOX + label, [price], was)


# ------------------------------------------------------------------------- the labels


@pytest.mark.parametrize(
    "html",
    [
        "<p>Zemākā cena pēdējo 30 dienu laikā: <span>69,99&nbsp;€</span></p>",  # lv
        "<p>Mažiausia kaina per pastaruosius 30 dienų: 69,99 €</p>",  # lt
        "<p>Viimase 30 päeva madalaim hind: 69,99 €</p>",  # et
        "<p>Der niedrigste Preis der letzten 30 Tage: 69,99 €</p>",  # de
        "<p>Le prix le plus bas des 30 derniers jours : 69,99 €</p>",  # fr
        "<p>Il prezzo più basso degli ultimi 30 giorni: € 69,99</p>",  # it
        "<p>El precio más bajo de los últimos 30 días: 69,99 €</p>",  # es
        "<p>Najniższa cena z 30 dni przed obniżką: 69,99 zł</p>",  # pl
        "<p>Det lägsta priset under de senaste 30 dagarna: 69,99 kr</p>",  # sv
        "<p>Lowest price in the last 30 days: €69.99</p>",  # en
        "<p>Laagste prijs in de afgelopen 30 dagen: € 69,99</p>",  # nl (voetbalshop.nl)
        "<tr><td>Niedrigster Gesamtpreis der letzten 30 Tage</td><td>69,99 €</td></tr>",
    ],
)
def test_an_explicit_30_day_label_should_set_the_legal_low(html):
    low = _low(html)

    assert low is not None and low.is_legal_low
    assert (low.price, low.benchmark, low.days, low.for_price) == (69.99, LOWEST_PRIOR, 30, PRICE)


def test_a_label_ending_before_the_discount_should_still_be_read():
    # Decathlon LV's tile wording.
    tile = "<div><b>49,99 €</b><span>Zemākā cena 30 dienu laikā pirms atlaides</span> <i>59,99 €</i></div>"

    assert read_prior_price(tile, [49.99]).price == 59.99


def test_an_amount_printed_before_its_bracketed_label_should_be_read():
    html = "<span>€49.99</span> <span>€59.99 (lowest price in the last 30 days)</span>"

    assert read_prior_price(html, [49.99]).price == 59.99


def test_the_latvian_seven_day_window_should_be_kept_as_seven_days():
    # Cabinet Regulation No. 178, point 14.1: goods on sale for under 30 days use 7.
    low = _low("<p>Zemākā cena pēdējo 7 dienu laikā: 69,99 €</p>")

    assert (low.days, low.is_legal_low) == (7, True)


@pytest.mark.parametrize(
    ("html", "benchmark"),
    [
        ("<p>Median price over the last 30 days: €80.00</p>", MEDIAN),  # Zalando's kind
        ("<p>Lowest historical price: €45.00</p>", LOWEST_HISTORICAL),  # COS's kind
    ],
)
def test_another_benchmark_should_be_recorded_as_what_it_is_and_never_as_l(html, benchmark):
    low = _low(html)
    boot = Product("adidas F50 Elite FG", "football_boots", PRICE, 120.0, "EUR", "u", prior_price=low)

    assert low.benchmark == benchmark and not low.is_legal_low
    assert read_discount(boot).prior_low is None


@pytest.mark.parametrize(
    "html",
    [
        "<p>Lowest price: €45.00</p>",  # no window
        "<p>Prior price: €45.00</p>",  # the legal term, but no stated window
        "<p>We show the lowest price in the last 30 days.</p><p>Free delivery over €50</p>",
        "<div>Lowest price in the last 30 days</div><div>Free delivery over €50</div>",
        "<p>Lowest price in the last 30 days: -30%</p>",
        '<script>var t={"omnibus":"Lowest price in the last 30 days: 12.00 €"}</script><p>€59.99</p>',
    ],
)
def test_anything_short_of_an_explicit_30_day_low_beside_its_amount_should_read_as_nothing(html):
    assert _low(html) is None


def test_on_a_page_with_several_lows_the_one_beside_the_product_price_should_win():
    page = (
        "<div class='product'><b>€59.99</b><s>€99.99</s>"
        "<p>Lowest price in the last 30 days: €79.99</p></div>"
        "<div class='also-like'><b>€35.00</b><p>Lowest price in the last 30 days: €45.00</p></div>"
    )

    assert read_prior_price(page, [59.99], [99.99]).price == 79.99
    assert read_prior_price(page, [12.34], [99.99]) is None  # this product's price is nowhere


def test_a_low_printed_with_no_price_of_this_product_beside_it_should_read_as_nothing():
    assert read_prior_price("<p>Lowest price in the last 30 days: €69.99</p>", [PRICE]) is None


def test_a_german_price_box_should_keep_its_low_below_the_tax_and_delivery_notes():
    # 11teamsports' layout: the price, two lines of words, the UVP, then the low. Lines of
    # words alone do not end the price block.
    box = (
        "<div class='price'>59,99 €</div><div>inkl. MwSt.</div><div>zzgl. Versandkosten</div>"
        "<div>UVP 130,00 €</div><div>Der niedrigste Preis der letzten 30 Tage: 99,99 €</div>"
    )

    assert read_prior_price(box, [59.99], [130.0]).price == 99.99


def test_a_regular_price_should_not_pass_for_a_was_price():
    # Magento 1 marks an unreduced product's current price "regular-price". A neighbour's,
    # between this product's price and the neighbour's low, is a price of another product.
    page = PRICE_BOX + (
        "<div class='related'>adidas F50 League FG"
        "<div><span class='regular-price'>89,99 €</span></div>"
        "<p>Lowest price in the last 30 days: 89,99 €</p></div>"
    )

    assert read_prior_price(page, [PRICE]) is None


def test_a_price_printed_twice_in_one_box_should_still_carry_its_low():
    # Shopify's Dawn theme prints the regular price (hidden by CSS on sale) before the struck
    # "was" and the sale price, which is the same amount. It is still one price box.
    box = (
        '<div class="price price--on-sale"><div class="price__regular">'
        '<span>Regular price</span><span class="price-item price-item--regular">€59,99</span></div>'
        '<div class="price__sale"><span>Regular price</span>'
        '<span><s class="price-item price-item--regular">€130,00</s></span>'
        '<span>Sale price</span><span class="price-item price-item--sale">€59,99</span></div></div>'
        "<p>Lowest price in the last 30 days: €99,99</p>"
    )

    assert read_prior_price(box, [PRICE]).price == 99.99


def test_a_same_priced_neighbour_outside_the_block_should_not_lend_its_low_without_a_link():
    # This boot is not reduced. Far below its price box, a related tile at the same price
    # prints a low and links to its own page only after it.
    details = "<p>" + "Kangaroo leather upper, firm-ground studs. " * 10 + "</p>"
    page = PRICE_BOX + details + (
        "<div class='related'><b>59,99 €</b><p>Lowest price in the last 30 days: 69,99 €</p>"
        "<a href='/f50'>adidas F50 Elite FG</a></div>"
    )

    assert read_prior_price(page, [PRICE]) is None


# ------------------------------------------------------------------ read where pages are


def _allow(monkeypatch, page: str) -> None:
    async def _robots(_url):
        return True

    async def _fetch(_url, *_a, **_kw):
        return page

    monkeypatch.setattr("dealscout.collector.robots_allows", _robots)
    monkeypatch.setattr("dealscout.collector.fetch", _fetch)


def _page(price: str, was: str | None, label: str) -> str:
    return (
        '<html><head><meta property="og:title" content="adidas Predator Elite FG"></head><body>'
        f'<span itemprop="price" content="{price}">{price} €</span>'
        + (f'<span class="wasPrice">{was} €</span>' if was else "")
        + f"<p>{label}</p></body></html>"
    )


def test_a_product_page_should_carry_its_printed_low(monkeypatch):
    _allow(monkeypatch, _page("95.00", "130.00", "Zemākā cena pēdējo 30 dienu laikā: 95,00 €"))

    product = asyncio.run(collect(WatchItem("https://shop.example/p", "football_boots")))

    assert (product.prior_price.price, product.prior_price.for_price) == (95.0, 95.0)


def test_a_page_read_to_confirm_a_feed_product_should_add_the_low(monkeypatch):
    # Shopify JSON never carries the label; the product page does.
    _allow(monkeypatch, _page("95.00", None, "Lowest price in the last 30 days: €120.00"))
    feed = Product("adidas Predator Elite FG", "football_boots", 95.0, 130.0, "EUR", "https://shop.example/p")

    product = asyncio.run(enrich(feed, delay=0))

    assert product.prior_price.price == 120.0


def test_each_tile_should_carry_only_its_own_low():
    listing = (
        '<div class="product-item"><a class="product-item-link" href="/a">adidas F50 Elite FG</a>'
        '<span class="price">49,99 €</span><p>Zemākā cena 30 dienu laikā pirms atlaides 59,99 €</p></div>'
        '<div class="product-item"><a class="product-item-link" href="/b">Nike Phantom 6 Elite FG</a>'
        '<span class="price">89,99 €</span></div>'
    )

    tiles = {p.title: p.prior_price for p in parse_product_tiles(listing, "https://shop.lv/c", "football_boots")}

    assert tiles["adidas F50 Elite FG"].price == 59.99
    assert tiles["Nike Phantom 6 Elite FG"] is None


def test_a_related_product_s_low_should_never_become_this_product_s(monkeypatch):
    # This boot is not reduced, so it prints no low; the related boot under it does.
    _allow(
        monkeypatch,
        '<html><body><span itemprop="price" content="60.00">60,00 €</span>'
        '<div class="related"><a href="/m">Nike Mercurial Vapor 17 Elite FG</a> <b>199,99 €</b>'
        "<p>Lowest price in the last 30 days: 199,99 €</p></div></body></html>",
    )

    product = asyncio.run(collect(WatchItem("https://shop.example/p", "football_boots")))

    assert product.price == 60.0 and product.prior_price is None


def test_a_neighbour_priced_like_this_product_should_not_take_its_low(monkeypatch):
    # The related boot's low is €59.99, this boot's price. The low beside this boot wins.
    _allow(
        monkeypatch,
        '<html><body><span itemprop="price" content="59.99">59,99 €</span>'
        '<span class="wasPrice">99,99 €</span>'
        "<p>Lowest price in the last 30 days: 79,99 €</p>"
        '<div class="related"><a href="/b">adidas F50 League FG</a> <b>49,99 €</b>'
        "<p>Lowest price in the last 30 days: 59,99 €</p></div></body></html>",
    )

    product = asyncio.run(collect(WatchItem("https://shop.example/p", "football_boots")))

    assert product.prior_price.price == 79.99


def _neighbour(price: str, low: str) -> str:
    """A related boot under this one, reduced from €79,99 to ``price``, printing ``low``."""
    return (
        '<div class="related"><a href="/f50">adidas F50 Elite FG</a>'
        f"<div><s>79,99 €</s> <b>{price} €</b></div>"
        f"<p>Lowest price in the last 30 days: {low} €</p></div>"
    )


def test_an_unreduced_product_should_not_take_the_low_of_a_neighbour_at_its_price(monkeypatch):
    # This boot costs €59,99 and is not reduced. The related F50 was cut to the same €59,99
    # and prints its own low. Only the first €59,99 on the page is this boot's.
    _allow(
        monkeypatch,
        '<html><body><span itemprop="price" content="59.99">59,99 €</span>'
        + _neighbour("59,99", "69,99")
        + "</body></html>",
    )

    product = asyncio.run(collect(WatchItem("https://shop.example/p", "football_boots")))

    assert product.price == 59.99 and product.prior_price is None


def test_a_price_in_the_page_title_should_not_count_as_the_first_place_it_is_printed():
    page = (
        "<html><head><title>adidas Predator Elite FG | 59,99 € | Shop</title></head><body>"
        '<header><a href="/">Shop</a> <a href="/boots">Football boots</a></header>'
        + PRICE_BOX
        + "<p>Lowest price in the last 30 days: 69,99 €</p></body></html>"
    )

    assert read_prior_price(page, [PRICE]).price == 69.99


def test_a_neighbour_s_low_should_not_call_this_product_s_markdown_fake(monkeypatch):
    # This boot's own low sits in its details, out of reach of its price box. The related
    # boot at the same €59,99 prints €59,99 as its low, which says nothing about this one.
    details = "<p>" + "Kangaroo leather upper, firm-ground studs. " * 10 + "</p>"
    _allow(
        monkeypatch,
        '<html><body><span itemprop="price" content="59.99">59,99 €</span>'
        '<span class="wasPrice">130,00 €</span>'
        + details
        + "<p>Lowest price in the last 30 days: 99,99 €</p>"
        + _neighbour("59,99", "59,99")
        + "</body></html>",
    )

    product = asyncio.run(collect(WatchItem("https://shop.example/p", "football_boots")))

    assert product.prior_price is None
    assert read_discount(product).verdict == UNVERIFIED


def test_a_neighbour_s_price_should_not_pass_for_a_was_price_because_another_strikes_it():
    # The F50 under this boot was cut to €64,99. The next boot's "was" is also €64,99, but
    # that is where the next boot is printed. Under the F50's name it is the F50's price.
    page = PRICE_BOX + _neighbour("64,99", "69,99") + (
        '<div class="related"><a href="/x">Nike Phantom 6 Academy FG</a>'
        "<div><s>64,99 €</s> <b>39,99 €</b></div></div>"
    )

    assert read_prior_price(page, [PRICE]) is None


_LDJSON = (
    '<script type="application/ld+json">{"@type": "Product", "name": "adidas Predator Elite FG",'
    ' "offers": {"@type": "Offer", "price": "59.99", "priceCurrency": "EUR"}}</script>'
)


@pytest.mark.parametrize(
    "was",
    [
        "<s>130,00 €</s>",
        "<del><span><bdi>130,00&nbsp;<span>€</span></bdi></span></del>",  # WooCommerce
        '<span class="old-price"><span class="price">130,00 €</span></span>',  # Magento
        '<span id="lblTicketPrice">130,00 €</span>',  # Sports Direct
        '<span class="price uvp">130,00 €</span>',
        # Magento 2: the amount sits in spans nested inside the old-price span.
        '<span class="old-price"><span class="price-container"><span class="price-label">'
        'Regular Price</span> <span class="price-wrapper"><span class="price">130,00 €</span>'
        "</span></span></span>",
        # Shopware 6 (11teamsports)
        '<span class="product-detail-list-price-wrapper"><span class="list-price-price">'
        "130,00 €*</span></span>",
        '<span class="compare-at-price">130,00 €</span>',  # Shopify themes
        '<span class="product__price product__price--compare">130,00 €</span>',
        '<span class="original-price">130,00 €</span>',
        '<span class="text-sm line-through">130,00 €</span>',  # Tailwind
    ],
)
def test_a_was_price_the_page_marks_should_count_as_this_product_s_own(monkeypatch, was):
    # ld+json rarely states W, so the caller does not know it; the page marks it. On its own
    # line between the price and the low, it is still this product's price box.
    _allow(
        monkeypatch,
        _LDJSON
        + f"<div class='price'>59,99 €</div><div>{was}</div>"
        + "<div>Lowest price in the last 30 days: 99,99 €</div>",
    )

    product = asyncio.run(collect(WatchItem("https://shop.example/p", "football_boots")))

    assert product.reference_price is None
    assert (product.prior_price.price, product.prior_price.for_price) == (99.99, 59.99)


@pytest.mark.parametrize(
    "neighbour",
    [
        'adidas F50 Elite FG <span class="old-price"></span> 89,99 €',  # an empty "was" element
        "adidas F50 Elite FG <s>Sold out</s> 89,99 €",
        'adidas F50 Elite FG <span class="rrp-info">RRP</span> 89,99 €',  # a caption, no amount
        'adidas F50 Elite FG <span class="bold-price">89,99 €</span>',  # not an "old-price"
        'adidas F50 Elite FG <span class="wishlist-price">89,99 €</span>',  # not a "list-price"
    ],
)
def test_an_amount_no_was_element_prints_should_not_pass_for_a_was_price(neighbour):
    # The F50 under this unreduced boot costs €89,99 and prints its own low. Its price sits
    # beside a "was" element that prints no amount, or in a class that only contains a
    # marker inside another word, so it is the F50's price and the low is the F50's.
    page = PRICE_BOX + f"<div>{neighbour}</div><p>Lowest price in the last 30 days: 69,99 €</p>"

    assert read_prior_price(page, [PRICE]) is None


def test_a_struck_amount_below_the_price_should_not_pass_for_its_was_price():
    # A "was" price is above the price it was struck beside. A struck €49,99 under this
    # €59,99 boot belongs to some other product, and so may the low after it.
    page = PRICE_BOX + (
        "<div>Shin guards <s>49,99 €</s></div><p>Lowest price in the last 30 days: 69,99 €</p>"
    )

    assert read_prior_price(page, [PRICE]) is None


_SIZE_TABLE_PAGE = (
    '<html><body><script>var d = "{'
    '\\"stock\\":[{\\"name\\":\\"EU 37\\",\\"availability\\":\\"in stock\\",'
    '\\"price\\":\\"89.95\\",\\"recommended_retail_price\\":\\"119.95\\"}]'
    '}";</script>'
    "<div class='price'>89,95 €</div><div>119,95 €</div>"
    "<div>Lowest price in the last 30 days: 99,95 €</div></body></html>"
)


def test_a_page_s_size_table_should_lend_its_prices_and_rrp_to_the_reading(monkeypatch):
    # The feed priced the listing at €44,95 and knew no RRP. The page's size table prices
    # EU 37 at €89,95 with an RRP of €119,95, and the page prints both, unmarked, above its low.
    _allow(monkeypatch, _SIZE_TABLE_PAGE)
    feed = Product("adidas Predator Elite FG", "football_boots", 44.95, None, "EUR", "https://shop.example/p")

    product = asyncio.run(enrich(feed, delay=0))

    assert (product.prior_price.price, product.prior_price.for_price) == (99.95, 89.95)


_SIZED_PAGE = (
    '<script type="application/ld+json">{"@type": "Product", "name": "adidas Predator Elite FG",'
    ' "offers": [{"@type": "Offer", "size": "37.33", "price": "95.00", "priceCurrency": "EUR"},'
    ' {"@type": "Offer", "size": "44", "price": "55.00", "priceCurrency": "EUR"}]}</script>'
    '<div class="price"><span>95,00 €</span></div><p>Lowest price in the last 30 days: €100.00</p>'
)


def test_a_low_should_belong_to_the_size_price_it_was_printed_beside(monkeypatch):
    # The page shows EU 37⅓ at €95 and prints its low there; EU 44 costs €55, and the
    # shop said nothing about that price.
    _allow(monkeypatch, _SIZED_PAGE)
    product = asyncio.run(collect(WatchItem("https://shop.example/p", "football_boots")))

    wanted = price_for_sizes(product, ["37.33"])
    other = price_for_sizes(product, ["44"])

    assert product.prior_price.for_price == 95.0
    assert read_discount(wanted).prior_low == 100.0
    assert read_discount(other).prior_low is None
    assert observe([other])[0].prior_price is None


def _two_sizes(box: str) -> str:
    """EU 37⅓ on show at €69,99, was €99,99; EU 44 sells at €99,99, the same amount."""
    return (
        '<script type="application/ld+json">{"@type": "Product", "name": "adidas Predator Elite FG",'
        ' "offers": [{"@type": "Offer", "size": "37.33", "price": "69.99", "priceCurrency": "EUR",'
        ' "availability": "https://schema.org/InStock", "priceSpecification": {"price": "99.99"}},'
        ' {"@type": "Offer", "size": "44", "price": "99.99", "priceCurrency": "EUR",'
        ' "availability": "https://schema.org/InStock", "priceSpecification": {"price": "129.99"}}]}'
        f"</script><div class='price'>{box}</div><p>Lowest price in the last 30 days: 79,99 €</p>"
    )


@pytest.mark.parametrize(
    "box",
    [
        "<span>69,99 €</span> <s>99,99 €</s>",
        # Magento 2: the special price, then the old price.
        '<span class="special-price"><span class="price">69,99 €</span></span> '
        '<span class="old-price"><span class="price">99,99 €</span></span>',
        # Shopware 6: "with-list-price" sits on the current price, saying it has a list price.
        '<p class="product-detail-price with-list-price">69,99 €*</p>'
        '<span class="product-detail-list-price-wrapper"><span class="list-price-price">99,99 €*'
        "</span></span>",
    ],
)
def test_a_struck_price_another_size_sells_at_should_not_take_the_low(monkeypatch, box):
    # The box prints the price on show and then its struck "was". EU 44 happens to sell at
    # that "was" amount, but the low was printed for the price the box sells at.
    _allow(monkeypatch, _two_sizes(box))
    product = asyncio.run(collect(WatchItem("https://shop.example/p", "football_boots")))

    assert product.prior_price.for_price == 69.99
    assert read_discount(price_for_sizes(product, ["37.33"])).prior_low == 79.99
    assert read_discount(price_for_sizes(product, ["44"])).prior_low is None


def test_a_struck_price_alone_above_the_low_should_not_take_it(monkeypatch):
    # The price on show is printed out of reach above; only its struck "was" sits over the
    # low. EU 44 sells at that amount, yet the low was printed for some other price.
    details = "<p>" + "Kangaroo leather upper, firm-ground studs. " * 10 + "</p>"
    _allow(monkeypatch, _two_sizes(f"<span>69,99 €</span>{details}<s>99,99 €</s>"))

    product = asyncio.run(collect(WatchItem("https://shop.example/p", "football_boots")))

    assert product.prior_price is None


# ------------------------------------------------------------------------- the price log


def test_the_low_should_be_stored_on_the_observation_with_its_benchmark_and_window():
    boot = Product(
        "adidas Predator Elite FG", "football_boots", 95.0, 130.0, "EUR", "https://shop.example/p",
        prior_price=PriorPrice(95.0, days=30, label="Zemākā cena pēdējo 30 dienu laikā", for_price=95.0),
    )

    (line,) = observe([boot], ("37.33",))
    data = json.loads(line.to_json())
    plain = json.loads(observe([Product("x", "football_boots", 95.0, None, "EUR", "https://s.example/x")])[0].to_json())

    assert (data["prior_price"], data["prior_benchmark"], data["prior_days"]) == (95.0, LOWEST_PRIOR, 30)
    assert set(data) - set(plain) == {"prior_price", "prior_benchmark", "prior_days"}
    assert Observation.from_dict(data).prior_price == 95.0


# --------------------------------------------------- end to end: the done-when of 1.4


def test_printed_lows_should_reach_the_email_flagged_and_the_price_log(monkeypatch, tmp_path):
    pages = {
        # P >= L: no lawful reduction at all, so the shop's "was" is no markdown either.
        "https://komanda.lv/products/predator-elite-fg": _page(
            "95.00", "130.00", "Zemākā cena pēdējo 30 dienu laikā: 95,00 €"
        ),
        # A genuine reduction against the shop's own low, overstated by its "was" (W > L).
        "https://www.11teamsports.com/de-de/p/predator-elite-fg": _page(
            "60.00", "130.00", "Der niedrigste Preis der letzten 30 Tage: 100,00 €"
        ),
    }
    outbox: list[str] = []

    async def _robots(_url):
        return True

    async def _fetch(url, *_a, **_kw):
        return pages[url]

    async def _scout(*_a, **_kw):
        return [await collect(WatchItem(url, "football_boots")) for url in pages]

    async def _no_feedback():
        return []

    async def _send(_subject, body):
        outbox.append(body)
        return True

    hunt = Hunt(id="boots", label="Boots", category="football_boots", good_offer=150.0)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DEALSCOUT_PRICE_HISTORY_DIR", raising=False)
    monkeypatch.delenv("DEALSCOUT_SUCCESSORS_PATH", raising=False)
    monkeypatch.setattr("dealscout.collector.robots_allows", _robots)
    monkeypatch.setattr("dealscout.collector.fetch", _fetch)
    monkeypatch.setattr(run_hunt, "load_config", lambda _p: {"scrape": {"delay_seconds": 0}})
    monkeypatch.setattr(run_hunt, "load_hunts", lambda _c, _o="": [hunt])
    monkeypatch.setattr(run_hunt, "scout", _scout)
    monkeypatch.setattr(run_hunt, "read_feedback", _no_feedback)
    monkeypatch.setattr(run_hunt, "send_email", _send)

    asyncio.run(run_hunt.run(Path("config.example.yaml")))

    (body,) = outbox
    assert "not below the shop's 30-day low €95" in body
    assert "shop says “was €130” — not a real markdown" in body
    assert "−40% vs the shop's 30-day low €100" in body
    assert "shop says “was €130”, above its own 30-day low" in body
    logged = [
        json.loads(line)
        for shard in (tmp_path / "prices").glob("*.jsonl")
        for line in shard.read_text(encoding="utf-8").splitlines()
    ]
    assert sorted((o["prior_price"], o["prior_benchmark"], o["prior_days"]) for o in logged) == [
        (95.0, LOWEST_PRIOR, 30),
        (100.0, LOWEST_PRIOR, 30),
    ]


def test_a_feed_find_claiming_a_markdown_should_have_its_page_read_for_the_low(monkeypatch, tmp_path):
    # Shopify JSON carries sizes and a "was" price but never the printed low, so a sale find
    # never needed its own page before, and the shops the owner buys from most stored no L.
    url = "https://komanda.lv/products/predator-elite-fg"
    feed = Product(
        "adidas Predator Elite FG", "football_boots", 95.0, 130.0, "EUR", url,
        brand="adidas", source="komanda.lv", sizes=frozenset({"37.33"}), sizes_known=True,
    )
    page = _page("95.00", "130.00", "Zemākā cena pēdējo 30 dienu laikā: 120,00 €")
    fetched: list[str] = []
    outbox: list[str] = []

    async def _robots(_url):
        return True

    async def _fetch(target, *_a, **_kw):
        fetched.append(target)
        return page

    async def _scout(*_a, **_kw):
        return [feed]

    async def _no_feedback():
        return []

    async def _send(_subject, body):
        outbox.append(body)
        return True

    hunt = Hunt(id="boots", label="Boots", category="football_boots", good_offer=150.0)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DEALSCOUT_PRICE_HISTORY_DIR", raising=False)
    monkeypatch.delenv("DEALSCOUT_SUCCESSORS_PATH", raising=False)
    monkeypatch.setattr("dealscout.collector.robots_allows", _robots)
    monkeypatch.setattr("dealscout.collector.fetch", _fetch)
    monkeypatch.setattr(run_hunt, "load_config", lambda _p: {"scrape": {"delay_seconds": 0}})
    monkeypatch.setattr(run_hunt, "load_hunts", lambda _c, _o="": [hunt])
    monkeypatch.setattr(run_hunt, "scout", _scout)
    monkeypatch.setattr(run_hunt, "read_feedback", _no_feedback)
    monkeypatch.setattr(run_hunt, "send_email", _send)

    asyncio.run(run_hunt.run(Path("config.example.yaml")))

    assert fetched == [url]
    (body,) = outbox
    assert "−21% vs the shop's 30-day low €120" in body
    assert "shop says “was €130”, above its own 30-day low" in body
    logged = [
        json.loads(line)
        for shard in (tmp_path / "prices").glob("*.jsonl")
        for line in shard.read_text(encoding="utf-8").splitlines()
    ]
    assert [(o["prior_price"], o["prior_benchmark"]) for o in logged] == [(120.0, LOWEST_PRIOR)]


def test_a_find_read_from_its_own_page_should_not_be_fetched_again_for_its_low(monkeypatch, tmp_path):
    # The scout read this boot from its own page: sizes and a "was" price in its ld+json, no
    # low printed. Fetching the page again could not find one.
    url = "https://shop.example/products/predator-elite-fg"
    page = (
        '<script type="application/ld+json">{"@type": "Product", "name": "adidas Predator Elite FG",'
        ' "offers": [{"@type": "Offer", "size": "37.33", "price": "95.00", "priceCurrency": "EUR",'
        ' "availability": "https://schema.org/InStock", "priceSpecification": {"price": "130.00"}}]}'
        "</script><div class='price'>95,00 €</div>"
    )
    fetched: list[str] = []

    async def _robots(_url):
        return True

    async def _fetch(target, *_a, **_kw):
        fetched.append(target)
        return page

    async def _scout(*_a, **_kw):
        return [await collect(WatchItem(url, "football_boots"))]

    async def _no_feedback():
        return []

    async def _send(_subject, _body):
        return True

    hunt = Hunt(id="boots", label="Boots", category="football_boots", good_offer=150.0)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DEALSCOUT_PRICE_HISTORY_DIR", raising=False)
    monkeypatch.delenv("DEALSCOUT_SUCCESSORS_PATH", raising=False)
    monkeypatch.setattr("dealscout.collector.robots_allows", _robots)
    monkeypatch.setattr("dealscout.collector.fetch", _fetch)
    monkeypatch.setattr(run_hunt, "load_config", lambda _p: {"scrape": {"delay_seconds": 0}})
    monkeypatch.setattr(run_hunt, "load_hunts", lambda _c, _o="": [hunt])
    monkeypatch.setattr(run_hunt, "scout", _scout)
    monkeypatch.setattr(run_hunt, "read_feedback", _no_feedback)
    monkeypatch.setattr(run_hunt, "send_email", _send)

    asyncio.run(run_hunt.run(Path("config.example.yaml")))

    assert fetched == [url]
