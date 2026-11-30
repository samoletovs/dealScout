"""The engine's side of the household bot: when it posts, when it emails, when a run fails.

Email is the fallback, not a duplicate: it goes out only when the bot is unavailable
(unconfigured, unreachable, refused, no members, or a send failed). A bot that was reached and
deliberately stayed quiet — paused, muted, already sent, 👎/bought — is a handled run. A run
fails only when the bot was unavailable *and* the email failed too.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import pytest

import dealscout.botclient as botclient
import dealscout.run_hunt as run_hunt
import dealscout.run_shortlist as run_shortlist
from dealscout.botclient import (
    BotDelivery,
    classify,
    deliver_to_bot,
    feed_id,
    hunt_batch,
    read_bot_feedback,
)
from dealscout.models import Change, Feedback, Hunt, Product, Verdict

BOOT = Product(
    title="adidas Predator Elite FG", category="football_boots", price=55.0, reference_price=130.0,
    currency="EUR", url="https://shop.example/boot", brand="adidas", source="shop.example",
    sizes=frozenset({"37.33"}), sizes_known=True,
)
HUNT = Hunt(id="boots", label="Boots", category="football_boots", sizes=("37.33",), good_offer=500.0)


@pytest.fixture(autouse=True)
def _no_bot_configured(monkeypatch):
    monkeypatch.delenv(botclient.URL_ENV, raising=False)
    monkeypatch.delenv(botclient.TOKEN_ENV, raising=False)


def _channels(monkeypatch, module, bot: BotDelivery, email_ok: bool, calls: list[str], feedback=()):
    async def deliver(batches):
        calls.append(f"bot:{sum(len(b.cards) for b in batches)}")
        return bot

    async def send_email(_subject, _body):
        calls.append("email")
        return email_ok

    async def bot_feedback():
        return list(feedback)

    async def no_courier_feedback():
        return []

    monkeypatch.setattr(module, "deliver_to_bot", deliver)
    monkeypatch.setattr(module, "send_email", send_email)
    monkeypatch.setattr(module, "read_bot_feedback", bot_feedback)
    monkeypatch.setattr(module, "read_feedback", no_courier_feedback)


def _hunt_run(monkeypatch, tmp_path, scouted=(BOOT,)):
    async def scout(*_args, **_kwargs):
        return list(scouted)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_hunt, "load_config", lambda _p: {"hunts": []})
    monkeypatch.setattr(run_hunt, "load_hunts", lambda _c, _o="": [HUNT])
    monkeypatch.setattr(run_hunt, "scout", scout)
    monkeypatch.setattr(run_hunt, "judge_hunt", lambda *_a, **_k: Verdict(True, 60.0, ("cheap",), "must-buy"))
    monkeypatch.setattr(run_hunt, "classify", lambda product, *_a, **_k: Change(product=product, kind="new"))


@pytest.mark.parametrize(
    ("bot", "email_ok", "calls"),
    [
        (BotDelivery.DELIVERED, False, ["bot:1"]),
        (BotDelivery.HANDLED, False, ["bot:1"]),
        (BotDelivery.UNAVAILABLE, True, ["bot:1", "email"]),
    ],
)
def test_hunt_emails_only_when_the_bot_is_unavailable(monkeypatch, tmp_path, bot, email_ok, calls):
    made: list[str] = []
    _hunt_run(monkeypatch, tmp_path)
    _channels(monkeypatch, run_hunt, bot, email_ok, made)

    findings = asyncio.run(run_hunt.run(Path("config.example.yaml")))

    assert made == calls
    assert len(findings["boots"]) == 1


def test_hunt_fails_only_when_the_bot_and_the_email_both_failed(monkeypatch, tmp_path):
    made: list[str] = []
    _hunt_run(monkeypatch, tmp_path)
    _channels(monkeypatch, run_hunt, BotDelivery.UNAVAILABLE, False, made)

    with pytest.raises(run_hunt.EmailNotDelivered):
        asyncio.run(run_hunt.run(Path("config.example.yaml")))
    assert made == ["bot:1", "email"]


def test_no_email_sends_nothing_anywhere(monkeypatch, tmp_path):
    made: list[str] = []
    _hunt_run(monkeypatch, tmp_path)
    _channels(monkeypatch, run_hunt, BotDelivery.DELIVERED, True, made)

    asyncio.run(run_hunt.run(Path("config.example.yaml"), send=False))

    assert made == []


def test_a_household_thumbs_down_keeps_the_boot_out_of_the_hunt(monkeypatch, tmp_path):
    made: list[str] = []
    _hunt_run(monkeypatch, tmp_path)
    _channels(monkeypatch, run_hunt, BotDelivery.DELIVERED, True, made,
              feedback=[Feedback(url=BOOT.url, verdict="down")])

    findings = asyncio.run(run_hunt.run(Path("config.example.yaml")))

    assert findings["boots"] == [] and made == []


def _shortlist_run(monkeypatch, tmp_path):
    async def scout(*_args, **_kwargs):
        return [BOOT]

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_shortlist, "scout", scout)
    config = {"scrape": {"delay_seconds": 0, "max_confirmations": 0}}
    monkeypatch.setattr(run_shortlist, "load_config", lambda _p: config)
    monkeypatch.setattr(run_shortlist, "config_path", lambda: Path("config.example.yaml"))
    monkeypatch.setattr(run_shortlist, "load_hunts", lambda _c, _o="": [HUNT])
    monkeypatch.setattr(run_shortlist, "append_dir", lambda _obs, _dir: None)
    monkeypatch.setattr(run_shortlist, "rewrite_dir", lambda _hist, _dir: None)


@pytest.mark.parametrize(
    ("bot", "email_ok", "exit_code", "calls"),
    [
        (BotDelivery.DELIVERED, False, 0, ["bot:1"]),
        (BotDelivery.HANDLED, False, 0, ["bot:1"]),
        (BotDelivery.UNAVAILABLE, True, 0, ["bot:1", "email"]),
        (BotDelivery.UNAVAILABLE, False, 1, ["bot:1", "email"]),
    ],
)
def test_shortlist_follows_the_same_fallback_rule(monkeypatch, tmp_path, bot, email_ok, exit_code, calls):
    made: list[str] = []
    _shortlist_run(monkeypatch, tmp_path)
    _channels(monkeypatch, run_shortlist, bot, email_ok, made)

    assert asyncio.run(run_shortlist.main([])) == exit_code
    assert made == calls


# ── the client itself ───────────────────────────────────────────────
@pytest.mark.parametrize(
    ("report", "expected"),
    [
        ({"members": 2, "sent": 3, "failed": 0}, BotDelivery.DELIVERED),
        ({"members": 2, "sent": 0, "failed": 0, "duplicates": 2}, BotDelivery.HANDLED),
        ({"members": 2, "sent": 0, "failed": 0, "paused": 2}, BotDelivery.HANDLED),
        ({"members": 0, "sent": 0, "failed": 0}, BotDelivery.UNAVAILABLE),
        ({"members": 2, "sent": 3, "failed": 1}, BotDelivery.UNAVAILABLE),
        ({"members": "two"}, BotDelivery.UNAVAILABLE),
        ("not json", BotDelivery.UNAVAILABLE),
    ],
)
def test_classify(report, expected):
    assert classify(report) is expected


def test_unconfigured_means_no_network_and_email(monkeypatch):
    def no_session(*_args, **_kwargs):  # pragma: no cover - the point is it isn't called
        raise AssertionError("no request may be made when the bot is not configured")

    monkeypatch.setattr(botclient.aiohttp, "ClientSession", no_session)

    assert asyncio.run(deliver_to_bot([hunt_batch(HUNT, [])])) is BotDelivery.UNAVAILABLE
    assert asyncio.run(read_bot_feedback()) == []


def test_the_token_is_never_sent_over_plain_http_to_a_remote_host(monkeypatch, caplog):
    monkeypatch.setenv(botclient.URL_ENV, "http://dealbot.example.com/api/engine")
    monkeypatch.setenv(botclient.TOKEN_ENV, "t" * 40)

    assert botclient.configured() is False
    assert "dealbot.example.com" not in caplog.text and "t" * 40 not in caplog.text


def test_an_unreachable_bot_falls_back_without_logging_where_or_how(monkeypatch, caplog):
    monkeypatch.setenv(botclient.URL_ENV, "http://127.0.0.1:9/api/engine")
    monkeypatch.setenv(botclient.TOKEN_ENV, "s" * 40)
    caplog.set_level(logging.DEBUG)
    batch = hunt_batch(HUNT, [(BOOT, Verdict(True, 60.0, (), "must-buy"), None)])

    assert asyncio.run(deliver_to_bot([batch])) is BotDelivery.UNAVAILABLE
    assert asyncio.run(read_bot_feedback()) == []
    assert "127.0.0.1" not in caplog.text and "s" * 40 not in caplog.text


def test_feed_ids_and_card_limits():
    assert feed_id("Boots Junior / EU 37") == "boots-junior-eu-37"
    assert feed_id("!!!") == "feed"
    too_long = Product(title="x", category="c", price=1.0, reference_price=None, currency="EUR",
                       url="https://shop.example/" + "a" * 1000)
    good = Verdict(True, 1.0, (), "good")
    batch = hunt_batch(HUNT, [(too_long, good, None), (BOOT, good, None)])
    assert [c["url"] for c in batch.cards] == [BOOT.url]


def test_a_card_the_bot_would_refuse_is_left_out_rather_than_sinking_the_batch():
    good = Verdict(True, 1.0, (), "good")
    odd = Product(title="x", category="c", price=1.0, reference_price=None, currency="EUR",
                  url="https://shop.example/has space")

    batch = hunt_batch(HUNT, [(odd, good, None), (BOOT, good, None)])

    assert [c["url"] for c in batch.cards] == [BOOT.url]


def test_notes_follow_notify_whether_it_words_a_discount_as_text_or_as_phrases(monkeypatch):
    """notify's discount wording is moving from one string to (phrase, emphasis) pairs; the
    cards must carry whichever it gives, and never the shop's claim, which travels as `was`."""
    facts = {
        "total": 55.0, "where": "shop.example", "size_confirmed": True, "tier": "**adult flagship**",
        "discount": [("−20% vs the shop's 30-day low €69", True), ("usually €62 here (45 days)", False)],
        "claim": "shop says “was €130” — not a real markdown", "memory": "",
    }
    monkeypatch.setattr(botclient, "_row_facts", lambda *_a, **_k: facts)

    card = hunt_batch(HUNT, [(BOOT, Verdict(True, 1.0, (), "good"), None)]).cards[0]

    assert card["notes"] == [
        "adult flagship", "−20% vs the shop's 30-day low €69", "usually €62 here (45 days)",
    ]
    assert card["was"] == 130.0


