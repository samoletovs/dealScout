"""Clothing listings: category, sizes, branding and fabric per garment (dealscout.apparel)."""

from __future__ import annotations

import json

import pytest

from dealscout.apparel import (
    big_logo,
    classify,
    enrich,
    page_currency,
    price_for_size,
    read_page,
    shopify_json_url,
    size_matches,
)

COLLECTION = "https://shop.example.com/collections/sale/products.json?limit=250"


def _shopify(*products: dict) -> str:
    return json.dumps({"products": list(products)})


def _jumper(**changes) -> dict:
    node = {
        "handle": "merino-crew", "title": "Merino Crew Neck Jumper", "vendor": "Qbrand",
        "product_type": "Knitwear", "tags": ["Sale"],
        "body_html": "<p>Soft knit.</p><ul><li>Composition: 100% merino wool</li></ul>",
        "options": [{"name": "Colour"}, {"name": "Size"}],
        "variants": [
            {"option1": "Navy", "option2": "S", "price": "95.00", "compare_at_price": "190.00", "available": True},
            {"option1": "Navy", "option2": "M", "price": "95.00", "compare_at_price": "190.00", "available": False},
            {"option1": "Navy", "option2": "L", "price": "99.00", "compare_at_price": "190.00", "available": True},
        ],
    }
    node.update(changes)
    return node


@pytest.mark.parametrize(
    ("title", "category"),
    [
        ("Crew neck T-shirt", "tee"),
        ("Polo shirt", "shirt_casual"),
        ("Dress shirt", "shirt_formal"),
        ("Dress shirts", "shirt_formal"),
        ("Lietišķie krekli", "shirt_formal"),  # a stem on every word of a phrase
        ("Классическая рубашка", "shirt_formal"),
        ("Shirt dress", "dress"),
        ("Knitted dress", "dress"),
        ("Down jacket", "outerwear"),
        ("Suit trousers", "trousers"),
        ("Boot-cut jeans", "trousers"),
        ("Merino Crewneck", "knitwear"),
        ("Vilnas džemperis", "knitwear"),
        ("Шерстяной свитер", "knitwear"),
        ("Pull col rond en laine", "knitwear"),
        ("Pull-on trousers", "trousers"),
        ("Maglione di lana", "knitwear"),
        ("Silk blouse", "top"),
        ("Cashmere scarf", "accessory"),
        ("Gift card", ""),
    ],
)
def test_a_garment_is_placed_in_its_wardrobe_category(title, category):
    assert classify(title) == category


def test_the_shops_product_type_is_asked_before_the_title():
    assert classify("Oxford", kind="Shirts") == "shirt_casual"
    assert classify("Riviera", tags=("T-Shirts",)) == "tee"


@pytest.mark.parametrize(
    ("wanted", "offered", "matches"),
    [
        ("M", "M", True),
        ("M-L", "L", True),
        ("M-L", "XL", False),
        ("EU50", "IT 50", True),
        ("XL", "X-Large", True),
        ("XXL", "2XL", True),
        ("42,5", "42.5", True),
        ("37⅓", "37 1/3", True),
        ("M", "One size", True),
        ("38", "UK 10", False),  # UK 10 is a different number system, not EU 10
        ("W32 L34", "W32/L34", True),
        ("W32 L34", "W32/L32", False),  # same waist, wrong length
        ("W32 L34", "W32", True),  # the label states only the waist
    ],
)
def test_clothing_sizes_are_compared_as_clothes_are_sized(wanted, offered, matches):
    assert size_matches(wanted, offered) is matches


def test_a_two_number_label_is_a_waist_and_length_only_for_trousers():
    assert size_matches("W32 L34", "32/34", "trousers")
    assert size_matches("41", "41/42", "shirt_formal")


@pytest.mark.parametrize(
    ("title", "description", "big"),
    [
        ("Logo T-shirt", "", True),
        ("Cotton tee", "Bold logo print on the front.", True),
        ("Big Pony polo", "", True),
        ("Monogram scarf", "", True),
        ("Футболка с логотипом", "", True),
        ("Tonal logo hoodie", "", False),
        ("Merino crew", "Small embroidered logo at the chest.", False),
        ("Logo-free tee", "", False),
    ],
)
def test_big_logos_wordmarks_and_monograms_are_named_but_small_logos_are_not(title, description, big):
    assert bool(big_logo(title, description)) is big


