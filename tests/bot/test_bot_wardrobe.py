"""The private wardrobe run, end to end over a fake web (dealbot.wardroberun)."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from botfakes import FakeWeb, html, json_body, no_sleep, public_resolver, run
from conftest import OWNER, WIFE
from dealbot.cards import card_key
from dealbot.pagefetch import GuardedFetcher, RawResponse
from dealbot.profile import Need, Page, Profile
from dealbot.repos import PAGES, PRICES
from dealbot.settings import Settings
from dealbot.wardroberun import Candidate, check_page, load_rules, run_wardrobe
from dealscout import channels
from dealscout.landedcost import LandedCost
from dealscout.pricehistory import PriceMemory
from dealscout.wardrobe import Finding

RULES = load_rules(Settings())
SHOP_SALE = "https://shop.example.com/collections/sale"
SHOP_JSON = "https://shop.example.com/collections/sale/products.json?limit=250"
SHARED = "https://html.example.org/sale"
EU_SALE = "https://eu-shop.example.com/sale"
BLOCKED = "https://blocked.example.net/sale"
FLAKY = "https://flaky.example.net/sale"


def _variant(size: str, price: float, available: bool = True, was: float | None = None) -> dict:
    return {"option1": size, "price": f"{price:.2f}", "available": available,
            "compare_at_price": f"{was:.2f}" if was else None}


def _product(handle: str, title: str, kind: str, body: str, *variants: dict, vendor: str = "Qbrand") -> dict:
    return {"handle": handle, "title": title, "vendor": vendor, "product_type": kind, "tags": [],
            "body_html": body, "options": [{"name": "Size"}], "variants": list(variants)}


SHOPIFY = {"products": [
    _product("merino-crew", "Merino Crew", "Knitwear", "<p>100% merino wool</p>",
             _variant("S", 45, False, 190), _variant("M", 45, True, 190)),
    _product("lambswool-crew", "Lambswool Crew", "Knitwear", "100% wool", _variant("M", 40), vendor="Zbrand"),
    _product("logo-sweat", "Logo Sweatshirt", "Knitwear", "100% cotton", _variant("M", 30)),
    _product("soft-crew", "Soft Crew", "Knitwear", "30% wool, 70% acrylic", _variant("M", 35)),
    _product("wool-trousers", "Wool Trousers", "Trousers", "<p>Relaxed fit.</p>", _variant("W32/L34", 40)),
]}
TROUSERS_PAGE = """<script type="application/ld+json">{"@type":"Product","name":"Wool Trousers",
  "description":"Composition: 100% virgin wool","offers":{"price":"40","priceCurrency":"EUR"}}</script>"""
SHARED_PAGE = """<script type="application/ld+json">{"@type":"ItemList","itemListElement":[
 {"@type":"ListItem","item":{"@type":"Product","name":"Linen Dress","url":"/p/linen-dress",
   "offers":{"@type":"Offer","price":"70","priceCurrency":"EUR"}}},
 {"@type":"ListItem","item":{"@type":"Product","name":"Silk Blouse","url":"/p/silk-blouse",
   "offers":{"@type":"Offer","price":"50","priceCurrency":"EUR"}}}]}</script>"""
DRESS_PAGE = """<script type="application/ld+json">{"@type":"ProductGroup","name":"Linen Dress",
 "description":"100% linen","hasVariant":[
 {"@type":"Product","size":"38","offers":{"price":"70","priceCurrency":"EUR","availability":"InStock"}},
 {"@type":"Product","size":"40","offers":{"price":"70","priceCurrency":"EUR","availability":"OutOfStock"}}]}
