"""Household data never reaches a log, and the engine API never returns it.

Application Insights keeps logs for 90 days; GitHub Actions logs of this public repository are
public. So a whole household journey runs here with distinctive values, every log record at
every level is captured, and none of those values may appear in any of them.
"""

from __future__ import annotations

import dataclasses
import json
import logging

from botfakes import resolver_for, run, tap, text
from dealbot import logs
from dealbot.bot import Bot
from dealbot.cards import CardSender, parse_batch
from dealbot.engine import handle_feedback
from test_bot_cards import PAYLOAD

OWNER = "7770001"
WIFE = "7770002"
SECRETS = [
    OWNER, WIFE, "owner_handle_q", "wife_handle_q", "Zxqbrand", "Qvbrand", "W33 L35", "vicuna scarf",
    "https://www.qzshop.com/secret-page", "predator-elite",
]


def test_a_household_journey_leaves_no_personal_data_in_any_log(store, telegram, settings, clock, caplog):
    resolve = resolver_for({"www.qzshop.com": ["93.184.215.14"]})
    bot = Bot(store, telegram, dataclasses.replace(settings, admins=(OWNER,)), now=clock, resolver=resolve)
    caplog.set_level(logging.DEBUG)

    run(bot.handle_update(text(OWNER, "/start", username="owner_handle_q")))
    run(bot.handle_update(text(OWNER, "/invite @wife_handle_q")))
    run(bot.handle_update(text(WIFE, "/start", username="wife_handle_q", language="ru")))
    for message in ("add Zxqbrand", "avoid Qvbrand", "trousers size W33 L35", "need vicuna scarf, under €400",
                    "watch https://www.qzshop.com/secret-page", "/profile", "забудь меня"):
        run(bot.handle_update(text(WIFE, message, username="wife_handle_q", language="ru")))
    run(CardSender(store, telegram, now=clock).deliver(parse_batch(PAYLOAD)))
    card = next(m for m in telegram.messages if m["chat_id"] == WIFE and "Predator" in m["text"])
    key = card["reply_markup"]["inline_keyboard"][0][0]["callback_data"].split(":")[2]
    run(bot.handle_update(tap(WIFE, f"c:b:{key}", message_id=card["message_id"])))
    run(bot.handle_update(tap(WIFE, "f:yes")))
    run(bot.handle_update(text(OWNER, f"/revoke {WIFE}")))

    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert logged, "the journey should have logged events"
    for value in SECRETS:
        assert value not in logged, value


def test_log_events_redact_free_text(caplog):
    caplog.set_level(logging.INFO)

    logs.event("test_event", brand="Zxqbrand Ltd", url="https://x.example.com/a", count=3)

    record = json.loads(caplog.records[-1].getMessage())
    assert record == {"event": "test_event", "brand": "<redacted>", "url": "<redacted>", "count": 3}


def test_the_feedback_api_never_exposes_members_purchases_or_private_cards(store, settings, clock):
    store.add_ledger(OWNER, {"verdict": "down", "card_key": "a", "origin": "engine", "url": "https://a/1",
                             "title": "Boot", "price": 55.0}, clock())
    store.add_ledger(WIFE, {"verdict": "bought", "card_key": "b", "origin": "engine", "url": "https://a/2",
                            "title": "Boot", "price": 60.0}, clock())
    store.add_ledger(WIFE, {"verdict": "up", "card_key": "c", "origin": "private",
                            "url": "https://www.qzshop.com/secret-page"}, clock())

    _, body = handle_feedback(settings, store, {"Authorization": "Bearer " + "e" * 40}, {}, clock())

    dumped = json.dumps(body)
    for value in (OWNER, WIFE, "bought", "secret-page", "55.0", "Boot"):
        assert value not in dumped
    assert [e["url"] for e in body["events"]] == ["https://a/1"]


SECRET_PAGE = "https://www.qzshop.com/collections/secret-sale"
WARDROBE_SECRETS = [
    OWNER, WIFE, "Zxqbrand", "Qvbrand", "W33 L35", "vicuna", "qzshop", "secret-sale",
    "Flannel Trousers", "43.21", "351.5",
]


def _secret_web():
    from botfakes import FakeWeb, html, json_body

    def product(handle, title, kind, body, size, price):
        return {"handle": handle, "title": title, "vendor": "Zxqbrand", "product_type": kind, "tags": [],
                "body_html": body, "options": [{"name": "Size"}],
                "variants": [{"option1": size, "price": str(price), "available": True}]}

    return FakeWeb({
        SECRET_PAGE: html('<script>Shopify.shop = "z"; Shopify.currency = {"active":"EUR","rate":"1.0"};</script>'),
        f"{SECRET_PAGE}/products.json?limit=250": json_body({"products": [
            product("flannel-trousers", "Flannel Trousers", "Trousers", "100% wool flannel", "W33/L35", 43.21),
            product("vicuna-scarf", "Vicuna Scarf", "Scarves", "100% vicuna", "One size", 351.5),
        ]}),
    })


def test_a_wardrobe_journey_leaves_no_household_value_in_any_log(store, telegram, settings, clock, caplog):
    from botfakes import no_sleep, public_resolver
    from dealbot.pagefetch import GuardedFetcher
    from dealbot.wardroberun import load_rules, run_wardrobe
    from dealbot.settings import Settings

    rules = load_rules(Settings())

    def fetcher():
        return GuardedFetcher(transport=_secret_web(), resolver=public_resolver, sleep=no_sleep)

    bot = Bot(store, telegram, dataclasses.replace(settings, admins=(OWNER,)), now=clock,
              resolver=public_resolver, fetcher_factory=fetcher)
    caplog.set_level(logging.DEBUG)
    store.add_member(WIFE, via="link")
    for message in ("/start", "add Zxqbrand", "avoid Qvbrand", "trousers size W33 L35",
                    "need vicuna scarf, under €400", f"watch {SECRET_PAGE}", f"/check {SECRET_PAGE}"):
        run(bot.handle_update(text(WIFE, message, language="ru")))

    report = run(run_wardrobe(store, telegram, rules=rules, fetcher=fetcher(), now=clock))
    card = next(m for m in telegram.messages if m["chat_id"] == WIFE and "Flannel Trousers" in m["text"])
    key = card["reply_markup"]["inline_keyboard"][0][0]["callback_data"].split(":")[2]
    run(bot.handle_update(tap(WIFE, f"c:b:{key}", message_id=card["message_id"])))
    for message in ("/pages", "/profile", "/bought"):
        run(bot.handle_update(text(WIFE, message, language="ru")))
    _, feedback = handle_feedback(settings, store, {"Authorization": "Bearer " + "e" * 40}, {}, clock())
    run(bot.handle_update(tap(WIFE, "f:yes")))

    assert report.cards == 2 and report.sent == 2
    assert feedback["events"] == []  # a private card's tap never reaches the engine
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "wardrobe_run" in logged
    for value in WARDROBE_SECRETS:
        assert value not in logged, value
