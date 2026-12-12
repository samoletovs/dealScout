"""Unit tests for email rendering helpers (dealscout.notify)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import date

import dealscout.notify as notify
from dealscout import channels
from dealscout.marketdata import Overdue
from dealscout.models import Hunt, Product, SizeOffer, Verdict
from dealscout.notify import (
    feedback_base_url,
    markdown_to_html,
    render_hunt_report,
    render_report,
    render_shortlist,
    tier_legend,
    year_legend,
)
from dealscout.monitor import canonical_url
from dealscout.pricehistory import PriceMemory
from dealscout.recommend import BUY, Reason, Recommendation
from dealscout.shortlist import Delivery, SourceCoverage


def test_send_email_logs_unexpected_send_errors_and_returns_false(monkeypatch, caplog):
    monkeypatch.setenv("COURIER_URL", "https://courier.example.com/api/send")
    monkeypatch.setenv("COURIER_KEY", "test-key")
    monkeypatch.setenv("DEALSCOUT_EMAIL_TO", "buyer@example.com")

    def fail_session():
        raise RuntimeError("courier unavailable")

    monkeypatch.setattr(notify.aiohttp, "ClientSession", fail_session)
    caplog.set_level(logging.ERROR, logger=notify.__name__)

    assert asyncio.run(notify.send_email("subject", "body")) is False
    assert "courier send failed: courier unavailable" in caplog.text


def _signal(url: str = "https://shop.example.com/p", source: str = "Test Store") -> tuple[Product, Verdict]:
    product = Product(
        title="BOSS wool crew",
        category="knitwear",
        price=45.0,
        reference_price=150.0,
        currency="EUR",
        url=url,
        materials={"wool": 1.0},
        brand="BOSS",
        source=source,
    )
    return product, Verdict(True, 42.0, ("70% off", "€45 → must-buy"), "must-buy")


def test_markdown_to_html_makes_feedback_links_clickable():
    body = render_report([_signal()], feedback_base_url="https://courier.example.com/api/feedback")

    html = markdown_to_html(body)

    assert html is not None
    assert '<a href="https://courier.example.com/api/feedback' in html
    assert "👍" in html and "👎" in html
    assert html.lstrip().startswith("<!DOCTYPE html>")


def test_feedback_base_url_derives_from_courier_url(monkeypatch):
    monkeypatch.setenv("COURIER_URL", "https://c.example.com/api/send")

    assert feedback_base_url() == "https://c.example.com/api/feedback"


def test_render_report_links_title_and_omits_raw_url():
    body = render_report([_signal(url="https://shop.example.com/boss")])

    # title is a clickable link to the product; no bare URL line hogging space
    assert "[BOSS wool crew — €45](https://shop.example.com/boss)" in body
    assert "\n- https://shop.example.com/boss" not in body


def test_render_report_quotes_the_was_price_as_the_shop_s_claim():
    body = render_report([_signal(url="https://shop.example.com/boss")])

    # _signal has reference_price 150 and price 45: the shop's claim, not our "-70%"
    assert "shop says “was €150”" in body
    assert "70%" not in body


def test_render_report_groups_by_store_most_first():
    a = _signal(url="https://s/1", source="Zalando")
    b = _signal(url="https://s/2", source="Zalando")
    c = _signal(url="https://s/3", source="About You")

    body = render_report([a, c, b])

    assert "## Zalando — 2 deal(s)" in body
    assert "## About You — 1 deal(s)" in body
    assert body.index("Zalando") < body.index("About You")  # store with more deals first
    assert " · new" in body  # everything is labelled new


def test_render_report_prioritizes_and_labels_brand_stores():
    boss = _signal(url="https://s/1", source="Hugo Boss")  # brand's own shop (items are BOSS)
    zal_a = _signal(url="https://s/2", source="Zalando")
    zal_b = _signal(url="https://s/3", source="Zalando")

    body = render_report([zal_a, zal_b, boss])

    assert "## Hugo Boss — 1 deal(s) (brand store)" in body
    # brand store leads even though Zalando has more deals
    assert body.index("Hugo Boss") < body.index("Zalando")


def test_markdown_to_html_renders_headings_and_bullets():
    html = markdown_to_html("# Title\n\n- one\n- two\n")

    assert "<h1>Title</h1>" in html
    assert "<li>one</li>" in html


def test_markdown_to_html_renders_a_pipe_table():
    # Tables are off by default in Python-Markdown, so the per-source breakdown would
    # otherwise reach the reader as a paragraph of literal pipe characters.
    html = markdown_to_html("| Source | Rows |\n|---|---:|\n| Pro:Direct | 6 |\n")

    assert "<table>" in html
    assert "<td>Pro:Direct</td>" in html


SHORTLIST_HUNT = Hunt(id="boots", label="Boots", sizes=("37",))
SHORTLIST_TABLE = {
    "prodirectsport.ie": Delivery(label="Pro:Direct (IE)", shipping=7.0),
    "komanda.lv": Delivery(label="komanda.lv (Rīga)", shipping=0.0),
}


def _boot(title: str, price: float, source: str) -> Product:
    return Product(
        title=title,
        category="football_boots",
        price=price,
        reference_price=None,
        currency="EUR",
        url=f"https://{source}/{title}",
        source=source,
        sizes=frozenset({"37"}),
        sizes_known=True,
    )


def test_render_shortlist_states_how_many_rows_each_source_contributed():
    # Diversity nobody can see is indistinguishable from none, and the "found" column is
    # what tells the reader six rows from one shop is the catalogue talking, not the ranker.
    coverage = [
        SourceCoverage("prodirectsport.ie", "Pro:Direct (IE)", count=6, cheapest=62.0, found=15),
        SourceCoverage("komanda.lv", "komanda.lv (Rīga)", count=2, cheapest=212.0, found=2),
    ]

    body = render_shortlist(
        SHORTLIST_HUNT,
        [_boot("A Elite", 40.0, "prodirectsport.ie")],
        [],
        SHORTLIST_TABLE,
        coverage=coverage,
    )

    assert "### Where these came from" in body
    assert "| Pro:Direct (IE) | 6 | €62 | 15 |" in body
    assert "| komanda.lv (Rīga) | 2 | €212 | 2 |" in body


def test_render_shortlist_warns_when_a_source_yielded_nothing_at_all():
    # Nothing scouted means the reader probably broke — this is the case worth an alarm.
    coverage = [
        SourceCoverage("prodirectsport.ie", "Pro:Direct (IE)", count=6, cheapest=62.0, found=15),
        SourceCoverage("futbola-apavi.lv", "futbola-apavi.lv", count=0, scouted=0),
    ]

    body = render_shortlist(
        SHORTLIST_HUNT,
        [_boot("A Elite", 40.0, "prodirectsport.ie")],
        [],
        SHORTLIST_TABLE,
        coverage=coverage,
    )

    assert "Nothing at all from futbola-apavi.lv" in body
    assert "| futbola-apavi.lv | 0 |" not in body  # a silent shop is a sentence, not a table row


def test_render_shortlist_does_not_warn_when_a_source_was_read_but_had_nothing_suitable():
    # Measured on futbola-apavi.lv: its Elite stock is adult-only, so it is read correctly
    # every run and matches nothing. Alarming about that weekly would train the reader to
    # ignore the warning, and it would then be worth nothing when a parser really dies.
    coverage = [
        SourceCoverage("prodirectsport.ie", "Pro:Direct (IE)", count=6, cheapest=62.0, found=15),
        SourceCoverage("futbola-apavi.lv", "futbola-apavi.lv", count=0, scouted=5),
    ]

    body = render_shortlist(
        SHORTLIST_HUNT,
        [_boot("A Elite", 40.0, "prodirectsport.ie")],
        [],
        SHORTLIST_TABLE,
        coverage=coverage,
    )

    assert "⚠️" not in body
    assert "Checked, nothing matching this hunt: futbola-apavi.lv (5 read)" in body


def test_render_shortlist_does_not_say_nothing_matched_when_a_source_was_merely_beaten():
    # A shop whose boots qualified but lost a place on a limited list has not "matched
    # nothing" — saying so would be false. Unreachable while there are fewer sources than
    # rows, but the source list is growing.
    coverage = [
        SourceCoverage("prodirectsport.ie", "Pro:Direct (IE)", count=6, cheapest=62.0, found=15),
        SourceCoverage("komanda.lv", "komanda.lv", count=0, found=3, scouted=9),
    ]

    body = render_shortlist(
        SHORTLIST_HUNT,
        [_boot("A Elite", 40.0, "prodirectsport.ie")],
        [],
        SHORTLIST_TABLE,
        coverage=coverage,
    )

    assert "⚠️" not in body
    assert "Qualified but did not make the list: komanda.lv (3 qualified)" in body
    assert "nothing matching this hunt" not in body


def test_render_shortlist_omits_the_breakdown_when_there_is_no_coverage():
    body = render_shortlist(SHORTLIST_HUNT, [], [], SHORTLIST_TABLE)

    assert "Where these came from" not in body


def test_a_listing_price_beside_a_confirmed_size_is_not_passed_off_as_that_size_price():
    # Most shops print one price per page. It is kept, but "EU 37 in stock · €62" must not
    # read as "EU 37 costs €62" unless the shop priced EU 37 itself.
    listing = _boot("A Elite", 62.0, "komanda.lv")
    sized = replace(
        _boot("B Elite", 70.0, "prodirectsport.ie"),
        size_offers=(SizeOffer("37", 70.0, True),),
        priced_size="37",
    )

    body = render_shortlist(SHORTLIST_HUNT, [listing, sized], [], SHORTLIST_TABLE)
    rows = body.split("\n- ")  # one block per row, its indented facts included

    assert "price not confirmed for this size" in next(r for r in rows if "A Elite" in r)
    assert "not confirmed" not in next(r for r in rows if "B Elite" in r)


def test_the_hunt_report_names_the_size_a_listing_price_is_not_confirmed_for():
    listing = _boot("A Elite", 62.0, "komanda.lv")
    results = [(listing, Verdict(True, 50.0, (), "must-buy"), None)]

    body = render_hunt_report(SHORTLIST_HUNT, results)

    assert "price not confirmed for EU 37" in body


def _seen(usual: float) -> PriceMemory:
    listing = PriceMemory(observations=60, span_days=30.0, enough_history=True, median=usual)
    return PriceMemory(observations=60, span_days=30.0, enough_history=False, listing=listing)


def test_a_row_states_the_markdown_our_log_shows_and_calls_an_inflated_was_a_claim():
    inflated = replace(_boot("A Elite", 65.0, "komanda.lv"), reference_price=300.0)
    genuine = replace(_boot("B Elite", 65.0, "prodirectsport.ie"), reference_price=130.0)
    memory = {inflated.url: _seen(65.0), genuine.url: _seen(100.0)}

    body = render_shortlist(SHORTLIST_HUNT, [inflated, genuine], [], SHORTLIST_TABLE, memory=memory)
    rows = body.split("\n- ")
    inflated_row = next(r for r in rows if "A Elite" in r)

    assert "shop says “was €300” — not a real markdown" in inflated_row
    assert "%" not in inflated_row  # nothing is computed from the claim
    assert "**−35% vs its usual €100 here (30 days)**" in next(r for r in rows if "B Elite" in r)


def test_short_note_should_leave_a_normal_note_alone():
    from dealscout.notify import short_note

    assert short_note("adidas official · Duntes iela 7") == "adidas official · Duntes iela 7"


def test_short_note_should_trim_a_note_long_enough_to_bury_the_row():
    # This is not hypothetical: a delivery note explaining how a shipping rate had been
    # established was printed beside every one of that source's rows, turning each into a
    # paragraph. Reasoning belongs in a config comment; the row gets the fact.
    from dealscout.notify import NOTE_LIMIT, short_note

    essay = (
        "Latvia falls under 'Other - Europe' in their own rate table, read off "
        "/en/customer-service/ordering on 2026-08-26, and it is the dearest postage here."
    )
    trimmed = short_note(essay)

    assert len(trimmed) <= NOTE_LIMIT
    assert trimmed.endswith("…")
    assert trimmed.startswith("Latvia falls under")


def test_short_note_should_collapse_whitespace_from_a_folded_yaml_note():
    from dealscout.notify import short_note

    assert short_note("ships to LV,\n   cost at checkout") == "ships to LV, cost at checkout"


def test_render_shortlist_warns_when_a_source_yield_falls_sharply():
    # The earlier signal. A source thins out long before it reaches zero, and the
    # zero-only alarm is what produced a wrong diagnosis once already.
    from dealscout.yields import Drop

    coverage = [
        SourceCoverage("prodirectsport.ie", "Pro:Direct (IE)", count=6, cheapest=62.0, found=15),
    ]
    fallen = [Drop(source="sportland.lv", label="Sportland (Rīga)", now=3, baseline=35)]

    body = render_shortlist(
        SHORTLIST_HUNT,
        [_boot("A Elite", 40.0, "prodirectsport.ie")],
        [],
        SHORTLIST_TABLE,
        coverage=coverage,
        fallen=fallen,
    )

    assert "Yield fell sharply" in body
    assert "Sportland (Rīga) returned 3, usually about 35" in body


def test_render_shortlist_says_nothing_about_yield_when_nothing_fell():
    coverage = [
        SourceCoverage("prodirectsport.ie", "Pro:Direct (IE)", count=6, cheapest=62.0, found=15),
    ]

    body = render_shortlist(
        SHORTLIST_HUNT,
        [_boot("A Elite", 40.0, "prodirectsport.ie")],
        [],
        SHORTLIST_TABLE,
        coverage=coverage,
        fallen=[],
    )

    assert "Yield fell" not in body


# --- the size-not-published note must describe the shops actually in it ------------


def _unsized(title: str, price: float, source: str) -> Product:
    """A product a shop priced but published no per-size stock for."""
    return replace(_boot(title, price, source), sizes=frozenset(), sizes_known=False)


def test_the_size_not_published_note_should_not_call_a_spanish_shop_riga():
    """The sentence was hardcoded as "Both are in Rīga" and went false when sources grew.

    Caught in a live run: the section led with Fútbol Emotion, in Spain, under a
    sentence telling the owner he could go and visit it.
    """
    table = {**SHORTLIST_TABLE, "futbolemotion.com": Delivery(label="Fútbol Emotion (ES)")}

    body = render_shortlist(
        SHORTLIST_HUNT,
        [],
        [_unsized("A Elite", 64.0, "futbolemotion.com")],
        table,
    )

    assert "in Rīga" not in body
    assert "phoned or visited" not in body


def test_the_size_not_published_note_should_count_the_riga_shops_that_are_there():
    table = {
        **SHORTLIST_TABLE,
        "futbolemotion.com": Delivery(label="Fútbol Emotion (ES)"),
        "sportland.lv": Delivery(label="Sportland (Rīga)", pickup=True),
    }

    body = render_shortlist(
        SHORTLIST_HUNT,
        [],
        [
            _unsized("A Elite", 64.0, "futbolemotion.com"),
            _unsized("B Elite", 104.0, "sportland.lv"),
        ],
        table,
    )

    assert "One is in Rīga, so it can also be phoned or visited." in body


def test_the_size_not_published_note_should_say_all_when_every_shop_is_local():
    table = {
        "sportland.lv": Delivery(label="Sportland (Rīga)", pickup=True),
        "teamsport.lv": Delivery(label="teamsport.lv (Rīga)", pickup=True),
    }

    body = render_shortlist(
        SHORTLIST_HUNT,
        [],
        [_unsized("A Elite", 104.0, "sportland.lv"), _unsized("B Elite", 120.0, "teamsport.lv")],
        table,
    )

    assert "All of them are in Rīga" in body


# --- the redesign: a phone-readable row, and the gloss said once --------------------
#
# These pin properties, not phrasing. "The gloss appears at most once" survives any
# rewording of the gloss; "RRP €220, -61% · cheapest…" did not, and broke on the first
# rewrite. The trap that cost a regression this week was a fixture that restated a value
# instead of relating two things — so these relate the count of the gloss to the number of
# rows, and the size of a row to a phone line, rather than asserting an exact sentence.

GLOSS = "top of the junior range"


def _tier_boot(title: str, price: float, source: str, tier: str, *, sizes_known: bool = True) -> Product:
    """A boot the catalogue has classified, so the tier label and its gloss are in play."""
    return replace(
        _boot(title, price, source),
        attrs={
            "tier": tier,
            "generation_status": "current",
            "generation_year": "2024",
            "soleplate": "FG",
            "silo": "f50",
            "fit": "junior",
        },
        sizes_known=sizes_known,
    )


def _boot_with_generation(status: str, year: str, tier: str = "adult-flagship") -> Product:
    return replace(
        _tier_boot(f"adidas Predator {status} FG", 120.0, "komanda.lv", tier),
        attrs={
            "tier": tier,
            "generation_status": status,
            "generation_year": year,
            "soleplate": "FG",
        },
    )


def test_a_current_generation_is_not_rendered_indistinguishably_from_a_superseded_one():
    # The row prints a *current* generation as the bare year and spells out a superseded
    # one. Put both in the same email at the same year and two rows read "2024" — one
    # current, one not. When that can happen, the email must carry the rule that tells
    # them apart, or the best stock silently reads as two years old and gets skipped.
    current = replace(
        _boot_with_generation("current", "2024", "junior-flagship"),
        url="https://prodirectsport.ie/current",
    )
    superseded = replace(
        _boot_with_generation("superseded", "2024", "adult-flagship"),
        url="https://komanda.lv/superseded",
    )
    body = render_shortlist(SHORTLIST_HUNT, [current, superseded], [], SHORTLIST_TABLE)

    # Both years are on the page...
    assert "2024" in body
    # ...so the disambiguating rule must be too: a reader cannot otherwise tell a bare
    # year (current) from the spelled-out "superseded generation (2024)".
    assert year_legend([current.attrs, superseded.attrs]) != ""
    assert year_legend([current.attrs, superseded.attrs]) in body


def test_the_year_rule_is_silent_when_no_bare_year_can_appear():
    # If nothing current-with-a-year is shown, no bare year is emitted, so naming the
    # rule would spend attention explaining a form the reader never meets.
    superseded = _boot_with_generation("superseded", "2022")
    body = render_shortlist(SHORTLIST_HUNT, [superseded], [], SHORTLIST_TABLE)

    assert year_legend([superseded.attrs]) == ""
    assert "year on its own" not in body


def test_the_year_rule_is_said_at_most_once():
    # Like the tier gloss: it is a legend, not a per-row note.
    junior = [
        _tier_boot(f"adidas F50 Elite {i} FG", 60.0 + 10 * i, "prodirectsport.ie", "junior-flagship")
        for i in range(8)
    ]
    body = render_shortlist(SHORTLIST_HUNT, junior, [], SHORTLIST_TABLE)

    assert body.count("year on its own means the current generation") == 1


def _junior_shortlist() -> str:
    junior = [
        _tier_boot(f"adidas F50 Elite {i} FG", 60.0 + 10 * i, "prodirectsport.ie", "junior-flagship")
        for i in range(8)
    ]
    return render_shortlist(SHORTLIST_HUNT, junior, [], SHORTLIST_TABLE)


def test_the_tier_gloss_is_said_at_most_once_however_many_rows_carry_the_label():
    # The measured bloat: the same sentence appeared on all 15 junior rows, ~11% of the
    # whole email. It is good writing worth reading once; a legend is where it belongs.
    body = _junior_shortlist()

    assert body.count("junior flagship") >= 8  # the label is still on every row
    assert body.count(GLOSS) == 1  # the explanation is not


def test_the_gloss_is_silent_when_no_row_needs_explaining():
    # An all-adult week: "adult flagship" is self-describing, so nothing is glossed.
    adult = [_tier_boot("adidas Predator Elite FG", 120.0, "komanda.lv", "adult-flagship")]
    body = render_shortlist(SHORTLIST_HUNT, adult, [], SHORTLIST_TABLE)

    assert GLOSS not in body
    assert tier_legend([{"tier": "adult-flagship"}]) == ""


def test_a_row_no_longer_dumps_the_machine_attribute_chain():
    # "FG · f50 · junior" is engine output nobody buys on; the tier label and the size
    # already carry the decision. The silo/fit tokens must not reach the reader — checked
    # on the fact lines, not the whole body, since a URL slug may legitimately contain them.
    body = _junior_shortlist()

    for line in _fact_lines(body):
        assert " · f50" not in line and "· f50 ·" not in line
        assert " · junior" not in line and "· junior ·" not in line


def _fact_lines(body: str) -> list[str]:
    """The human-facing detail lines of a shortlist: the indented facts under each row,
    excluding the feedback line, whose URLs are an unavoidable cost paid once per row."""
    return [
        ln
        for ln in body.splitlines()
        if ln.startswith("  - ") and "feedback" not in ln and "seen it?" not in ln
    ]


def test_no_fact_line_wraps_past_a_couple_of_phone_lines():
    # A phone shows ~40 chars per line. The old detail line averaged 194 and ran to 223 —
    # five wrapped lines per boot, twenty times. Cap the fact lines (delivery notes aside)
    # so a row stays glanceable. The feedback URLs are measured separately; they are the
    # one thing plain text cannot shrink.
    junior = [
        _tier_boot(f"adidas F50 Elite {i} FG", 60.0 + 10 * i, "prodirectsport.ie", "junior-flagship")
        for i in range(6)
    ]
    body = render_shortlist(SHORTLIST_HUNT, junior, [], SHORTLIST_TABLE)

    for line in _fact_lines(body):
        assert len(line) <= 160, line


def test_feedback_links_survive_in_both_plain_text_and_html():
    # Constraint 2: the 👍/👎 loop must not be lost. Plain text keeps the honest URL;
    # HTML keeps it too, behind a pill — same link, both ways.
    junior = [_tier_boot("adidas F50 Elite FG", 62.0, "prodirectsport.ie", "junior-flagship")]
    base = "https://courier.example.com/api/feedback"
    body = render_shortlist(SHORTLIST_HUNT, junior, [], SHORTLIST_TABLE, feedback_base_url=base)

    assert body.count(f"({base}?p=dealscout&v=up") == 1
    assert body.count(f"({base}?p=dealscout&v=down") == 1

    html = markdown_to_html(body)
    assert html.count("v=up") == 1 and html.count("v=down") == 1
    assert "👍" in html and "👎" in html


def test_html_renders_feedback_as_a_compact_styled_pill_not_a_naked_url():
    # The HTML is what he actually sees; there the giant URL hides behind a tappable pill.
    junior = [_tier_boot("adidas F50 Elite FG", 62.0, "prodirectsport.ie", "junior-flagship")]
    base = "https://courier.example.com/api/feedback"
    body = render_shortlist(SHORTLIST_HUNT, junior, [], SHORTLIST_TABLE, feedback_base_url=base)

    html = markdown_to_html(body)

    # the pill is a styled anchor, and the URL is an href attribute, not visible text
    assert "border-radius" in html
    assert 'style="display:inline-block' in html


def test_html_keeps_the_honest_caveats_and_coverage_warnings():
    # Constraint 1: compress caveats, never delete them. A broken-reader alarm and the
    # size-not-published note must still reach the HTML reader.
    coverage = [
        SourceCoverage("prodirectsport.ie", "Pro:Direct (IE)", count=1, cheapest=62.0, found=3),
        SourceCoverage("futbola-apavi.lv", "futbola-apavi.lv", count=0, scouted=0),
    ]
    body = render_shortlist(
        SHORTLIST_HUNT,
        [_tier_boot("adidas F50 Elite FG", 62.0, "prodirectsport.ie", "junior-flagship")],
        [_unsized("Nike Elite", 89.0, "sportland.lv")],
        {**SHORTLIST_TABLE, "sportland.lv": Delivery(label="Sportland (Rīga)", pickup=True)},
        coverage=coverage,
    )
    html = markdown_to_html(body)

    assert "Nothing at all from futbola-apavi.lv" in html
    assert "not per-size stock" in html  # the size-not-published honesty survives


# --- delivered price from outside the EU, and the market calendar (roadmap 1.1, 1.2) ----

DEC_1 = date(2026, 12, 1)  # inside the €3-duty and €2-fee period


def _uk_source(monkeypatch, route: str = "ioss") -> dict:
    """Map uk.example to the channel map's UK webshop and return a table that ships it."""
    uk = replace(channels.load().get("uk-webshop"), hosts=("uk.example",), import_route=route)
    real = channels.for_host
    monkeypatch.setattr(channels, "for_host", lambda host: uk if host == "uk.example" else real(host))
    return {**SHORTLIST_TABLE, "uk.example": Delivery(label="UK shop", shipping=15.0)}


