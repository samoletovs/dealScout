"""Unit tests for the daily hunt entrypoint (dealscout.run_hunt)."""

from __future__ import annotations

import pytest

from pathlib import Path

import dealscout.run_hunt as run_hunt


def test_help_should_print_help_rather_than_become_a_hunt_id():
    """`only` was sys.argv[1], so --help was read as a hunt id, matched nothing, and the
    run reported there was nothing to do — the same footgun run_shortlist had."""
    with pytest.raises(SystemExit) as exit_info:
        run_hunt.parse_args(["--help"])

    assert exit_info.value.code == 0


def test_a_mistyped_no_email_flag_should_refuse_rather_than_send():
    with pytest.raises(SystemExit) as exit_info:
        run_hunt.parse_args(["--no-emails"])

    assert exit_info.value.code != 0


def test_a_named_hunt_should_still_be_honoured():
    assert run_hunt.parse_args(["boots-junior"]).hunt == "boots-junior"
    assert run_hunt.parse_args([]).hunt == ""


def test_no_email_should_be_off_by_default_because_sending_is_the_point():
    assert run_hunt.parse_args([]).no_email is False
    assert run_hunt.parse_args(["--no-email"]).no_email is True


def _one_finding(monkeypatch, tmp_path, send_email):
    """Drive run() to exactly one finding, with a controllable send."""
    import asyncio as _asyncio

    from dealscout.models import Product, Verdict

    boot = Product(
        title="adidas Predator Elite FG",
        category="football_boots",
        price=55.0,
        reference_price=130.0,
        currency="EUR",
        url="https://shop.example/boot",
        brand="adidas",
        source="shop.example",
        sizes=frozenset({"37.33"}),
        sizes_known=True,
    )
    hunt = run_hunt.Hunt(id="boots", label="Boots", category="football_boots", sizes=("37.33",))

    async def _scout(*_a, **_kw):
        return [boot]

    async def _no_feedback():
        return []

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        run_hunt,
        "load_config",
        lambda _p: {"hunts": [], "scrape": {"delay_seconds": 0, "max_confirmations": 0}},
    )
    monkeypatch.setattr(run_hunt, "load_hunts", lambda _c, _o="": [hunt])
    monkeypatch.setattr(run_hunt, "scout", _scout)
    monkeypatch.setattr(run_hunt, "read_feedback", _no_feedback)
    monkeypatch.setattr(run_hunt, "judge_hunt", lambda *_a, **_k: Verdict(True, 60.0, ("cheap",), "must-buy"))
    monkeypatch.setattr(
        run_hunt,
        "classify",
        lambda product, *_a, **_k: run_hunt.Change(product=product, kind="new"),
    )
    monkeypatch.setattr(run_hunt, "send_email", send_email)
    return _asyncio


def test_findings_that_could_not_be_sent_should_fail_the_run(monkeypatch, tmp_path):
    """Sending is the point. For months this found boots and told nobody, exiting 0."""

    async def _refuses(_subject, _body):
        return False

    aio = _one_finding(monkeypatch, tmp_path, _refuses)

    with pytest.raises(run_hunt.EmailNotDelivered):
        aio.run(run_hunt.run(Path("config.example.yaml")))


def test_no_email_should_not_fail_for_not_sending(monkeypatch, tmp_path):
    """Without this, every local run that found something failed on a machine with no
    courier credentials - which is most machines, and none of them are broken."""

    async def _must_not_be_called(_subject, _body):  # pragma: no cover - the point is it isn't
        raise AssertionError("--no-email must not attempt a send")

    aio = _one_finding(monkeypatch, tmp_path, _must_not_be_called)

    aio.run(run_hunt.run(Path("config.example.yaml"), send=False))


def test_the_undelivered_error_should_name_how_much_was_lost():
    error = run_hunt.EmailNotDelivered(7)

    assert error.findings == 7
    assert "7" in str(error)


