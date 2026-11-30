"""The channel map in data/market/channels.yaml (pure, no network)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

from dealscout import channels
from dealscout.landedcost import ImportTerms
from dealscout.marketdata import load_yaml

ROOT = Path(__file__).resolve().parent.parent


def _row(channel_id: str) -> tuple[dict, dict]:
    data = load_yaml("channels.yaml")
    row = next(r for r in data["channels"] if r["id"] == channel_id)
    return data, row


def test_the_shipped_channel_map_is_sourced_and_dated():
    assert channels.validate(load_yaml("channels.yaml"), date.today()) == []


def test_the_shipped_channel_map_is_not_overdue_for_a_check():
    overdue = channels.stale(load_yaml("channels.yaml"), date.today())

    assert not overdue, (
        "re-check these against their sources and bump last_verified:\n" + "\n".join(overdue)
    )


def test_no_configured_boots_source_is_moved_out_of_the_eu():
    """The shortlist quotes customs for any shop the map does not place in the EU.

    A boots source mapped outside the EU, or to an unknown zone, would silently re-rank
    the boots shortlist. Every host the example config reads must be EU or unmapped.
    """
    config = yaml.safe_load((ROOT / "config.example.yaml").read_text(encoding="utf-8"))
    urls = list(config.get("delivery") or {})
    for hunt in config.get("hunts") or []:
        urls += list(hunt.get("watch") or [])
        urls += [str(c.get("origin") or c.get("sitemap") or "") for c in hunt.get("catalogs") or []]
    hosts = {urlsplit(u if "//" in u else f"//{u}").netloc.removeprefix("www.") for u in urls}

    moved = {
        host: channel.customs_zone
        for host in sorted(h for h in hosts if h)
        if (channel := channels.for_host(host)) is not None and channel.customs_zone != "EU"
    }

    assert moved == {}


@pytest.mark.parametrize("field", ["source", "last_verified", "evidence"])
def test_a_channel_missing_its_provenance_is_rejected(field):
    data, row = _row("prodirect")
    del row[field]

    assert any(p.startswith("channels.prodirect: no ") for p in channels.validate(data))


def test_a_source_that_is_not_a_url_is_rejected():
    data, row = _row("prodirect")
    row["source"] = "SOURCES.md"

    assert any("must be an http(s) URL" in p for p in channels.validate(data))


def test_an_unknown_cost_must_be_written_as_unknown_not_left_out():
    data, row = _row("futbolemotion")
    del row["delivery"]["cost"]

    assert any("delivery.cost is required" in p for p in channels.validate(data))


def test_a_bare_yes_is_rejected_because_yaml_reads_it_as_true():
    data, row = _row("prodirect")
    row["ships_to_lv"] = True

    assert any("ships_to_lv" in p for p in channels.validate(data))


def test_a_host_cannot_belong_to_two_channels():
    data, row = _row("komanda")
    row["hosts"] = ["prodirectsport.ie"]

    assert any("already belongs to prodirect" in p for p in channels.validate(data))


def test_an_eu_channel_cannot_carry_an_import_route():
    data, row = _row("prodirect")
    row["customs"]["route"] = "ioss"

    assert any("no import route" in p for p in channels.validate(data))


def test_for_host_ignores_www_and_falls_back_to_the_parent_domain():
    assert channels.for_host("www.prodirectsport.ie").id == "prodirect"
    assert channels.for_host("shop.vinted.lv").id == "vinted"


def test_an_unknown_host_is_not_guessed():
    assert channels.for_host("unknown-shop.example") is None


def test_a_uk_webshop_yields_non_eu_import_terms_with_an_unknown_route():
    uk = channels.load().get("uk-webshop")

    assert uk.import_terms() == ImportTerms(zone="non-EU", route="unknown", price_vat=0.20, origin="UK")


def test_free_delivery_over_a_threshold_is_free_and_below_it_stays_unknown():
    zalando = channels.load().get("zalando-lv")

    assert zalando.shipping_for(30.0) == 0.0
    assert zalando.shipping_for(20.0) is None