def test_a_uk_find_shows_its_delivered_price_and_the_customs_rules_once(monkeypatch):
    table = _uk_source(monkeypatch)
    boots = [_boot("A Elite", 100.0, "uk.example"), _boot("B Elite", 100.0, "uk.example")]

    body = render_shortlist(SHORTLIST_HUNT, boots, [], table, today=DEC_1)

    assert "— ≈€125 + clearance fee**" in body
    assert "€83 + €15 delivery + €3 duty + €2 EU fee + €22 VAT" in body
    assert body.count("🛃 Delivered prices from outside the EU") == 1
    assert "sent via IOSS, 1 Jul 2026 – 1 Jul 2028" in body
    assert "21% Latvian VAT on goods + delivery + duty + fee" in body


def test_a_find_whose_import_route_is_unknown_says_unknown(monkeypatch):
    table = _uk_source(monkeypatch, route="unknown")

    body = render_shortlist(SHORTLIST_HUNT, [_boot("A Elite", 100.0, "uk.example")], [], table, today=DEC_1)

    assert "— delivered price unknown**" in body
    assert "import route not stated" in body
    assert "≈€" not in body
    assert "delivered price is unknown come after every row with one" in body


def test_a_shortlist_with_every_delivered_price_known_does_not_explain_unknown_ones(monkeypatch):
    table = _uk_source(monkeypatch)

    body = render_shortlist(SHORTLIST_HUNT, [_boot("A Elite", 100.0, "uk.example")], [], table, today=DEC_1)

    assert "delivered price is unknown" not in body


