"""Spec extraction — read structured attributes out of a product title.

The wardrobe judge asks "what is this made of?". A boot hunt asks "is this the
top-tier model, and is the soleplate AG or FG?". Rather than hardcode either, the
engine reads a **vocabulary**: a declarative map of ``category -> attribute -> value ->
patterns``. Adding running shoes, skis or headphones is a config change, not a code
change.

``DEFAULT_VOCAB`` ships the domain knowledge (which is not user data, so it belongs
in code alongside ``judge.NATURAL_FIBRES``); a config ``vocab:`` block is merged over
it, so a user can extend or correct it without a release.

Everything here is pure and unit-tested.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from typing import Any

logger = logging.getLogger(__name__)

# Domain vocabulary. Values are tried in declaration order, so the FIRST match wins:
# list the strongest/most-preferred reading first (a boot sold as "FG/AG" resolves to
# AG, which is correct — it is AG-capable).
DEFAULT_VOCAB: dict[str, dict[str, dict[str, list[str]]]] = {
    "football_boots": {
        # Top tier is the athlete boot (RRP €200+). Everything else is a takedown
        # version: same silo name, cheaper materials, plastic soleplate.
        "tier": {
            "elite": [
                "elite",  # Nike + adidas top tier
                "ultimate",  # Puma top tier (Future / Ultra Ultimate)
                "premium",  # Mizuno Morelia Neo / Alpha "Made in Japan" tier
                "pro edition",
            ],
            "mid": ["pro", "academy", "league", "match", "competition", "advanced"],
            "entry": ["club", "play", "academy jr", "team", "sala", "essential"],
        },
        "soleplate": {
            "AG": ["ag", "ag pro", "artificial ground", "artificial grass"],
            "FG": ["fg", "firm ground"],
            "SG": ["sg", "sg pro", "soft ground"],
            "MG": ["mg", "multi ground", "multi-ground"],
            "TF": ["tf", "turf", "astro turf"],
            "IC": ["ic", "indoor", "futsal", "sala"],
        },
        # Collar height, which Nike and adidas both sell as separate boots at separate
        # prices under ONE model name: teamsport.lv lists "PHANTOM 6 HIGH ELITE FG" at
        # €329.99 beside "PHANTOM 6 LOW ELITE FG" at €299.99. Without this they resolve to
        # the same identity and their prices pool, so "cheapest seen" for the High can
        # quote the Low. It is the same distinction the Mercurial line expresses by *name*
        # — Superfly is the collar, Vapor the low — which the catalogue already keeps
        # apart as two silos; Phantom says it in a word instead, and nothing was reading it.
        #
        # Only the bare words, because the matcher is boundary-safe: "low" cannot match
        # inside "below" and "high" cannot match inside "highlight".
        #
        # Known and accepted limitation: a colourway written "green HIGH VIS yellow" reads
        # as a collar. Measured on 1,987 real product slugs from the production log, that
        # is 1 false positive against 231 correct reads, and the one is an Under Armour
        # boot no Nike/adidas hunt would keep. It also fails in the safe direction — a
        # spurious cut splits a boot from its own history rather than pooling two boots,
        # and this file already prefers a missed pooling to a wrong one. Excluding it would
        # mean teaching a category-neutral matcher about football colourways, which costs
        # more than the mistake.
        "cut": {
            "high": ["high"],
            "mid": ["mid"],
            "low": ["low"],
        },
        # Closure, which adidas sells as separate boots at separate prices under ONE tier
        # name: "adidas predator elite laceless fg" and "adidas predator elite fg" are a
        # laceless boot and a laced boot, priced apart on the same shelf. Without this they
        # resolve to the same identity and their prices pool, so "cheapest seen" for the
        # laceless can quote the laced — and in the production log the laced low is €55
        # under the true laceless low on Predator Elite FG (€75 pooled vs €130 laceless),
        # €48 on F50 Elite FG. It is the collar case (#49) again: a within-tier SKU variant
        # the tier explainer must NOT draw (#42 put `laceless`/`ll` in catalogue `noise`,
        # stripped before tier is read) but which the price identity still has to see, or it
        # pools two boots.
        #
        # Only the marked value `laceless` is vocab'd; laced is the unstated default and
        # keys as `unknown`. Adding an explicit `laced` token would split silently-laced
        # listings ("predator elite fg") from explicitly-laced ones and pool nothing useful,
        # so it is deliberately absent. `ll` is adidas' own shorthand ("f50 elite ll fg",
        # "copa pure iv elite ll fg") and is included; the boundary-safe matcher keeps it
        # from matching inside "elite" or "yellow".
        #
        # False positives were measured, not assumed: across 1,987 real product slugs from
        # the production log the vocabulary reads `laceless` 95 times, every one a genuine
        # laceless adidas/Puma boot and zero spurious — the bare `ll` shorthand (22 of the
        # 95) never appears except adjacent to a silo name. It also fails in the safe
        # direction: a spurious closure splits a boot from its own history rather than
        # pooling two boots, which this file already prefers.
        "closure": {
            "laceless": ["laceless", "ll"],
        },
        "silo": {
            # Nike
            "mercurial superfly": ["mercurial superfly", "superfly"],
            "mercurial vapor": ["mercurial vapor", "vapor"],
            "phantom": ["phantom", "phantom gx", "phantom luna", "phantom gt"],
            "tiempo legend": ["tiempo legend", "tiempo", "legend"],
            # adidas
            "predator": ["predator"],
            "f50": ["f50", "x crazyfast", "x speedportal"],
            "copa": ["copa pure", "copa sense", "copa"],
            # Puma
            "future": ["future"],
            "ultra": ["ultra"],
            # Others worth knowing
            "morelia": ["morelia neo", "morelia"],
            "tiempo emerald": ["emerald"],
        },
        "fit": {
            # "jr" also matches a name ("Vini Jr"). For football boots a junior reading must
            # survive without the catalogue's `junior_false_friends` (hunt.attrs_from_title).
            "junior": [
                "jr",
                "junior",
                "kids",
                "kid",
                "youth",
                "children",
                "boys",
                "girls",
                "preschool",
                "preschoolers",
                "toddler",
                "toddlers",
            ],
            "senior": ["senior", "adult", "mens", "men"],
        },
    },
    "running_shoes": {
        "tier": {
            "elite": [
                "elite",
                "adios pro",
                "endorphin pro",
                "alphafly",
                "vaporfly",
                "metaspeed",
                "cielo x1",
                "endorphin elite",
                "fuelcell supercomp",
            ],
            "mid": ["boston", "tempo", "zoom fly", "endorphin speed", "rebel", "mach"],
            "entry": ["pegasus", "ride", "clifton", "supernova", "winflo", "revolution"],
        },
        "plate": {
            "carbon": ["carbon", "carbon plate", "carbitex"],
            "nylon": ["nylon plate", "pebax plate"],
        },
        "surface": {
            "trail": ["trail", "speedgoat", "terrex", "peregrine"],
            "road": ["road"],
        },
    },
}

_SIZE_PREFIX_RE = re.compile(r"^\s*(?:euro|eur|eu|size|sz|storlek|razmer)[\s.:]*", re.IGNORECASE)
_SIZE_NUM_RE = re.compile(r"^(\d{1,2})(?:[.,](\d{1,2}))?$")
_SIZE_PAREN_RE = re.compile(r"\(\s*(\d{1,2}(?:[.,]\d{1,2})?)\s*\)")
# Half sizes as retailers actually print them: Shopify variant titles from
# prodirectsport.ie read "37½", and some shops write "37 1/2". Both used to fall through
# the numeric match and normalise to "", silently deleting every half size from the stock
# set — which is exactly the size a junior 37/37.5 hunt is looking for.
_SIZE_HALF_RE = re.compile(r"\s*(?:\u00bd|1\s*/\s*2)")
# adidas sizes in thirds, printed "36⅔" / "37⅓" (or "36 2/3" / "37 1/3"). These are not a
# curiosity: adidas EU 37 *is* 37⅓, so dropping them hid every adidas Elite boot in the
# owner's size. Kept as precise decimals rather than rounded to 37 — a boot that fits is
# worth finding, but claiming 37⅓ "is" 37 would be a confident guess about someone's foot.
_SIZE_THIRD_RE = re.compile(r"\s*(?:\u2153|1\s*/\s*3)")
_SIZE_TWO_THIRD_RE = re.compile(r"\s*(?:\u2154|2\s*/\s*3)")
_APOSTROPHE_RE = re.compile(r"[''`\u2019]")


def _pattern(token: str) -> re.Pattern[str]:
    """Compile a vocabulary token into a tolerant, boundary-safe matcher.

    Spaces in a token match any run of separators, so ``"firm ground"`` also matches
    ``Firm-Ground`` and ``firm/ground``. Lookarounds (rather than ``\\b``) keep short
    tokens like ``ag`` from matching inside ``vantage`` while still matching ``AG-PRO``.
    """
    parts = [re.escape(p) for p in token.strip().lower().split()]
    body = r"[\s\-/_.]+".join(parts)
    return re.compile(rf"(?<![a-z0-9]){body}(?![a-z0-9])", re.IGNORECASE)


def merge_vocab(overrides: dict[str, Any] | None) -> dict[str, dict[str, dict[str, list[str]]]]:
    """Merge a config ``vocab:`` block over ``DEFAULT_VOCAB`` (per attribute).

    A user-supplied attribute REPLACES the default for that attribute, so a wrong
    default can be corrected outright rather than only added to.
    """
    merged = {cat: {a: dict(v) for a, v in attrs.items()} for cat, attrs in DEFAULT_VOCAB.items()}
    for category, attrs in (overrides or {}).items():
        if not isinstance(attrs, dict):
            continue
        target = merged.setdefault(str(category), {})
        for attr, values in attrs.items():
            if isinstance(values, dict):
                target[str(attr)] = {str(k): list(v or []) for k, v in values.items()}
    return merged


def extract_attrs(title: str, category: str, vocab: dict | None = None) -> dict[str, str]:
    """Read the attributes of ``category`` out of a product title.

    Returns only attributes actually found — a missing key means "the title didn't
    say", which callers must treat as *unknown*, never as *absent*.
    """
    table = (vocab if vocab is not None else merge_vocab(None)).get(category, {})
    if not table:
        return {}
    # "Kids'" and "Kids’" must both match the token "kids".
    haystack = _APOSTROPHE_RE.sub("", title)
    found: dict[str, str] = {}
    for attr, values in table.items():
        for value, tokens in values.items():
            if any(_pattern(t).search(haystack) for t in tokens if str(t).strip()):
                found[attr] = value
                break
    return found


def normalise_size(raw: object) -> str:
    """Normalise a size label to a canonical string ('EU 37,5' -> '37.5', '38.0' -> '38').

    Handles the dual notation British retailers use, ``4.5 (37.5)``, where the bracketed
    value is the EU size — the one a hunt is written in. Also folds the half-size glyphs
    ``37½`` and ``37 1/2`` into ``37.5``. Returns "" when the value isn't a plain numeric
    size, so callers can skip it rather than compare noise.
    """
    text = str(raw or "").strip()
    # Fold fractions before anything else: the '/' split below would otherwise cut
    # "37 1/2" at the slash and leave "37 1", which then fails the numeric match.
    # Two-thirds first, so "2/3" is not misread as a "1/3" plus stray digit.
    text = _SIZE_TWO_THIRD_RE.sub(".67", text)
    text = _SIZE_THIRD_RE.sub(".33", text)
    text = _SIZE_HALF_RE.sub(".5", text)
    bracketed = _SIZE_PAREN_RE.search(text)
    if bracketed:
        text = bracketed.group(1)
    else:
        text = _SIZE_PREFIX_RE.sub("", text).strip()
        text = text.split("/")[0].strip()  # "37.5 / UK 4.5" -> EU part
    match = _SIZE_NUM_RE.match(text)
    if not match:
        return ""
    whole, frac = match.group(1), match.group(2)
    # "38.0" and "38.50" are the same size as "38" and "38.5"; compare them that way.
    frac = (frac or "").rstrip("0")
    if frac:
        return f"{whole}.{frac}"
    return whole


def normalise_sizes(values: Iterable[object]) -> frozenset[str]:
    """Normalise a collection of size labels, dropping anything unparseable."""
    return frozenset(s for s in (normalise_size(v) for v in values) if s)


# Below this, a number is not a European shoe size. UK sizing runs 1-13, so a bare "4.5"
# from a British retailer normalises perfectly and means EU 37-ish, not EU 4.5.
EU_SIZE_FLOOR = 20.0


def is_eu_size(size: object) -> bool:
    """True when a single normalised size is plausibly a European shoe size."""
    try:
        return float(str(size)) >= EU_SIZE_FLOOR
    except (TypeError, ValueError):
        return False


def looks_like_eu(sizes: Iterable[str]) -> bool:
    """True when a size set plausibly uses EU sizing at all.

    Reading a UK size table as EU would reject every boot that actually fits, and a
    confident wrong answer is the one failure mode a co-pilot must not have. Callers
    treat a False here as "the page stated sizes, but not in a system we can read" —
    i.e. unknown, so the human verifies — rather than as "the size is unavailable".
    """
    return any(is_eu_size(size) for size in sizes)


def size_matches(wanted: Iterable[str], available: Iterable[str]) -> bool:
    """True when any wanted size is available (both normalised before comparing)."""
    want = normalise_sizes(wanted)
    have = normalise_sizes(available)
    return bool(want & have)
