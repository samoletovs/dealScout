"""Tests for the prior-price reader (roadmap 1.4).

Since May 2022 an announced reduction in the EU must print the lowest price of the 30 days
before it (L). The reader must find it in each language a tracked shop writes, refuse
everything that is not an explicit 30-day low, tie it to this product's own price (never a
neighbour's), and store it on the observation without carrying a size.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

import dealscout.run_hunt as run_hunt
from dealscout.collector import collect, enrich, parse_product_tiles
from dealscout.collector.priorprice import LOWEST_HISTORICAL, MEDIAN, read_prior_price
from dealscout.discount import read_discount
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
