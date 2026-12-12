"""Unit tests for the digest composer."""

from __future__ import annotations

from dataclasses import replace

from dealscout.digest import compose_digest, render_senders
from dealscout.models import SaleEvent


def _event(brand: str, disc: float, cats: tuple[str, ...]) -> SaleEvent:
    return SaleEvent(brand, f"{disc:.0f}% off", disc, cats, f"http://{brand}", "x")


def test_digest_groups_by_band_and_drops_skips():
    events = [
        (_event("BOSS", 50.0, ("shirt",)), "must-look"),
        (_event("COS", 30.0, ("knitwear",)), "good"),
        (_event("H&M", 70.0, ("tee",)), "skip"),
    ]
    out = compose_digest(events)
    assert "Must-look" in out and "BOSS" in out
    assert "Good offers" in out and "COS" in out
    assert "H&M" not in out  # skipped brands never appear


def test_digest_is_friendly_when_empty():
    assert "nothing worth" in compose_digest([]).lower()


def test_digest_adds_feedback_prompt_when_base_url_given():
    events = [(_event("BOSS", 50.0, ("shirt",)), "must-look")]

    out = compose_digest(events, feedback_base_url="https://courier.example.com/api/feedback")

    assert "👍 keep" in out and "👎 skip" in out
    assert "https://courier.example.com/api/feedback" in out



def test_render_senders_lists_domains_with_counts():
    out = render_senders([("hugoboss.com", 3), ("cos.com", 1)])
    assert "hugoboss.com (3)" in out
    assert "cos.com (1)" in out


def test_render_senders_warns_when_no_newsletters():
    assert "check your subscriptions" in render_senders([]).lower()


def test_digest_shows_a_sales_phase_with_the_words_that_set_it():
    late = replace(_event("BOSS", 50.0, ("shirt",)), phase="late", phase_evidence="extra 20% off sale")
    main = replace(_event("COS", 40.0, ("knitwear",)), phase="main", phase_evidence="up to 40% off")

    out = compose_digest([(late, "must-look"), (main, "good")])

    assert "**late: extra off reduced stock** (“extra 20% off sale”)" in out
    assert "**main sale** (“up to 40% off”)" in out
    assert out.count("Sale phase:") == 1  # the legend, once


def test_digest_says_nothing_about_a_phase_it_could_not_read():
    out = compose_digest([(_event("BOSS", 50.0, ("shirt",)), "must-look")])

    assert "phase" not in out.lower()
