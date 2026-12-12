"""A member's profile: brands, avoid list, sizes, needs, pages — and what each edit reports."""

from __future__ import annotations

from dealbot.profile import MAX_BRANDS, MAX_PAGES, Need, Page, Profile, clean_brand


def test_brands_dedupe_regardless_of_case_and_diacritics_and_keep_the_first_spelling():
    profile = Profile()
    profile.add_brands(["Džemperis Co"])

    change = profile.add_brands(["dzemperis co", "Sunspel"])

    assert profile.brands == ["Džemperis Co", "Sunspel"]
    assert (change.added, change.already) == (["Sunspel"], ["Džemperis Co"])


def test_liking_an_avoided_brand_moves_it_and_says_so():
    profile = Profile(avoid=["Zara"])

    change = profile.add_brands(["zara"])

    assert (profile.brands, profile.avoid) == (["zara"], [])
    assert change.moved == ["zara"]


def test_avoiding_a_favourite_moves_it_the_other_way():
    profile = Profile(brands=["COS"])

    change = profile.add_avoid(["COS"])

    assert (profile.brands, profile.avoid, change.moved) == ([], ["COS"], ["COS"])


def test_remove_falls_back_to_the_avoid_list_and_reports_misses():
    profile = Profile(brands=["COS"], avoid=["Zara"])

    change = profile.remove_brands(["cos", "ZARA", "Arket"])

    assert (change.removed, change.removed_other, change.missing) == (["COS"], ["Zara"], ["Arket"])
    assert (profile.brands, profile.avoid) == ([], [])


def test_a_full_list_refuses_rather_than_dropping_an_old_favourite():
    profile = Profile(brands=[f"Brand{i}" for i in range(MAX_BRANDS)])

    change = profile.add_brands(["OneMore"])

    assert change.refused == ["OneMore"]
    assert len(profile.brands) == MAX_BRANDS


def test_links_and_filler_words_are_not_brands():
    assert clean_brand("https://cos.com") is None
    assert clean_brand("www.cos.com") is None
    assert clean_brand("and") is None
    assert clean_brand("«A.P.C.»") == "A.P.C."
    assert clean_brand("COS.") == "COS"


def test_needs_are_numbered_from_one_and_removed_by_number():
    profile = Profile()
    profile.add_need(Need(item="wool jumper"))
    profile.add_need(Need(item="chinos"))

    removed = profile.remove_need(1)

    assert removed.item == "wool jumper"
    assert [n.item for n in profile.needs] == ["chinos"]
    assert profile.remove_need(5) is None


def test_pages_refuse_duplicates_and_overflow():
    profile = Profile()
    assert profile.add_page(Page(url="https://a.example.com/")) == ("added", 1)
    assert profile.add_page(Page(url="https://a.example.com/")) == ("already", 1)
    for i in range(MAX_PAGES - 1):
        profile.add_page(Page(url=f"https://shop{i}.example.com/"))

    assert profile.add_page(Page(url="https://late.example.com/")) == ("full", 0)
    assert profile.remove_page(url="https://a.example.com/")[0] == 1


def test_a_profile_round_trips_and_tolerates_junk():
    profile = Profile(
        language="lv", brands=["COS"], avoid=["Zara"], sizes={"shoes": "42", "dress": "38"},
        needs=[Need(item="kleita", size="38", max_price=90.0, deadline="2026-12-24")],
        pages=[Page(url="https://www.cos.com/sale", note="COS")], paused=True, muted=["boots-junior"],
    )
    assert Profile.from_dict(profile.to_dict()) == profile

    junk = Profile.from_dict({
        "language": "xx", "brands": ["", "https://x.y", "COS", "cos"], "sizes": {"nope": "42", "shoes": "huge"},
        "needs": [{"item": ""}, "text"], "pages": [{"url": ""}],
    })
    assert (junk.language, junk.brands, junk.sizes, junk.needs, junk.pages) == ("en", ["COS"], {}, [], [])
