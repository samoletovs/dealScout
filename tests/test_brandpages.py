"""Brand sale and archive pages for the household bot (dealscout.brandpages, brand_pages.yaml)."""

from __future__ import annotations

from datetime import date

import pytest

from dealscout import brandpages, channels
from dealscout.marketdata import load_yaml


def test_the_shipped_file_is_sourced_dated_and_well_formed():
    assert brandpages.validate(load_yaml(brandpages.BRAND_PAGES_FILE), today=date.today()) == []


def test_no_entry_claims_a_live_check_the_research_could_not_make():
    assert not any(brand.live_verified for brand in brandpages.load())


def test_every_named_channel_is_in_the_channel_map():
    known = {c.id for c in channels.load().channels}

    assert {b.channel for b in brandpages.load() if b.channel} <= known


@pytest.mark.parametrize("typed", ["apc", "A.P.C.", "a.p.c", "APC "])
def test_a_brand_is_found_however_it_is_typed(typed):
    found = brandpages.find(typed)

    assert found is not None and found.id == "apc"
    assert [p.url for p in found.pages] == ["https://www.apcstore.com/collections/surplus"]


def test_red_flags_and_aliases_from_the_playbook_are_carried():
    assert "temporarily unavailable" in brandpages.find("Ted Baker").warning
    assert brandpages.find("Hugo Boss").id == "boss"
    assert brandpages.find("Zxqbrand") is None


def test_a_malformed_entry_is_rejected():
    data = {"brands": [{
        "id": "x", "brand": "X", "move": "m", "pages": [{"url": "http://x.example/sale", "kind": "sale",
                                                          "platform": "shopify", "robots": "unknown"}],
        "ships_to_lv": "maybe", "live_verified": False,
    }]}

    problems = brandpages.validate(data)

    assert any("no source" in p for p in problems)
    assert any("pages.0.url" in p for p in problems)
    assert any("ships_to_lv" in p for p in problems)