def test_a_hunt_should_report_and_remember_the_wanted_size_own_price(monkeypatch):
    """The monitor, the price log and the email all read what `run_hunt` returns, so the
    price there must be the wanted size's own — not the shop's cheapest size's."""
    import asyncio

    from dealscout.models import Product, SizeOffer
    from dealscout.spec import merge_vocab

    boot = Product(
        title="adidas Predator Elite FG",
        category="football_boots",
        price=45.0,  # the cheapest variant: an adult EU 44
        reference_price=None,
        currency="EUR",
        url="https://shop.example/boot",
        brand="adidas",
        source="shop.example",
        sizes=frozenset({"37.33", "44"}),
        sizes_known=True,
        size_offers=(SizeOffer("37.33", 95.0, True), SizeOffer("44", 45.0, True)),
    )
    hunt = run_hunt.Hunt(
        id="boots", category="football_boots", sizes=("37.33",), must_buy=70.0, good_offer=100.0
    )

    async def _scout(*_a, **_kw):
        return [boot]

    monkeypatch.setattr(run_hunt, "scout", _scout)
    config = {"scrape": {"delay_seconds": 0, "max_confirmations": 0}}

    results, candidates = asyncio.run(run_hunt.run_hunt(hunt, config, {}, merge_vocab(None)))

    assert [(p.price, v.band) for p, v, _ in results] == [(95.0, "good")]
    assert [p.price for p in candidates] == [95.0]


def test_our_own_price_log_should_order_the_email_not_the_shop_s_was_price(monkeypatch, tmp_path):
    """Two boots at the same €65. One shop claims "was €300" but has charged €65 for three
    weeks; the other claims "was €130" and charged €100 until today. Ranked on the claim the
    first leads; ranked on what our log watched, the real markdown does."""
    import asyncio
    from datetime import UTC, datetime, timedelta

    from dealscout.models import Product
    from dealscout.pricehistory import Observation

    def boot(title: str, url: str, was: float) -> Product:
        return Product(
            title=title, category="football_boots", price=65.0, reference_price=was,
            currency="EUR", url=url, brand="adidas", source=url.split("/")[2],
            sizes=frozenset({"37.33"}), sizes_known=True,
        )

    inflated = boot("adidas Predator Elite FG", "https://claims.example/predator", 300.0)
    genuine = boot("adidas F50 Elite FG", "https://honest.example/f50", 130.0)
    now = datetime.now(UTC)
    seen = [
        Observation(url=p.url, price=price, at=now - timedelta(days=days), source=p.source)
        for p, price in ((inflated, 65.0), (genuine, 100.0))
        for days in (21, 14, 7)
    ]
    prices = tmp_path / "prices"
    prices.mkdir()
    (prices / "seed.jsonl").write_text("".join(o.to_json() + "\n" for o in seen), encoding="utf-8")

    hunt = run_hunt.Hunt(
        id="boots", label="Boots", category="football_boots", sizes=("37.33",),
        must_buy=70.0, good_offer=100.0,
    )
    sent: list[str] = []

    async def _scout(*_a, **_kw):
        return [inflated, genuine]

    async def _no_feedback():
        return []

    async def _send(_subject, body):
        sent.append(body)
        return True

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEALSCOUT_PRICE_HISTORY_DIR", str(prices))
    no_fetching = {"scrape": {"delay_seconds": 0, "max_confirmations": 0}}
    monkeypatch.setattr(run_hunt, "load_config", lambda _p: no_fetching)
    monkeypatch.setattr(run_hunt, "load_hunts", lambda _c, _o="": [hunt])
    monkeypatch.setattr(run_hunt, "scout", _scout)
    monkeypatch.setattr(run_hunt, "read_feedback", _no_feedback)
    monkeypatch.setattr(run_hunt, "send_email", _send)

    findings = asyncio.run(run_hunt.run(Path("config.example.yaml")))

    assert [p.url for p, _, _ in findings["boots"]] == [genuine.url, inflated.url]
    [body] = sent
    assert body.index("F50") < body.index("Predator")
    assert "not a real markdown" in body


