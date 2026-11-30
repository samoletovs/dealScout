"""The engine and the bot agree on the API: real payloads, real HTTP, both directions."""

from __future__ import annotations

import asyncio

from aiohttp.test_utils import TestServer
from botfakes import tap
from conftest import OWNER, WIFE
from dealbot.bot import Bot
from dealbot.cards import parse_batch, render_card
from dealbot.localserver import make_app
from dealbot.profile import Profile

from dealscout.botclient import (
    BotDelivery,
    _phrases,
    deliver_to_bot,
    hunt_batch,
    read_bot_feedback,
    shortlist_batch,
)
from dealscout.feedback import downvoted_urls
from dealscout.hunt import resolve_attrs
from dealscout.models import Change, Hunt, Product, Verdict
from dealscout.notify import _row_facts
from dealscout.shortlist import Delivery

HUNT = Hunt(id="boots-junior", label="Football boots — Elite", category="football_boots",
            sizes=("37.33",), brands=("adidas",), good_offer=500.0)


def _boot(url: str = "https://www.prodirectsport.com/boot-1", price: float = 55.0) -> Product:
    return Product(
        title="adidas Predator Elite FG", category="football_boots", price=price, reference_price=130.0,
        currency="EUR", url=url, brand="adidas", source="prodirectsport.com",
        sizes=frozenset({"37.33"}), sizes_known=True,
    )


def _results(*boots: Product):
    return [(b, Verdict(True, 60.0, ("cheap", "verify on click — soleplate"), "must-buy"),
             Change(product=b, kind="new")) for b in boots]


def test_hunt_cards_pass_the_bots_validator_and_take_wording_from_notify():
    boot = _boot()
    batch = hunt_batch(HUNT, _results(boot))

    parsed = parse_batch(batch.payload())
    facts = _row_facts(boot, HUNT, {}, resolve_attrs(boot, HUNT, None), None)
    card = parsed.cards[0]

    assert (parsed.feed, parsed.kind, card.band, card.change) == ("boots-junior", "hunt", "must-buy", "new")
    for phrase in [*_phrases(facts["tier"]), *_phrases(facts["discount"])]:
        assert phrase in card.notes, "tier and discount wording are the engine's own"
    assert "verify on click — soleplate" in card.notes
    price_line = next(line for line in render_card(card, "en").splitlines() if line.startswith("💶"))
    assert price_line == '💶 €55 · shop\'s "was" €130 (its claim)'


def test_shortlist_cards_carry_landed_cost_and_unconfirmed_sizes():
    table = {"prodirectsport.com": Delivery(label="Pro:Direct (IE)", shipping=7.0)}
    unsized = Product(title="Nike Mercurial Superfly 10 Elite FG", category="football_boots", price=95.0,
                      reference_price=None, currency="EUR", url="https://www.example-shop.com/m10",
                      source="example-shop.com")

    parsed = parse_batch(shortlist_batch(HUNT, [_boot()], [unsized], table).payload())

    assert (parsed.feed, parsed.kind) == ("boots-junior-shortlist", "shortlist")
    assert (parsed.cards[0].landed, parsed.cards[0].shop) == (62.0, "Pro:Direct (IE)")
    assert parsed.cards[0].sizes == ("37.33",) and parsed.cards[0].size_confirmed
    assert parsed.cards[1].size_confirmed is False and parsed.cards[1].was is None


def test_end_to_end_over_http(store, telegram, settings, clock, monkeypatch):
    batch = hunt_batch(HUNT, _results(_boot(), _boot("https://www.prodirectsport.com/boot-2", 60.0)))
    bot = Bot(store, telegram, settings, now=clock)

    async def scenario():
        server = TestServer(make_app(settings, store, telegram, now=clock))
        await server.start_server()
        try:
            monkeypatch.setenv("DEALSCOUT_BOT_URL", str(server.make_url("/api/engine")))
            monkeypatch.setenv("DEALSCOUT_BOT_ENGINE_TOKEN", settings.engine_token)
            outcomes = {"no members": await deliver_to_bot([batch])}
            for chat_id in (OWNER, WIFE):
                store.add_member(chat_id, via="admin")
                store.save_profile(chat_id, Profile())
            outcomes["first"] = await deliver_to_bot([batch])
            outcomes["repeat"] = await deliver_to_bot([batch])
            card = next(m for m in telegram.messages if m["chat_id"] == WIFE and "boot-1" in m["text"])
            key = card["reply_markup"]["inline_keyboard"][0][0]["callback_data"].split(":")[2]
            await bot.handle_update(tap(WIFE, f"c:d:{key}", message_id=card["message_id"]))
            feedback = await read_bot_feedback()
            telegram.fail_for = {OWNER}
            fresh = hunt_batch(HUNT, _results(_boot("https://www.prodirectsport.com/boot-3", 50.0)))
            outcomes["failing"] = await deliver_to_bot([fresh])
            monkeypatch.setenv("DEALSCOUT_BOT_ENGINE_TOKEN", "x" * 40)
            outcomes["wrong token"] = await deliver_to_bot([fresh])
            return outcomes, feedback
        finally:
            await server.close()

    outcomes, feedback = asyncio.run(scenario())

    assert outcomes == {
        "no members": BotDelivery.UNAVAILABLE,
        "first": BotDelivery.DELIVERED,
        "repeat": BotDelivery.HANDLED,
        "failing": BotDelivery.UNAVAILABLE,
        "wrong token": BotDelivery.UNAVAILABLE,
    }
    assert [(f.url, f.verdict) for f in feedback] == [("https://www.prodirectsport.com/boot-1", "down")]
    assert downvoted_urls(feedback) == {"https://www.prodirectsport.com/boot-1"}


def test_paused_members_make_a_run_handled_not_failed(store, telegram, settings, clock, monkeypatch):
    store.add_member(OWNER, via="admin")
    store.save_profile(OWNER, Profile(paused=True))
    batch = hunt_batch(HUNT, _results(_boot()))

    async def scenario():
        server = TestServer(make_app(settings, store, telegram, now=clock))
        await server.start_server()
        try:
            monkeypatch.setenv("DEALSCOUT_BOT_URL", str(server.make_url("/api/engine")))
            monkeypatch.setenv("DEALSCOUT_BOT_ENGINE_TOKEN", settings.engine_token)
            return await deliver_to_bot([batch])
        finally:
            await server.close()

    assert asyncio.run(scenario()) is BotDelivery.HANDLED
    assert telegram.messages == []
