"""Tests for ``dealscout.ask``: one product page, the market data, an honest answer.

No network: ``ask``'s guarded page fetch and its DNS lookup are stubbed, and the market data
is a fixture ``price-history`` checkout written to a temporary directory.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

import dealscout.ask as ask_module
from dealscout.ask import AskError, Market, advise, ask, check_url, delivered_cost
from dealscout.marketlog import LISTING, Rollup, write_rollups
from dealscout.models import Hunt, Product
from dealscout.pricehistory import Observation, PriceMemory
from dealscout.recommend import BUY, WAIT, WATCH

TODAY = date(2026, 12, 1)
SF10 = "nike/mercurial superfly/10/adult-flagship/fg/adult/unknown/unknown/unknown"
V16 = "nike/mercurial vapor/16/adult-flagship/fg/adult/unknown/unknown/unknown"
URL = "https://www.unisportstore.com/football-boots/nike-superfly-10-elite-fg/123/"


def _page(title: str, offers: list[tuple[str, float, bool]] | None = None, price: float = 85.0) -> str:
    """A product page as schema.org ld+json: one offer per size, or one for the listing."""
    if offers is None:
        rows = [{"@type": "Offer", "price": f"{price:.2f}", "priceCurrency": "EUR",
                 "availability": "https://schema.org/InStock"}]
    else:
        rows = [
            {"@type": "Offer", "name": f"EU {size}", "price": f"{amount:.2f}", "priceCurrency": "EUR",
             "availability": f"https://schema.org/{'InStock' if stocked else 'OutOfStock'}"}
            for size, amount, stocked in offers
        ]
    node = {"@context": "https://schema.org", "@type": "Product", "name": title, "offers": rows}
    return f'<html><head><script type="application/ld+json">{json.dumps(node)}</script></head><body></body></html>'


@pytest.fixture
def web(monkeypatch):
    """Serve one page for any URL, an empty robots.txt, and a public address for every host."""
    served: dict = {"page": _page("Nike Mercurial Superfly 10 Elite FG"), "robots": "", "asked": []}

    async def _get(url):
        served["asked"].append(url)
        return served["robots"] if url.endswith("/robots.txt") else served["page"]

    async def _resolve(_host):
        return ["93.184.216.34"]

    monkeypatch.setattr(ask_module, "_get", _get)
    monkeypatch.setattr(ask_module, "_resolve", _resolve)
    return served


def _checkout(tmp_path: Path, *, successors: dict | None = None) -> Path:
    """A price-history checkout: 40 days of two superseded Nike Elites at two shops."""
    root = tmp_path / "price-history"
    (root / "prices").mkdir(parents=True)
    lines = []
    start = datetime(2026, 10, 15, 6, tzinfo=UTC)
    for day in range(40):
        at = start + timedelta(days=day)
        for key, shop, price in ((SF10, "unisportstore.com", 90.0 + day), (V16, "prodirectsport.ie", 150.0)):
            lines.append(
                Observation(
                    url=f"https://{shop}/{key.split('/')[1].replace(' ', '-')}",
                    price=price,
                    at=at,
                    source=shop,
                    boot_key=key,
                ).to_json()
            )
    (root / "prices" / "2026-11.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if successors is not None:
        (root / "successors.json").write_text(json.dumps(successors), encoding="utf-8")
    return root


# --- the URL guard -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("ftp://shop.example/boot", "invalid-url"),
        ("https://user:secret@shop.example/boot", "invalid-url"),
        ("http://localhost:8080/boot", "not-public"),
        ("http://127.0.0.1/boot", "not-public"),
        ("http://10.0.0.7/boot", "not-public"),
        ("http://[::1]/boot", "not-public"),
        ("http://router/boot", "not-public"),
        ("https://nas.local/boot", "not-public"),
    ],
)
def test_a_link_that_is_not_an_http_page_on_a_public_host_should_be_refused(url, code):
    with pytest.raises(AskError) as refused:
        check_url(url)

    assert refused.value.code == code


def test_a_public_shop_link_should_pass_the_guard():
    assert check_url(f"  {URL} ") == URL


def test_a_refused_link_should_answer_with_a_code_and_fetch_nothing(web):
    result = ask("http://192.168.1.10/boot", data=None, today=TODAY)

    assert (result.ok, result.error) == (False, "not-public")
    assert web["asked"] == []


def test_a_host_resolving_to_a_private_address_should_be_refused(web, monkeypatch):
    async def _private(_host):
        return ["10.1.2.3"]

    monkeypatch.setattr(ask_module, "_resolve", _private)

    result = ask(URL, data=None, today=TODAY)

    assert result.error == "not-public"
    assert web["asked"] == []


@pytest.mark.parametrize(
    ("setup", "code"),
    [("robots", "robots"), ("no-page", "fetch-failed"), ("no-product", "no-product")],
)
def test_a_page_that_cannot_be_read_should_say_why(web, setup, code):
    if setup == "robots":
        web["robots"] = "User-agent: *\nDisallow: /\n"
    elif setup == "no-page":
        web["page"] = None
    else:
        web["page"] = "<html><body>Hello</body></html>"

    result = ask(URL, data=None, today=TODAY)

    assert (result.ok, result.error) == (False, code)


def test_a_size_that_is_not_a_size_should_be_refused(web):
    result = ask(URL, size="large", data=None, today=TODAY)

    assert result.error == "bad-size"


@pytest.mark.parametrize("host", ["foo..com", ".example.com", f"{'a' * 64}.com"])
def test_a_host_name_that_cannot_exist_should_be_an_answer_not_an_exception(web, host):
    result = ask(f"http://{host}/boot", data=None, today=TODAY)

    assert (result.ok, result.error) == (False, "invalid-url")
    assert web["asked"] == []


# --- redirects: every hop is checked like the link itself -----------------------------------


def _hops(answers: dict[str, tuple[int, str, str | None]]):
    """A one-request fetcher that answers from a table and records what was requested."""
    requested: list[str] = []

    async def hop(url):
        requested.append(url)
        return answers[url]

    return hop, requested


def test_a_redirect_to_a_private_address_should_be_refused_before_it_is_requested(web):
    hop, requested = _hops({URL: (302, "http://127.0.0.1:8080/secret", None)})

    with pytest.raises(AskError) as refused:
        asyncio.run(ask_module._follow(URL, hop))

    assert refused.value.code == "not-public"
    assert requested == [URL]


def test_a_redirect_to_a_name_that_resolves_privately_should_be_refused(web, monkeypatch):
    async def _resolve(host):
        return ["10.0.0.5"] if host == "intranet.example.com" else ["93.184.216.34"]

    monkeypatch.setattr(ask_module, "_resolve", _resolve)
    hop, requested = _hops({URL: (301, "https://intranet.example.com/admin", None)})

    with pytest.raises(AskError) as refused:
        asyncio.run(ask_module._follow(URL, hop))

    assert refused.value.code == "not-public"
    assert requested == [URL]


def test_a_relative_redirect_on_the_same_shop_should_be_followed(web):
    moved = "https://www.unisportstore.com/new-home/"
    hop, requested = _hops({URL: (301, "/new-home/", None), moved: (200, "", "<html>page</html>")})

    body = asyncio.run(ask_module._follow(URL, hop))

    assert body == "<html>page</html>"
    assert requested == [URL, moved]


def test_endless_redirects_should_stop(web):
    hop, _ = _hops({URL: (302, URL, None)})

    with pytest.raises(AskError) as refused:
        asyncio.run(ask_module._follow(URL, hop))

    assert refused.value.code == "fetch-failed"


def test_the_connection_should_refuse_a_name_that_resolves_privately():
    class _Inner:
        async def resolve(self, host, port=0, family=0):
            return [{"hostname": host, "host": "192.168.1.20", "port": port, "family": family,
                     "proto": 0, "flags": 0}]

    resolver = ask_module._PublicResolver.__new__(ask_module._PublicResolver)
    resolver._inner = _Inner()

    with pytest.raises(OSError, match="not public"):
        asyncio.run(resolver.resolve("rebinding.example.com", 443))


def test_an_unreadable_robots_file_should_mean_no_stated_rule(monkeypatch):
    async def _refused(_url):
        raise AskError("not-public", "redirected somewhere private")

    monkeypatch.setattr(ask_module, "_get", _refused)

    assert asyncio.run(ask_module._robots_allows(URL)) is True


# --- answering from the market data --------------------------------------------------------


def test_a_boot_at_the_bottom_of_its_class_should_be_a_buy_from_the_price_log_ladder(web, tmp_path):
    result = ask(URL, data=_checkout(tmp_path), today=TODAY)

    assert result.ok
    assert result.identity.boot_key == SF10
    assert result.data.ladder_source == "price log"
    assert result.recommendation.action == BUY
    assert result.recommendation.reasons[0].says.startswith("can't-miss rung (p10 of 80 daily prices")


def test_journal_rollups_should_be_preferred_to_the_price_log(tmp_path):
    root = _checkout(tmp_path)
    row = Rollup(
        month="2026-11", key=SF10, shop="unisportstore.com", count=1, days=1, listings=1,
        low=99.0, median=99.0, high=99.0, first_day=date(2026, 11, 2), last_day=date(2026, 11, 2),
        prices=((99.0, 1),), basis=LISTING,
    )
    write_rollups(root / "journal" / "rollups", [row])

    market = Market.load(root, TODAY)

    assert market.ladder_source == "journal rollups"
    assert market.observations == 80


def test_without_a_checkout_the_answer_should_still_come_and_say_what_is_missing(web, tmp_path):
    result = ask(URL, data=tmp_path / "nowhere", today=TODAY)

    assert result.ok
    assert result.recommendation.action == WATCH
    assert result.recommendation.alert_at is None
    assert result.data.note == f"no price-history checkout at {tmp_path / 'nowhere'}"


def test_a_seen_successor_should_turn_the_answer_into_waiting_for_the_clearance(web, tmp_path):
    web["page"] = _page("adidas Predator 26 Elite FG", price=200.0)
    ledger = {"adidas/predator/27": {"name": "Predator 27", "first_seen": "2026-12-03T06:00:00+00:00"}}

    result = ask(URL, data=_checkout(tmp_path, successors=ledger), today=TODAY)

    assert result.recommendation.action == WAIT
    assert result.recommendation.until == "Predator 26 clears"
    assert result.successor.name == "Predator 27"
    assert result.data.successors_seen == 1


def test_the_asked_size_should_price_the_answer_and_never_appear_in_it(web, tmp_path, caplog):
    web["page"] = _page(
        "Nike Mercurial Superfly 10 Elite FG",
        [("36.5", 79.0, True), ("43.5", 85.0, False), ("44", 85.0, True)],
    )
    caplog.set_level(logging.DEBUG)

    result = ask(URL, size="36.5", data=_checkout(tmp_path), today=TODAY)

    assert result.listing.price == 79.0
    assert result.listing.price_basis == "size"
    assert result.stock.wanted is True
    text = result.to_json() + result.render() + caplog.text
    assert "36.5" not in text and "36,5" not in text


def test_a_sold_out_size_should_be_watched(web, tmp_path):
    web["page"] = _page("Nike Mercurial Superfly 10 Elite FG", [("36.5", 79.0, False), ("44", 85.0, True)])

    result = ask(URL, size="36.5", data=_checkout(tmp_path), today=TODAY)

    assert result.recommendation.action == WATCH
    assert result.recommendation.reasons[0].says == "your size is sold out here"


def test_per_size_prices_in_another_unit_should_not_price_the_answer(web, tmp_path):
    # A theme's variant JSON in cents, beside the page's own price in euros.
    variants = '"variants":[{"title":"36.5","available":true,"price":7900},{"title":"44","available":true,"price":8500}]'
    web["page"] = _page("Nike Mercurial Superfly 10 Elite FG", price=85.0).replace(
        "<body>", f"<body><script>var product = {{{variants}}};</script>"
    )

    result = ask(URL, size="36.5", data=None, today=TODAY)

    assert result.listing.price == 85.0
    assert result.listing.price_basis == "listing"
    assert result.stock.wanted is True


def test_the_json_answer_should_carry_the_schema_and_every_section(web, tmp_path):
    result = ask(URL, data=_checkout(tmp_path), today=TODAY, budget=120.0)

    data = json.loads(result.to_json())

    assert data["schema"] == 1
    assert set(data) >= {"listing", "identity", "stock", "memory", "ladder", "calendar", "recommendation", "data"}
    assert data["recommendation"]["action"] == "buy"
    assert data["identity"]["name"] == "Nike Superfly 10 · adult flagship · FG"


# --- delivery and the emails ---------------------------------------------------------------


def _boot(**changes) -> Product:
    base = dict(
        title="Nike Mercurial Superfly 10 Elite FG",
        category="football_boots",
        price=85.0,
        reference_price=None,
        currency="EUR",
        url="https://www.unisportstore.com/sf10",
        source="unisportstore.com",
        brand="Nike",
        sizes=frozenset({"37.5"}),
        sizes_known=True,
    )
    base.update(changes)
    return Product(**base)


def test_delivery_should_come_from_the_channel_map_and_stay_unknown_for_an_unknown_shop():
    known = delivered_cost(_boot(), TODAY)

    assert known is not None and known.total == 92.0
    assert delivered_cost(_boot(source="nowhere.example"), TODAY) is None


def test_advise_should_key_each_row_by_url_and_honour_the_hunts_deadline(tmp_path):
    hunt = Hunt(
        id="boots", category="football_boots", sizes=("37.5",), must_buy=70.0, good_offer=150.0,
        never_above=150.0, deadline=TODAY + timedelta(days=3),
    )
    market = Market.load(_checkout(tmp_path), TODAY)
    boot = _boot(price=140.0)

    advice = advise([boot], hunt=hunt, market=market, memory={}, today=TODAY)

    rec = advice[boot.url]
    assert rec.action == BUY
    assert rec.reasons[0].code == "deadline"


def test_the_command_line_should_print_json_and_exit_by_outcome(web, tmp_path, capsys):
    ok = ask_module.main([URL, "--data", str(_checkout(tmp_path)), "--today", "2026-12-01", "--json"])
    printed = json.loads(capsys.readouterr().out)
    refused = ask_module.main(["file:///etc/passwd", "--data", str(tmp_path)])

    assert ok == 0 and printed["ok"] is True
    assert refused == 2
    assert "No answer for file:///etc/passwd" in capsys.readouterr().out


def test_a_hunt_deadline_should_be_read_from_config_and_refused_when_malformed():
    assert Hunt.from_dict({"id": "boots", "deadline": "2027-03-01"}).deadline == date(2027, 3, 1)
    with pytest.raises(ValueError, match="deadline must be a date"):
        Hunt.from_dict({"id": "boots", "deadline": "spring"})


def test_a_page_should_decode_by_the_charset_it_names_when_the_server_names_none():
    page = '<html><head><meta charset="windows-1257"></head><body>Rīga</body></html>'

    charset = ask_module._charset(None, page.encode("windows-1257"))

    assert charset == "windows-1257"
    assert ask_module._charset(None, b'<meta charset="no-such-codec">') == "utf-8"


def test_a_refused_redirect_inside_a_fetch_should_keep_its_code(monkeypatch):
    async def _refusing_follow(_url, _hop):
        raise AskError("not-public", "that address is not a public shop")

    monkeypatch.setattr(ask_module, "_follow", _refusing_follow)

    with pytest.raises(AskError) as refused:
        asyncio.run(ask_module._get(URL))

    assert refused.value.code == "not-public"