</script>"""
EU_PAGE = """<script type="application/ld+json">{"@type":"Product","name":"Cashmere Crew","url":"/p/cashmere",
 "category":"Knitwear","material":"100% cashmere","offers":{"price":"80","priceCurrency":"EUR"}}</script>"""


def _web() -> FakeWeb:
    return FakeWeb({
        SHOP_SALE: html('<script>Shopify.shop = "q"; Shopify.currency = {"active":"EUR","rate":"1.0"};</script>'),
        SHOP_JSON: json_body(SHOPIFY),
        "https://shop.example.com/products/wool-trousers": html(TROUSERS_PAGE),
        SHARED: html(SHARED_PAGE),
        "https://html.example.org/p/linen-dress": html(DRESS_PAGE),
        EU_SALE: html(EU_PAGE),
        "https://blocked.example.net/robots.txt": html("User-agent: *\nDisallow: /\n"),
        "https://flaky.example.net/sale": RawResponse(503, {}, b""),
    })


@pytest.fixture(autouse=True)
def eu_shop(monkeypatch):
    """eu-shop.example.com is a mapped EU shop with €5 delivery: its delivered price is known."""
    real = channels.for_host
    shop = replace(channels.load().get("benetton-lv"), name="EU shop", hosts=("eu-shop.example.com",),
                   delivery_cost=5.0, free_over=None)
    monkeypatch.setattr(channels, "for_host",
                        lambda host: shop if channels.normalise_host(host) == "eu-shop.example.com" else real(host))


def _household(store, him_pages=(SHOP_SALE, SHARED, EU_SALE), her_pages=(SHARED, BLOCKED), **him):
    store.add_member(OWNER, via="admin")
    store.add_member(WIFE, via="link")
    store.save_profile(OWNER, Profile(
        brands=["Qbrand"], avoid=["Zbrand"], sizes={"knitwear": "M", "trousers": "W32 L34"},
        pages=[Page(url) for url in him_pages], **him,
    ))
    store.save_profile(WIFE, Profile(
        language="ru", sizes={"dress": "38"},
        needs=[Need(item="linen dress", size="38", max_price=80.0, deadline="2026-12-20")],
        pages=[Page(url) for url in her_pages],
    ))


def _run(store, telegram, clock, web):
    fetcher = GuardedFetcher(transport=web, resolver=public_resolver, sleep=no_sleep)
    return run(run_wardrobe(store, telegram, rules=RULES, fetcher=fetcher, now=clock))


def _cards(telegram, chat_id) -> list[str]:
    return [m["text"].splitlines()[1] if m["text"].startswith(("🟢", "🟡", "🆕", "📉", "🔄")) else m["text"].splitlines()[0]
            for m in telegram.messages if m["chat_id"] == chat_id and m["reply_markup"]
            and "inline_keyboard" in m["reply_markup"]]


def test_each_member_gets_their_own_cards_from_their_own_pages(store, telegram, clock):
    web = _web()
    _household(store)

    report = _run(store, telegram, clock, web)

    his = "\n".join(telegram.texts(OWNER))
    hers = "\n".join(telegram.texts(WIFE))
    assert "🧥 Wardrobe — your watched pages" in his
    assert {"Qbrand Merino Crew", "Qbrand Wool Trousers", "Cashmere Crew"} <= set(_cards(telegram, OWNER))
    for rejected in ("Lambswool", "Logo Sweatshirt", "Soft Crew", "Linen Dress"):
        assert rejected not in his
    assert _cards(telegram, WIFE) == ["Linen Dress"]
    assert "под твой список: linen dress" in hers.lower()
    assert "нет ценовых порогов" in hers  # a dress has no band: shown for her need
    assert (report.pages, report.read, report.failed) == (4, 3, 1)


def test_a_page_two_members_watch_is_fetched_once(store, telegram, clock):
    web = _web()
    _household(store)

    _run(store, telegram, clock, web)

    assert web.urls.count(SHARED) == 1


def test_a_garment_whose_delivered_price_is_unknown_never_ranks_above_a_priced_one(store, telegram, clock):
    _household(store)

    _run(store, telegram, clock, _web())

    # The cashmere crew scores lowest (good band, no favourite) but is the only card whose
    # delivered price is known: the EU shop is mapped, the Shopify shop is not.
    assert _cards(telegram, OWNER)[0] == "Cashmere Crew"
    first = next(m for m in telegram.messages if m["chat_id"] == OWNER and "Cashmere Crew" in m["text"])
    assert "🚚 €85 with delivery" in first["text"]
    trousers = next(m for m in telegram.messages if m["chat_id"] == OWNER and "Wool Trousers" in m["text"])
    assert "Delivered price unknown: this shop is not in the channel map" in trousers["text"]


def test_the_candidate_order_puts_unknown_delivered_prices_last_whatever_the_score():
    def candidate(score: float, undetermined: str) -> Candidate:
        landed = LandedCost(floor=50.0, total=None if undetermined else 50.0, parts=(("goods", 50.0),),
                            undetermined=undetermined)
        return Candidate(Finding(True, score=score), landed, PriceMemory(0, 0.0, False))

    ranked = sorted([candidate(90.0, "not known"), candidate(10.0, "")], key=lambda c: c.order)

    assert [c.finding.score for c in ranked] == [10.0, 90.0]


def test_listings_that_leave_fabric_or_size_unknown_are_read_from_their_own_page(store, telegram, clock):
    _household(store)

    report = _run(store, telegram, clock, _web())

    trousers = next(m["text"] for m in telegram.messages if "Wool Trousers" in m["text"])
    dress = next(m["text"] for m in telegram.messages if "Linen Dress" in m["text"])
    assert "🧶 100% wool" in trousers
    assert "🧶 100% linen" in dress and "📏 В наличии: 38" in dress
    assert report.enriched == 2


def test_the_shops_was_price_is_shown_as_its_claim_and_history_is_honest(store, telegram, clock):
    _household(store)

    _run(store, telegram, clock, _web())

    jumper = next(m["text"] for m in telegram.messages if "Merino Crew" in m["text"])
    assert 'shop\'s "was" €190 (its claim)' in jumper
    assert "%" not in jumper.split("\n")[2]  # no percentage derived from the claim
    assert "🕒 Not enough price history yet" in jumper
    assert "📏 M in stock" in jumper


def test_price_memory_is_private_per_member_and_says_when_a_price_is_the_lowest(store, telegram, clock):
    _household(store)
    web = _web()
    for day in range(10):
        _run(store, telegram, clock, web)
        clock.advance(days=1)
    telegram.messages.clear()
    cheaper = json.loads(json_body(SHOPIFY).body)
    cheaper["products"][0]["variants"][1]["price"] = "39.00"
    web.routes[SHOP_JSON] = json_body(cheaper)

    _run(store, telegram, clock, web)

    jumper = next(m["text"] for m in telegram.messages if "Merino Crew" in m["text"])
    assert "📉 Price drop" in jumper and "📉 Cheapest seen in 9 days" in jumper
    assert "−13% vs its usual €45 here (9 days)" in jumper
    assert store.prices(OWNER) and store.prices(WIFE)
    assert not any("lambswool" in row["url"] for row in store.prices(OWNER).values())


def test_a_page_that_cannot_be_read_is_reported_once_with_the_reason(store, telegram, clock):
    _household(store)
    web = _web()

    _run(store, telegram, clock, web)
    clock.advance(days=1)
    _run(store, telegram, clock, web)

    warnings = [text for text in telegram.texts(WIFE) if text.startswith("⚠️")]
    assert warnings == [
        "⚠️ Не удалось прочитать страницу 2 (blocked.example.net): robots.txt сайта запрещает "
        "автоматическое чтение. Буду пробовать каждый день — /pages показывает её состояние, "
        "«убери страницу 2» прекращает слежение."
    ]
    assert SHARED not in [url for url in web.urls if "blocked" in url]
    assert "https://blocked.example.net/sale" not in web.urls  # robots.txt was honoured


def test_a_failure_that_may_pass_is_reported_only_when_it_repeats_and_recovery_is_told(store, telegram, clock):
    _household(store, him_pages=(FLAKY,))
    web = _web()

    _run(store, telegram, clock, web)
    assert not [t for t in telegram.texts(OWNER) if t.startswith("⚠️")]
    clock.advance(days=1)
    _run(store, telegram, clock, web)
    assert [t for t in telegram.texts(OWNER) if t.startswith("⚠️")] == [
        "⚠️ I couldn't read page 1 (flaky.example.net): the website had an error (HTTP 5xx). I'll keep "
        "trying each day — /pages shows its state, unwatch 1 stops it."
    ]
    web.routes[FLAKY] = html(SHARED_PAGE)
    clock.advance(days=1)
    _run(store, telegram, clock, web)
    assert telegram.last(OWNER) == "✅ Page 1 (flaky.example.net) can be read again."


def test_cards_are_not_repeated_at_the_same_price(store, telegram, clock):
    _household(store)
    web = _web()
    _run(store, telegram, clock, web)
    sent = len(telegram.messages)
    clock.advance(days=1)

    _run(store, telegram, clock, web)

    assert len(telegram.messages) == sent


def test_paused_and_muted_members_pages_are_not_read(store, telegram, clock):
    _household(store, him_pages=(EU_SALE,), her_pages=(BLOCKED,))
    for chat_id, change in ((OWNER, {"paused": True}), (WIFE, {"muted": ["wardrobe"]})):
        store.save_profile(chat_id, replace(store.profile(chat_id), **change))
    web = _web()

    report = _run(store, telegram, clock, web)

    assert (report.members, web.calls, telegram.messages) == (0, [], [])


def test_pages_without_sizes_or_needs_get_one_hint(store, telegram, clock):
    store.add_member(OWNER, via="admin")
    store.save_profile(OWNER, Profile(pages=[Page(EU_SALE)]))

    _run(store, telegram, clock, _web())
    _run(store, telegram, clock, _web())

    assert telegram.texts(OWNER) == [
        "ℹ️ I read your watched pages, but you have no sizes or needs yet, so nothing can match. "
        "Add one, e.g. knitwear size M."
    ]


def test_forget_deletes_the_wardrobe_state_and_private_prices(bot, store, telegram, clock):
    _household(store)
    _run(store, telegram, clock, _web())
    assert store.page_states(WIFE) and store.prices(WIFE)

    store.forget(WIFE)

    assert store.backend.partition(PAGES, WIFE) == [] and store.backend.partition(PRICES, WIFE) == []
    assert store.prices(OWNER)


def test_check_says_whether_a_page_can_be_read_and_why():
    def fetcher(web):
        return GuardedFetcher(transport=web, resolver=public_resolver, sleep=no_sleep, max_requests=6)

    readable = run(check_page(fetcher(_web()), SHOP_SALE))
    blocked = run(check_page(fetcher(_web()), BLOCKED))

    assert (readable.ok, readable.platform, readable.currency, readable.products) == (True, "shopify", "EUR", 5)
    assert (readable.sized, readable.fabric, readable.fabric_on_page) == (5, 4, True)
    assert (blocked.ok, blocked.reason) == (False, "robots")


def test_a_private_card_carries_the_wardrobe_feed_and_never_the_engine_origin(store, telegram, clock):
    _household(store)

    _run(store, telegram, clock, _web())

    card = store.card(OWNER, card_key("https://shop.example.com/products/merino-crew"))
    assert (card["feed"], card["kind"], card["origin"]) == ("wardrobe", "private", "private")


# ── in the chat ─────────────────────────────────────────────────────
def _chat_bot(store, telegram, settings, clock):
    from dealbot.bot import Bot

    def fetcher():
        return GuardedFetcher(transport=_web(), resolver=public_resolver, sleep=no_sleep, max_requests=6)

    return Bot(store, telegram, settings, now=clock, resolver=public_resolver, fetcher_factory=fetcher)


def test_check_reads_a_page_live_and_says_what_it_found(store, telegram, settings, clock):
    from botfakes import text

    bot = _chat_bot(store, telegram, settings, clock)
    run(bot.handle_update(text(OWNER, "/start")))

    run(bot.handle_update(text(OWNER, f"/check {SHOP_SALE}")))

    assert telegram.texts(OWNER)[-2] == "🔎 Checking shop.example.com…"
    assert telegram.last(OWNER).splitlines() == [
        "✅ Readable: shop.example.com",
        "• read as: Shopify (products.json)",
        "• 5 product(s) with prices, in EUR",
        "• sizes listed for 5 of 5",
        "• fabric stated for 4 of 5",
        "• fabric on a product's own page: yes",
        "• robots.txt allows it",
        f"To watch it: watch {SHOP_SALE}",
    ]


def test_check_in_latvian_says_why_a_page_cannot_be_read(store, telegram, settings, clock):
    from botfakes import text

    bot = _chat_bot(store, telegram, settings, clock)
    run(bot.handle_update(text(OWNER, "/start", language="lv")))

    run(bot.handle_update(text(OWNER, f"pārbaudi {BLOCKED}", language="lv")))

    assert telegram.last(OWNER) == "❌ Nav nolasāma: vietnes robots.txt neļauj automātisku lasīšanu."


def test_adding_a_brand_offers_its_known_sale_page_and_a_tap_watches_it(store, telegram, settings, clock):
    from botfakes import tap, text

    bot = _chat_bot(store, telegram, settings, clock)
    run(bot.handle_update(text(OWNER, "/start")))

    run(bot.handle_update(text(OWNER, "add A.P.C., Ted Baker")))

    offer = telegram.messages[-1]
    assert "💡 A.P.C.: Surplus (about −50%, all year)\nhttps://www.apcstore.com/collections/surplus" in offer["text"]
    assert "not opened live yet" in offer["text"]
    assert "⚠️ Ted Baker: Its EU shipping is" in offer["text"]
    [[button]] = offer["reply_markup"]["inline_keyboard"]
    assert (button["text"], button["callback_data"]) == ("👀 Watch: A.P.C.", "w:apc:0")

    run(bot.handle_update(tap(OWNER, button["callback_data"])))

    assert [p.url for p in store.profile(OWNER).pages] == ["https://www.apcstore.com/collections/surplus"]
    assert telegram.toasts[-1] == "👀 Watching"
    assert telegram.last(OWNER).startswith("🔗 Watching page 1: https://www.apcstore.com/collections/surplus")


def test_pages_shows_each_pages_last_read(store, telegram, settings, clock):
    from botfakes import text

    _household(store)
    _run(store, telegram, clock, _web())
    bot = _chat_bot(store, telegram, settings, clock)

    run(bot.handle_update(text(WIFE, "/pages", language="ru")))

    lines = telegram.last(WIFE).splitlines()
    assert "   ✅ прочитана 30.11.2026 · товаров: 2" in lines
    assert "   ⚠️ robots.txt сайта запрещает автоматическое чтение" in lines


def test_one_page_that_breaks_the_reader_does_not_cost_anyone_their_run(store, telegram, clock, monkeypatch):
    import dealbot.wardroberun as wardroberun

    real = wardroberun.read_page

    def fragile(body, url, currency=""):
        if "eu-shop" in url:
            raise RecursionError("odd markup")
        return real(body, url, currency)

    monkeypatch.setattr(wardroberun, "read_page", fragile)
    _household(store)

    report = _run(store, telegram, clock, _web())

    assert "Qbrand Merino Crew" in _cards(telegram, OWNER)
    assert report.failed == 2
    assert "⚠️ I couldn't read page 3 (eu-shop.example.com): I could not make sense of the page's content." in \
        "\n".join(telegram.texts(OWNER))


def test_state_and_prices_are_kept_only_while_they_mean_something(store, telegram, clock):
    _household(store, him_pages=(SHOP_SALE, EU_SALE))
    _run(store, telegram, clock, _web())
    eu_key = __import__("dealbot.wardroberun", fromlist=["page_key"]).page_key(EU_SALE)
    assert eu_key in store.page_states(OWNER)

    store.save_profile(OWNER, replace(store.profile(OWNER), pages=[Page(SHOP_SALE)]))
    clock.advance(days=200)
    web = _web()
    web.routes[SHOP_JSON] = json_body({"products": []})
    _run(store, telegram, clock, web)

    assert eu_key not in store.page_states(OWNER)  # unwatched: its state is gone
    assert store.prices(OWNER) == {}  # nothing seen for 200 days: no prices kept


# ── review findings, reproduced ─────────────────────────────────────
EU_KNITS = "https://eu-shop.example.com/knits"
KNITS_PAGE = """<script type="application/ld+json">{"@type":"ProductGroup","name":"Merino Jumper",
 "description":"100% wool","hasVariant":[
 {"@type":"Product","size":"S","offers":{"price":"40","priceCurrency":"EUR","availability":"OutOfStock"}},
 {"@type":"Product","size":"M","offers":{"price":"75","priceCurrency":"EUR","availability":"InStock"}}]}
