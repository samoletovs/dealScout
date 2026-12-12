"""Tests for the successor watch (roadmap 1.3).

A tracked shop listing the next generation for the first time is the moment the current one
starts to clear. The watch must say so exactly once, must word the older boot as superseded
from then on without rewriting the catalogue, and must keep nothing personal.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import dealscout.run_hunt as run_hunt
import dealscout.run_shortlist as run_shortlist
from dealscout.botclient import BotDelivery
from dealscout.catalogue import classify
from dealscout.collector.shopify import parse_shopify_products
from dealscout.models import Change, Hunt, Product, Verdict
from dealscout.notify import render_hunt_report
from dealscout.successors import SuccessorWatch

CATEGORY = "football_boots"
NOW = datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
SHOP = "https://komanda.lv/collections/futbola-apavi/products.json?limit=250"
HUNT = Hunt(id="boots", label="Boots", category=CATEGORY, sizes=("37.33",))


def _node(handle: str, title: str, price: str, was: str | None = None) -> dict:
    sizes = ("37.33", "40", "41")
    return {
        "handle": handle,
        "title": title,
        "vendor": "adidas",
        "variants": [
            {"title": s, "price": price, "compare_at_price": was, "available": True} for s in sizes
        ],
    }


# A Shopify collection the way komanda.lv serves it: today's Predator, the never-seen
# Predator 27 in two tiers, and a Copa Pure 4.
LISTING = json.dumps(
    {
        "products": [
            _node("predator-26-elite-fg", "Predator 26 Elite FG", "150.00", "280.00"),
            _node("predator-27-elite-fg", "Predator 27 Elite FG", "280.00"),
            _node("predator-27-league-fg", "Predator 27 League FG", "110.00"),
            _node("copa-pure-4-elite-fg", "Copa Pure 4 Elite FG", "240.00"),
        ]
    }
)


def _listing(payload: str = LISTING) -> list[Product]:
    return parse_shopify_products(payload, SHOP, CATEGORY)


def _boot(title: str, **overrides) -> Product:
    base = dict(
        title=title,
        category=CATEGORY,
        price=95.0,
        reference_price=None,
        currency="EUR",
        url=f"https://shop.example/{title.lower().replace(' ', '-')}",
        source="shop.example",
    )
    base.update(overrides)
    return Product(**base)


def _watch(tmp_path: Path, now: datetime = NOW) -> SuccessorWatch:
    return SuccessorWatch.load(tmp_path / "state" / "successors.json", now=now)


def _seen_predator_27(tmp_path: Path) -> SuccessorWatch:
    watch = _watch(tmp_path)
    watch.sight(_listing(), CATEGORY)
    return watch


# ------------------------------------------------------------------------------ sighting


def test_a_listing_with_a_never_seen_successor_should_raise_exactly_one_alert(tmp_path):
    watch = _seen_predator_27(tmp_path)

    (alert,) = watch.alerts
    assert alert.successor.name == "Predator 27"
    # Both tiers are the same news, quoted cheapest first.
    assert [p.title for p in alert.listings] == [
        "adidas Predator 27 League FG",
        "adidas Predator 27 Elite FG",
    ]


def test_the_next_run_should_not_raise_it_again(tmp_path):
    _seen_predator_27(tmp_path).save()

    later = _watch(tmp_path, NOW + timedelta(hours=11))
    later.sight(_listing(), CATEGORY)

    assert later.alerts == ()


def test_two_hunts_seeing_it_in_one_run_should_still_raise_one_alert(tmp_path):
    watch = _seen_predator_27(tmp_path)
    watch.sight(_listing(), CATEGORY)  # a second hunt scouting the same shop

    (alert,) = watch.alerts
    assert len(alert.listings) == 2


@pytest.mark.parametrize(
    "title",
    [
        "adidas Predator 26 Elite FG",
        "adidas F50 Elite FG Stellar Flare",  # a colourway pack, not a generation
        "adidas adiPure 11Pro FG",  # an old adiPure that names no tier
    ],
)
def test_boots_that_are_not_a_new_generation_should_raise_nothing(tmp_path, title):
    watch = _watch(tmp_path)
    watch.sight([_boot(title, brand="adidas")], CATEGORY)

    assert watch.alerts == ()


# ------------------------------------------------------------------------------- wording


def _predator_26_row() -> list[tuple[Product, Verdict, Change]]:
    boot = _boot("adidas Predator 26 Elite FG", brand="adidas", price=95.0)
    return [(boot, Verdict(True, 40.0, ("cheap",), "good"), Change(boot, "new"))]


def test_once_seen_the_predecessor_should_read_as_superseded_and_say_why(tmp_path):
    watch = _seen_predator_27(tmp_path)

    body = render_hunt_report(HUNT, watch.mark(_predator_26_row(), HUNT))

    assert "superseded generation (2026) — successor Predator 27 seen 3 Dec 2026" in body


def test_a_later_run_should_keep_the_wording_with_the_first_sighting_date(tmp_path):
    _seen_predator_27(tmp_path).save()
    later = _watch(tmp_path, NOW + timedelta(days=9))

    body = render_hunt_report(HUNT, later.mark(_predator_26_row(), HUNT))

    assert "successor Predator 27 seen 3 Dec 2026" in body


def test_before_any_sighting_the_predecessor_should_stay_current(tmp_path):
    body = render_hunt_report(HUNT, _watch(tmp_path).mark(_predator_26_row(), HUNT))

    assert "current generation (2026)" in body
    assert "superseded" not in body


def test_sightings_should_key_a_seen_successor_by_the_generation_it_replaces(tmp_path):
    _seen_predator_27(tmp_path).save()
    later = _watch(tmp_path, NOW + timedelta(days=9))

    sightings = later.sightings(CATEGORY)

    successor, seen = sightings[("adidas", "predator", "26")]
    assert successor.name == "Predator 27"
    assert seen == NOW
    assert _watch(tmp_path / "fresh").sightings(CATEGORY) == {}


def test_the_reworded_report_should_leave_the_catalogue_and_the_finding_untouched(tmp_path):
    watch = _seen_predator_27(tmp_path)
    rows = _predator_26_row()

    watch.mark(rows, HUNT)

    assert classify("adidas Predator 26 Elite FG", CATEGORY).status == "current"
    assert rows[0][0].attrs == {}


def test_the_alert_should_name_the_boot_the_shop_the_price_and_the_evidence(tmp_path):
    section = _seen_predator_27(tmp_path).render()

    assert "**adidas Predator 27** first seen 3 Dec 2026" in section
    assert "€110](https://komanda.lv/products/predator-27-league-fg) at komanda.lv" in section
    assert "**Predator 26 will now clear.**" in section
    assert "rumoured for Dec 2026 – Jan 2027" in section
    assert "footyheadlines.com" in section


def test_a_quiet_run_should_still_say_what_is_being_watched(tmp_path):
    watch = _watch(tmp_path)
    watch.sight([_boot("adidas Predator 26 Elite FG", brand="adidas")], CATEGORY)

    assert watch.write_report(tmp_path / "out") == ""
    report = (tmp_path / "out" / "successors.md").read_text(encoding="utf-8")
    assert "No new boot generation sighted" in report
    assert "Hypervenom 4, to replace Phantom 6 · rumoured for May 2027" in report


# -------------------------------------------------------------------------------- memory


def test_an_unreadable_ledger_should_mean_a_first_run_not_a_crash(tmp_path):
    ledger = tmp_path / "state" / "successors.json"
    ledger.parent.mkdir(parents=True)
    ledger.write_text("{ not json", encoding="utf-8")

    watch = _seen_predator_27(tmp_path)

    assert len(watch.alerts) == 1


def test_nothing_the_watch_keeps_or_reports_should_carry_a_size(tmp_path):
    # The listing is in stock in the hunt's own size. That size is household data and
    # must never reach the ledger or the report, which leave the machine.
    watch = _seen_predator_27(tmp_path)
    section = watch.write_report(tmp_path / "out")
    ledger = watch.save().read_text(encoding="utf-8")

    for text in (section, ledger, (tmp_path / "out" / "successors.md").read_text("utf-8")):
        assert "37.33" not in text
        assert "size" not in text.lower()


# -------------------------------------------------------- end to end, through run_hunt.run


def _durable(monkeypatch, tmp_path) -> Path:
    """The ledger where the workflows put it: on the checked-out price-history branch."""
    ledger = tmp_path / "price-history" / "successors.json"
    monkeypatch.setenv("DEALSCOUT_SUCCESSORS_PATH", str(ledger))
    return ledger


def _drive(monkeypatch, tmp_path, outbox: list, deliver: bool = True, deal: bool = False):
    """Run the hunt entrypoint against the fixture listing, by default with nothing worth buying."""

    async def _scout(*_a, **_kw):
        return _listing()

    async def _no_feedback():
        return []

    async def _send(subject, body):
        if deliver:
            outbox.append((subject, body))
        return deliver

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        run_hunt,
        "load_config",
        lambda _p: {"hunts": [], "scrape": {"delay_seconds": 0, "max_confirmations": 0}},
    )
    monkeypatch.setattr(run_hunt, "load_hunts", lambda _c, _o="": [HUNT])
    monkeypatch.setattr(run_hunt, "scout", _scout)
    monkeypatch.setattr(run_hunt, "read_feedback", _no_feedback)
    verdict = Verdict(True, 60.0, ("cheap",), "must-buy") if deal else Verdict(False, 0.0, ("dear",))
    monkeypatch.setattr(run_hunt, "judge_hunt", lambda *_a, **_k: verdict)
    monkeypatch.setattr(run_hunt, "send_email", _send)
    return asyncio.run(run_hunt.run(Path("config.example.yaml")))


@pytest.mark.parametrize(("deal", "bot_called"), [(True, True), (False, False)])
def test_a_new_generation_should_be_emailed_even_when_the_bot_takes_the_finds(
    monkeypatch, tmp_path, deal, bot_called
):
    outbox: list = []
    cards: list[int] = []
    _durable(monkeypatch, tmp_path)

    async def _bot(batches):
        cards.append(sum(len(b.cards) for b in batches))
        return BotDelivery.DELIVERED

    monkeypatch.setattr(run_hunt, "deliver_to_bot", _bot)
    _drive(monkeypatch, tmp_path, outbox, deal=deal)

    # The cards carry the finds; the email carries only what the cards cannot say.
    ((subject, body),) = outbox
    assert len(cards) == bot_called and all(cards)
    assert subject == "dealScout: new generation sighted: Predator 27"
    assert body.startswith("# dealScout — new boot generation sighted")
    assert "\n---\n" not in body


def test_a_new_generation_should_be_emailed_once_and_only_once(monkeypatch, tmp_path):
    outbox: list = []
    ledger = _durable(monkeypatch, tmp_path)

    _drive(monkeypatch, tmp_path, outbox)
    _drive(monkeypatch, tmp_path, outbox)

    ((subject, body),) = outbox
    assert subject == "dealScout: new generation sighted: Predator 27"
    assert body.count("🆕") == 1
    assert list(json.loads(ledger.read_text(encoding="utf-8"))) == ["adidas/predator/27"]


def test_an_undelivered_sighting_should_be_raised_again_next_run(monkeypatch, tmp_path):
    outbox: list = []
    _durable(monkeypatch, tmp_path)

    with pytest.raises(run_hunt.EmailNotDelivered):
        _drive(monkeypatch, tmp_path, outbox, deliver=False)
    _drive(monkeypatch, tmp_path, outbox)

    ((subject, _),) = outbox
    assert "Predator 27" in subject


def test_the_shortlist_should_word_by_the_ledger_and_never_write_it(monkeypatch, tmp_path):
    ledger = _durable(monkeypatch, tmp_path)
    watch = SuccessorWatch.load(ledger, now=NOW)
    watch.sight(_listing(), CATEGORY)
    before = watch.save().read_bytes()
    boot = _boot(
        "adidas Predator 26 Elite FG",
        brand="adidas",
        sizes=frozenset({"37.33"}),
        sizes_known=True,
    )
    bodies: list[str] = []

    async def _scout(*_a, **_kw):
        return [boot]

    async def _no_feedback():
        return []

    async def _send(_subject, body):
        bodies.append(body)
        return True

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_shortlist, "scout", _scout)
    monkeypatch.setattr(
        run_shortlist,
        "load_config",
        lambda _p: {"scrape": {"delay_seconds": 0, "max_confirmations": 0}},
    )
    monkeypatch.setattr(run_shortlist, "config_path", lambda: Path("config.example.yaml"))
    monkeypatch.setattr(run_shortlist, "load_hunts", lambda _c, _o="": [HUNT])
    monkeypatch.setattr(run_shortlist, "read_feedback", _no_feedback)
    monkeypatch.setattr(run_shortlist, "send_email", _send)

    assert asyncio.run(run_shortlist.main([])) == 0

    (body,) = bodies
    assert "superseded generation (2026) — successor Predator 27 seen 3 Dec 2026" in body
    assert ledger.read_bytes() == before


# ------------------------------------------------------------ review: ordering and gating


def test_a_successor_first_seen_by_a_later_hunt_should_reword_every_report(monkeypatch, tmp_path):
    """The broad observe-only hunt runs last and is where a new boot shows up first. The
    alert at the top of the email must not contradict the rows of an earlier hunt."""
    junior = Hunt(id="boots-junior", label="Junior", category=CATEGORY)
    archive = Hunt(id="boots-archive", label="Archive", category=CATEGORY, observe_only=True)
    old = _boot("adidas Predator 26 Elite FG", brand="adidas", price=90.0)
    outbox: list = []

    async def _scout(hunt, *_a, **_kw):
        return [old] if hunt.id == "boots-junior" else _listing()

    async def _no_feedback():
        return []

    async def _send(subject, body):
        outbox.append(body)
        return True

    def _judge(product, *_a, **_k):
        cheap = product.url == old.url
        return Verdict(cheap, 40.0 if cheap else 0.0, ("cheap",), "good" if cheap else "reject")

    _durable(monkeypatch, tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        run_hunt,
        "load_config",
        lambda _p: {"scrape": {"delay_seconds": 0, "max_confirmations": 0}},
    )
    monkeypatch.setattr(run_hunt, "load_hunts", lambda _c, _o="": [junior, archive])
    monkeypatch.setattr(run_hunt, "scout", _scout)
    monkeypatch.setattr(run_hunt, "read_feedback", _no_feedback)
    monkeypatch.setattr(run_hunt, "judge_hunt", _judge)
    monkeypatch.setattr(run_hunt, "send_email", _send)

    asyncio.run(run_hunt.run(Path("config.example.yaml")))

    (body,) = outbox
    assert "🆕" in body
    assert "superseded generation (2026) — successor Predator 27 seen" in body
    assert "current generation (2026)" not in body
    # The same sighting turns the older boot's verdict from a buy into a wait (roadmap 2.4).
    assert "🧭 **Wait until Predator 26 clears**: successor Predator 27 seen" in body


def test_a_filter_hiding_clearance_stock_should_not_hide_the_newest_boot():
    """config.example.yaml suggests `generation_status: [current, superseded]`. A Predator
    27 must read as it did before successors were listed: unstated, not rejected."""
    hunt = Hunt(
        id="boots",
        category=CATEGORY,
        good_offer=300.0,
        require={"generation_status": ("current", "superseded")},
    )

    verdict = run_hunt.judge_hunt(_boot("adidas Predator 27 Elite FG", brand="adidas"), hunt)

    assert verdict.is_deal
    assert any("generation_status" in reason for reason in verdict.reasons)


def test_requiring_a_status_no_hunt_can_see_should_be_refused():
    hunt = Hunt(id="boots", category=CATEGORY, require={"generation_status": ("upcoming",)})

    with pytest.raises(ValueError, match="never assigns"):
        run_hunt.validate_hunt(hunt)


def test_a_new_boot_on_sale_should_read_as_the_new_generation(tmp_path):
    watch = _seen_predator_27(tmp_path)
    boot = _boot("adidas Predator 27 League FG", brand="adidas", price=95.0)
    rows = [(boot, Verdict(True, 40.0, ("cheap",), "good"), Change(boot, "new"))]

    body = render_hunt_report(HUNT, watch.mark(rows, HUNT))

    assert "**takedown — not the flagship** · new generation" in body