def test_a_size_price_drop_should_survive_a_size_less_hunt_seeing_the_same_listing(
    monkeypatch, tmp_path
):
    """boots-archive watches every size of the same listings and runs after boots-junior.
    Sharing one ledger entry per URL, its listing price overwrote the junior's EU 37.5
    price, and the junior's real drop from €95 to €75 was never reported."""
    import asyncio

    from dealscout.models import Product, SizeOffer

    def listing(own: float) -> Product:
        return Product(
            title="Nike Jr. Mercurial Superfly 10 Elite AG", category="football_boots",
            price=own, reference_price=None, currency="EUR",
            url="https://prodirectsport.example/products/superfly-10-elite-ag-jr",
            brand="Nike", source="prodirectsport.example", sizes=frozenset({"37.5", "44"}),
            sizes_known=True,
            size_offers=(SizeOffer("37.5", own, True), SizeOffer("44", 150.0, True)),
        )

    junior = run_hunt.Hunt(
        id="junior", category="football_boots", sizes=("37.5",), must_buy=70.0, good_offer=100.0
    )
    archive = run_hunt.Hunt(id="archive", category="football_boots", observe_only=True)
    shelf: list[Product] = []

    async def _scout(*_a, **_kw):
        return list(shelf)

    async def _no_feedback():
        return []

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEALSCOUT_PRICE_HISTORY_DIR", str(tmp_path / "prices"))
    no_fetching = {"scrape": {"delay_seconds": 0, "max_confirmations": 0}}
    monkeypatch.setattr(run_hunt, "load_config", lambda _p: no_fetching)
    monkeypatch.setattr(run_hunt, "load_hunts", lambda _c, _o="": [junior, archive])
    monkeypatch.setattr(run_hunt, "scout", _scout)
    monkeypatch.setattr(run_hunt, "read_feedback", _no_feedback)

    shelf[:] = [listing(95.0)]
    asyncio.run(run_hunt.run(Path("config.example.yaml"), send=False))
    shelf[:] = [listing(75.0)]
    findings = asyncio.run(run_hunt.run(Path("config.example.yaml"), send=False))

    [(product, _, change)] = findings["junior"]
    assert (product.price, change.kind, change.previous_price) == (75.0, "price-drop", 95.0)

def test_observe_only_hunt_logs_but_never_emails(monkeypatch, tmp_path):
    """An observe-only hunt feeds the price log for the whole range but must never reach the
    digest. Without the guard in run(), its always-deal boot becomes a finding and forces a
    send — burying the owner's real finds under the range."""
    logged: list = []

    async def _must_not_send(_subject, _body):  # pragma: no cover - the point is it isn't
        raise AssertionError("an observe-only hunt must not attempt a send")

    aio = _one_finding(monkeypatch, tmp_path, _must_not_send)
    # Turn the driver's single hunt into an observation-only one.
    observe_hunt = run_hunt.Hunt(
        id="boots-archive", label="Archive", category="football_boots", observe_only=True
    )
    monkeypatch.setattr(run_hunt, "load_hunts", lambda _c, _o="": [observe_hunt])
    monkeypatch.setattr(run_hunt, "append_dir", lambda obs, _dir: logged.extend(obs))
    monkeypatch.setattr(run_hunt, "rewrite_dir", lambda _hist, _dir: None)

    findings = aio.run(run_hunt.run(Path("config.example.yaml")))

    assert findings["boots-archive"] == [], "observe-only produces no reportable findings"
    assert len(logged) == 1, "but the boot's price is still logged"


def test_a_malformed_delivery_entry_should_cost_the_advice_never_the_email(monkeypatch, tmp_path, caplog):
    # The hunt never read `delivery:` before it gave each row a verdict; a typo there must
    # not stop the email that carries the finds.
    sent: list[str] = []

    async def _send(_subject, body):
        sent.append(body)
        return True

    aio = _one_finding(monkeypatch, tmp_path, _send)
    monkeypatch.setattr(
        run_hunt,
        "load_config",
        lambda _p: {
            "hunts": [],
            "scrape": {"delay_seconds": 0, "max_confirmations": 0},
            "delivery": {"shop.example": {"shipping": "€5"}},
        },
    )

    aio.run(run_hunt.run(Path("config.example.yaml")))

    (body,) = sent
    assert "adidas Predator Elite FG" in body
    assert "🧭" not in body
    assert "no buy/wait advice this run" in caplog.text


def test_every_reported_find_should_carry_its_verdict(monkeypatch, tmp_path):
    sent: list[str] = []

    async def _send(_subject, body):
        sent.append(body)
        return True

    aio = _one_finding(monkeypatch, tmp_path, _send)

    aio.run(run_hunt.run(Path("config.example.yaml")))

    (body,) = sent
    assert body.count("  - 🧭 **") == 1