</script>"""


@pytest.mark.parametrize(("limit", "shown"), [(78.0, False), (85.0, True)])
def test_a_needs_limit_is_met_by_the_delivered_price_of_the_size_they_would_buy(store, telegram, clock, limit, shown):
    # The listing's cheapest size (S, sold out) is €40; M is €75, €80 delivered from the EU shop.
    store.add_member(OWNER, via="admin")
    store.save_profile(OWNER, Profile(needs=[Need(item="wool jumper", size="M", max_price=limit)],
                                      pages=[Page(EU_KNITS)]))
    web = _web()
    web.routes[EU_KNITS] = html(KNITS_PAGE)

    _run(store, telegram, clock, web)

    cards = [m["text"] for m in telegram.messages if "Merino Jumper" in m["text"]]
    assert bool(cards) is shown
    if shown:
        assert "💶 €75" in cards[0] and "🚚 €80 with delivery" in cards[0]


@pytest.mark.parametrize(
    ("item", "category"),
    [("hoodie", "knitwear"), ("suit trousers", "trousers"), ("down jacket", "outerwear"), ("polo", "shirt_casual"),
     ("loafers", "shoes"), ("vilnas džemperi", "knitwear"), ("apkakle", "shirt_formal"), ("something nice", "")],
)
def test_a_need_is_placed_in_the_category_the_engine_gives_the_garment(item, category):
    from dealbot.wardroberun import need_category

    assert need_category(item) == category


def test_a_need_that_names_no_garment_is_saved_with_a_warning(bot, telegram):
    from botfakes import text

    run(bot.handle_update(text(OWNER, "/start")))
    run(bot.handle_update(text(OWNER, "need something nice, under €50")))

    assert telegram.last(OWNER).splitlines() == [
        "📝 Added need 1: something nice · max €50",
        "ℹ️ I can't tell which garment this is, so the wardrobe can't match it yet. Name the garment, "
        "e.g. need wool jumper, size M.",
    ]


def test_a_page_failing_every_day_for_changing_reasons_is_still_reported_once(store, telegram, clock):
    _household(store, him_pages=(FLAKY,))
    web = _web()
    for day in range(4):
        web.routes[FLAKY] = RawResponse(503, {}, b"") if day % 2 == 0 else OSError("timed out")
        _run(store, telegram, clock, web)
        clock.advance(days=1)

    assert [t for t in telegram.texts(OWNER) if t.startswith("⚠️")] == [
        "⚠️ I couldn't read page 1 (flaky.example.net): the website did not answer. I'll keep trying "
        "each day — /pages shows its state, unwatch 1 stops it."
    ]


def test_a_size_that_was_only_unstated_for_a_day_is_not_back_in_stock(store, telegram, clock):
    _household(store, him_pages=(EU_SALE,))
    web = _web()
    dress_page = "https://html.example.org/p/linen-dress"
    for day in range(3):
        # Day 2: the dress's own page fails, so its sizes go unstated for one run.
        web.routes[dress_page] = RawResponse(503, {}, b"") if day == 1 else html(DRESS_PAGE)
        _run(store, telegram, clock, web)
        clock.advance(days=1)

    dresses = [m["text"] for m in telegram.messages if m["chat_id"] == WIFE and "Linen Dress" in m["text"]]
    assert len(dresses) == 1 and dresses[0].startswith("🆕 Новое")  # she reads Russian
    assert not any("Снова в наличии" in t for t in telegram.texts(WIFE))


def test_every_word_the_chat_knows_for_a_category_places_a_need_in_that_category():
    from dealbot import categories
    from dealbot.wardroberun import need_category

    misplaced = [(c.key, alias, need_category(alias)) for c in categories.CATEGORIES for alias in c.aliases
                 if need_category(alias) != c.key]

    assert misplaced == []