def test_the_coverage_table_says_unknown_for_a_shop_without_a_delivered_price():
    # source_coverage leaves `cheapest` empty when every row of a shop has an unknown
    # delivered price; the floor those rows sort on is not that shop's cheapest price.
    coverage = [SourceCoverage("uk.example", "UK shop", count=1, cheapest=None, found=1)]

    body = render_shortlist(SHORTLIST_HUNT, [], [], SHORTLIST_TABLE, coverage=coverage)

    assert "| UK shop | 1 | unknown | 1 |" in body


def test_an_eu_shortlist_carries_no_customs_note():
    body = render_shortlist(SHORTLIST_HUNT, [_boot("A Elite", 40.0, "prodirectsport.ie")], [], SHORTLIST_TABLE)

    assert "🛃" not in body
    assert "— €47**" in body


def test_the_market_calendar_block_is_printed_when_given():
    block = "### 📅 Next 6 weeks in the market\n\n- **6 Jan – 2 Feb** · France: winter soldes · [source](https://example.com)"

    body = render_shortlist(SHORTLIST_HUNT, [], [], SHORTLIST_TABLE, market=block)

    assert block in body


def test_market_data_due_for_re_verification_is_said_in_the_shortlist():
    due = [Overdue("data/market/channels.yaml", date(2026, 8, 27), 11)]

    body = render_shortlist(SHORTLIST_HUNT, [], [], SHORTLIST_TABLE, market_due=due)

    assert (
        "Market data due for re-verification: data/market/channels.yaml, "
        "last verified 2026-08-27 (11 entries)"
    ) in body