def test_shopify_keeps_each_clothing_sizes_own_price_and_stock_and_reads_the_fabric():
    [jumper] = read_page(_shopify(_jumper()), COLLECTION, currency="EUR").products

    assert jumper.category == "knitwear"
    assert jumper.materials == {"wool": 1.0}
    assert jumper.sizes == frozenset({"S", "L"}) and jumper.sizes_known
    assert [(o.size, o.price, o.available) for o in jumper.size_offers] == [
        ("S", 95.0, True), ("M", 95.0, False), ("L", 99.0, True),
    ]
    assert price_for_size(jumper, "L").price == 99.0


def test_a_shopify_product_without_a_size_option_is_one_size():
    scarf = _jumper(title="Wool scarf", product_type="", options=[{"name": "Title"}],
                    variants=[{"title": "Default Title", "option1": "Default Title", "price": "60", "available": True}])

    [found] = read_page(_shopify(scarf), COLLECTION, currency="EUR").products

    assert size_matches("M", next(iter(found.sizes)))


def test_a_shopify_product_js_prices_in_cents():
    node = {"handle": "linen-shirt", "title": "Linen shirt", "vendor": "Qbrand", "type": "Shirts",
            "description": "<p>100% linen</p>", "options": ["Size"],
            "variants": [{"option1": "M", "price": 8500, "compare_at_price": 12000, "available": True}]}

    [shirt] = read_page(json.dumps(node), "https://shop.example.com/products/linen-shirt.js", "EUR").products

    assert (shirt.price, shirt.reference_price, shirt.materials) == (85.0, 120.0, {"linen": 1.0})


LISTING = """<html><head><meta property="og:price:currency" content="EUR">
<script type="application/ld+json">{"@type":"ItemList","itemListElement":[
 {"@type":"ListItem","item":{"@type":"Product","name":"Wool Overcoat","url":"/p/coat",
  "offers":{"@type":"Offer","price":"150.00","priceCurrency":"EUR"}}},
 {"@type":"ListItem","item":{"@type":"Product","name":"Linen Trousers","url":"/p/trousers",
  "offers":{"@type":"AggregateOffer","lowPrice":"49","highPrice":"79","priceCurrency":"EUR"}}}]}
</script></head><body>Our bestseller: 100% polyester rain shell</body></html>"""


def test_a_listings_page_text_is_never_one_products_fabric():
    reading = read_page(LISTING, "https://shop.example.com/sale")

    assert reading.platform == "ld+json" and reading.currency == "EUR"
    assert [(p.title, p.category, p.price, p.materials) for p in reading.products] == [
        ("Wool Overcoat", "outerwear", 150.0, {}), ("Linen Trousers", "trousers", 49.0, {}),
    ]


def test_a_product_page_adds_the_fabric_and_sizes_the_listing_left_unknown():
    coat = read_page(LISTING, "https://shop.example.com/sale").products[0]
    page = """<script type="application/ld+json">{"@type":"ProductGroup","name":"Wool Overcoat",
      "description":"Outer: 80% wool, 20% polyamide. Lining: 100% viscose.","hasVariant":[
      {"@type":"Product","size":"48","offers":{"price":"150","priceCurrency":"EUR","availability":"InStock"}},
      {"@type":"Product","size":"50","offers":{"price":"150","priceCurrency":"EUR","availability":"OutOfStock"}}]}
    </script>"""

    enriched = enrich(coat, page)

    assert enriched.materials == {"wool": 0.8, "polyamide": 0.2}
    assert enriched.sizes == frozenset({"48"}) and enriched.sizes_known


def test_shopify_states_its_currency_and_rate_in_the_page():
    html = 'Shopify.currency = {"active":"EUR","rate":"1.0"};'

    assert page_currency(html) == ("EUR", 1.0)


@pytest.mark.parametrize(
    ("url", "json_url"),
    [
        ("https://shop.example.com/collections/sale", COLLECTION),
        ("https://shop.example.com/en-eu/collections/sale?page=2",
         "https://shop.example.com/en-eu/collections/sale/products.json?limit=250"),
        ("https://shop.example.com/products/merino-crew", "https://shop.example.com/products/merino-crew.js"),
        ("https://shop.example.com/sale/men", ""),
    ],
)
def test_the_json_a_shopify_page_offers(url, json_url):
    assert shopify_json_url(url) == json_url