def _uk_shop(monkeypatch, route: str) -> None:
    """Map uk.example to the channel map's UK webshop with the given import route."""
    from dataclasses import replace

    from dealscout import channels, shortlist

    uk = replace(channels.load().get("uk-webshop"), hosts=("uk.example",), import_route=route,
                 customs_zone="non-EU")
    real = channels.for_host
    monkeypatch.setattr(channels, "for_host", lambda host: uk if host == "uk.example" else real(host))

    class Dec1(shortlist.date):
        @classmethod
        def today(cls):
            return shortlist.date(2026, 12, 1)

    monkeypatch.setattr(shortlist, "date", Dec1)


def test_a_card_never_shows_a_customs_floor_as_the_delivered_price(monkeypatch):
    # From a UK shop whose import route is unknown, €80 + €15 delivery is only a floor: the
    # parcel may owe duty and VAT at the border. The email says "delivered price unknown";
    # the card must say the same instead of printing €95 "with delivery".
    _uk_shop(monkeypatch, route="unknown")
    boot = Product(title="adidas Predator Elite FG", category="football_boots", price=80.0,
                   reference_price=None, currency="EUR", url="https://uk.example/boot",
                   brand="adidas", source="uk.example")
    table = {"uk.example": botclient.Delivery(label="UK shop", shipping=15.0)}

    card = hunt_batch(HUNT, [(boot, Verdict(True, 1.0, (), "good"), None)], table=table).cards[0]

    assert card["landed"] is None
    assert card["notes"][0] == "delivered price unknown"


def test_a_customs_quote_with_an_open_fee_reads_as_the_email_does_with_its_working(monkeypatch):
    # Via IOSS the duty, the EU fee and VAT are known; the courier's clearance fee is not.
    _uk_shop(monkeypatch, route="ioss")
    boot = Product(title="adidas Predator Elite FG", category="football_boots", price=100.0,
                   reference_price=None, currency="EUR", url="https://uk.example/boot",
                   brand="adidas", source="uk.example")
    table = {"uk.example": botclient.Delivery(label="UK shop", shipping=15.0)}

    card = hunt_batch(HUNT, [(boot, Verdict(True, 1.0, (), "good"), None)], table=table).cards[0]

    assert card["landed"] is None
    assert card["notes"][0] == "≈€125 + clearance fee"
    assert "€83 + €15 delivery + €3 duty + €2 EU fee + €22 VAT" in card["notes"]