def test_a_shortlist_on_current_market_data_carries_no_re_verification_warning():
    body = render_shortlist(SHORTLIST_HUNT, [], [], SHORTLIST_TABLE, market_due=[])

    assert "re-verification" not in body


# --- the buy / wait / watch verdict on each row (roadmap 2.4) -------------------------------


def _advice() -> Recommendation:
    return Recommendation(
        BUY,
        (
            Reason("ladder", "good rung (p25 of 2,240 daily prices over 92 days)", "medium"),
            Reason("stock", "only 2 of 9 sizes left, yours among them", "high"),
            Reason("next-sale", "no sale with a recorded depth ahead", "none"),
        ),
        decided_by=2,
    )


def test_a_shortlist_row_should_carry_its_verdict_right_under_its_price():
    boot = _boot("adidas Predator Elite FG", 95.0, "prodirectsport.ie")

    body = render_shortlist(
        SHORTLIST_HUNT, [boot], [], SHORTLIST_TABLE, advice={canonical_url(boot.url): _advice()}
    )

    lines = body.splitlines()
    head = next(i for i, line in enumerate(lines) if line.startswith("- **1."))
    verdict = (
        "  - 🧭 **Buy now**: good rung (p25 of 2,240 daily prices over 92 days); "
        "only 2 of 9 sizes left, yours among them"
    )
    assert lines[head + 1] == verdict
    assert len(verdict) <= 160
    assert body.count(notify.ADVICE_LEGEND) == 1


def test_a_hunt_row_should_carry_its_verdict_under_the_deal():
    boot = _boot("adidas Predator Elite FG", 95.0, "prodirectsport.ie")
    row = (boot, Verdict(True, 40.0, ("cheap",), "good"), None)

    body = render_hunt_report(SHORTLIST_HUNT, [row], advice={canonical_url(boot.url): _advice()})

    assert "\n  - 🧭 **Buy now**: good rung (p25 of 2,240 daily prices over 92 days); only 2" in body
    assert notify.ADVICE_LEGEND in body


def test_without_advice_a_row_carries_no_verdict_and_no_legend():
    boot = _boot("adidas Predator Elite FG", 95.0, "prodirectsport.ie")

    body = render_shortlist(SHORTLIST_HUNT, [boot], [], SHORTLIST_TABLE)

    assert "🧭" not in body
