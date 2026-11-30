"""Parse brand newsletters into SaleEvents and judge them for the digest.

Newsletters are the anti-bot-proof sale signal: brands email us the discount.
We extract a brand-level SaleEvent (brand, max discount, categories, link) and
judge it by brand tier + discount depth into a digest band. Pure functions, so
they are easy to unit-test without a live inbox.

Each event also gets the *phase* of the sale it announces (:func:`sale_phase`):
early (member pre-sale or early access), main (the public sale, "up to X% off"), or
late ("extra X% off sale", "already reduced"), which is a second-stage markdown. The
phase decides whether waiting pays, so the digest prints it with the words that set it.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

from .judge import brand_tier
from .models import SaleEvent

logger = logging.getLogger(__name__)

_DISCOUNT_RE = re.compile(r"(\d{1,2})\s*%")
_SALE_WORDS = ("sale", "off", "discount", "outlet", "clearance")
_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "tee": ("t-shirt", "tee", "polo"),
    "shirt": ("shirt",),
    "knitwear": ("knit", "jumper", "sweater", "cardigan", "pullover"),
    "trousers": ("trouser", "chino", "pants", "jeans"),
    "jacket": ("jacket", "blazer"),
    "outerwear": ("coat", "parka", "overcoat", "outerwear"),
    "shoes": ("shoe", "sneaker", "trainer", "boot", "loafer"),
    "accessory": ("belt", "wallet", "bag", "scarf", "sock"),
}


_PCT = r"\d{1,2}(?:\s*[-–]\s*\d{1,2})?\s*%"
_EXTRA = r"(?:extra|additional|further)"
_REDUCED = r"(?:sale|reduced|markdowns?|marked[- ]down|outlet|clearance|surplus|archive|discounted)"
_GAP = r"[^.!?\n]{0,40}?"  # a few words, never across a sentence or a block of the email
_FLAGS = re.IGNORECASE

# Second-stage markdown: an extra cut on stock that is already reduced (docs/market/01 §3,
# docs/market/04 §4: PVH EXTRA10, Scotch & Soda "extra 10–50% on OUTLET", A.P.C. extra
# 20% on Surplus, Marc O'Polo members +10% on reduced stock).
_LATE = tuple(
    re.compile(pattern, _FLAGS)
    for pattern in (
        rf"\b{_EXTRA}\s+{_PCT}{_GAP}\b{_REDUCED}\b",
        rf"{_PCT}\s+{_EXTRA}\b{_GAP}\b{_REDUCED}\b",
        rf"\b{_REDUCED}\b{_GAP}\b{_EXTRA}\s+{_PCT}",
        rf"\+\s*{_PCT}{_GAP}\b{_REDUCED}\b",
        rf"\bup\s+to\s+{_PCT}{_GAP}(?:\+|\bplus\b|\band\b|&)\s*(?:an?\s+)?extra\s?\d{{1,2}}\b",
        r"\balready[- ](?:reduced|discounted|marked[- ]down)\b",
        r"\b(?:final|further|last|new|extra|deeper)\s+(?:reductions|markdowns|price cuts)\b",
        r"\b(?:final|last)\s+(?:pieces|sizes)\b",
        rf"\bon top of\b{_GAP}\b{_REDUCED}\b",
    )
)
# An "extra" that is about something other than a sale: a sign-up code, full-price stock.
_NOT_A_MARKDOWN = re.compile(
    r"first order|sign(?:ing)? up|subscrib|welcome|new customer|full[- ]price|new arrivals|"
    r"new collection",
    _FLAGS,
)
# An extra discount that explicitly leaves sale stock out is not a second markdown.
_EXCLUDES_SALE = re.compile(
    r"(?:exclud\w*|except|excl\.?|not\s+(?:valid|applicable|available)\s+(?:on|for|to))\s+"
    r"(?:\w+\s+){0,2}?(?:sale|reduced|outlet|markdowns?|discounted)"
    r"|(?:sale|reduced|outlet|discounted)\s+(?:items?\s+|styles?\s+|products?\s+)?(?:are\s+)?"
    r"(?:excluded|not\s+included)"
    r"|\bnon[- ](?:sale|reduced|discounted|outlet)\b"
    r"|\b(?:but|other\s+than)\s+(?:the\s+)?sale\b",
    _FLAGS,
)
# A pitch to join a programme describes its perks; it announces no sale.
_MEMBERSHIP_PITCH = re.compile(r"\bjoin\b|become a member|not a member|sign(?:ing)? up", _FLAGS)
# Early: phrases that only ever mean a sale opening first for some people.
_EARLY = tuple(
    re.compile(pattern, _FLAGS)
    for pattern in (
        r"\bpre[- ]?(?:sale|access)\b",
        r"\bprivate\s+sale\b",
        r"\bventes?\s+priv[ée]es?\b",
        r"\bsale\s+preview\b",
    )
)
# Early, but only when the same sentence is about a sale: "early access" alone is as often
# about a new collection.
_EARLY_IF_SALE = tuple(
    re.compile(pattern, _FLAGS)
    for pattern in (
        r"\b(?:early|first|priority|exclusive|vip)\s+access\b",
        r"\bmembers?(?:'|’)?(?:\s*-\s*|\s+)(?:only|exclusive|early|first|preview)\b",
        r"\b(?:for|to)\s+(?:our\s+)?(?:members|subscribers|insiders)\s+(?:only|first)\b",
        r"\bbefore\s+(?:everyone|anyone|the\s+public)\b",
    )
)
_SALE_WORD = re.compile(
    r"%|\b(?:sale|soldes|saldi|rebajas|reductions|markdowns|discount|deals?)\b", _FLAGS
)
# A discount figure: what makes a sale public and real, as opposed to a "Sale" nav link.
_OFFER = tuple(
    re.compile(pattern, _FLAGS)
    for pattern in (rf"\bup\s+to\s+(?:-\s*)?{_PCT}(?:\s+off)?", rf"{_PCT}\s+off\b")
)
_SALE_NAME = re.compile(
    r"\b(?:sale|soldes|saldi|rebajas|izpārdošana|reductions|markdowns|clearance)\b", _FLAGS
)
_BLOCK_TAGS = (
    "p", "div", "li", "tr", "td", "th", "table", "section", "article", "header",
    "footer", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "center", "blockquote",
)


@dataclass(frozen=True)
class PhaseReading:
    """Which phase a sale is in, and the words in the email that said so."""

    phase: str  # "early" | "main" | "late" | "unknown"
    evidence: str = ""


def _phase_text(subject: str, body_html: str) -> str:
    """The email as lines: subject first, then one line per block of the body.

    Block boundaries matter. ``get_text(" ")`` would run a "10% off your first order"
    banner into the "Shop the sale" button beneath it, and the pair would read as an
    extra discount on sale stock.
    """
    soup = BeautifulSoup(body_html or "", "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for tag in soup.find_all(_BLOCK_TAGS):
        tag.insert(0, "\n")
        tag.append("\n")
    text = f"{' '.join(subject.split())}\n{soup.get_text(' ')}"
    text = re.sub(r"[ \t\r\f\v\u00a0]+", " ", text)
    return re.sub(r" ?\n[\s]*", "\n", text).strip()


def _sentence_span(text: str, start: int, end: int) -> tuple[int, int]:
    """Where the sentence or line around ``text[start:end]`` begins and ends."""
    left = max(text.rfind(mark, 0, start) for mark in ".!?\n") + 1
    rights = [i for i in (text.find(mark, end) for mark in ".!?\n") if i != -1]
    return left, min(rights) if rights else len(text)


def _sentence(text: str, start: int, end: int) -> str:
    left, right = _sentence_span(text, start, end)
    return text[left:right]


def _around(text: str, match: re.Match[str]) -> str:
    """The match's sentence without the match, to ask what *else* that sentence says."""
    left, right = _sentence_span(text, match.start(), match.end())
    return f"{text[left:match.start()]} {text[match.end():right]}"


def _quote(match: re.Match[str]) -> str:
    return " ".join(match.group(0).split())[:60]


def _late(text: str) -> PhaseReading | None:
    for pattern in _LATE:
        for match in pattern.finditer(text):
            sentence = _sentence(text, match.start(), match.end())
            if not (_NOT_A_MARKDOWN.search(sentence) or _EXCLUDES_SALE.search(sentence)):
                return PhaseReading("late", _quote(match))
    return None


def _offer(text: str) -> re.Match[str] | None:
    """The first discount figure that is a sale's own: not a sign-up code, not a
    full-price promotion, and not an "extra" cut, which belongs to the late phase."""
    for pattern in _OFFER:
        for match in pattern.finditer(text):
            before = text[max(0, match.start() - 16) : match.start()]
            if re.search(rf"(?:\b{_EXTRA}\s+(?:an?\s+)?|\+\s*)$", before, _FLAGS):
                continue
            if not _NOT_A_MARKDOWN.search(_sentence(text, match.start(), match.end())):
                return match
    return None


def _not_a_sale_cue(text: str, match: re.Match[str]) -> bool:
    """A cue in a sign-up pitch or about a new collection, not about a sale."""
    sentence = _sentence(text, match.start(), match.end())
    return bool(_NOT_A_MARKDOWN.search(sentence) or _MEMBERSHIP_PITCH.search(sentence))


def _from_headline(headline: str, body: str) -> PhaseReading | None:
    """The subject states what the email is about, so a cue there decides."""
    late = _late(headline)
    if late:
        return late
    for pattern in _EARLY:
        match = pattern.search(headline)
        if match and not _not_a_sale_cue(headline, match):
            return PhaseReading("early", _quote(match))
    for pattern in _EARLY_IF_SALE:
        match = pattern.search(headline)
        if not match or _not_a_sale_cue(headline, match):
            continue
        # "Members get early access from 18 Nov" names no sale itself. The body must then
        # carry a real discount, not just a "Sale" link or a first-order code.
        if _SALE_WORD.search(_around(headline, match)) or _offer(body):
            return PhaseReading("early", _quote(match))
    offer = _offer(headline)
    if not offer and not _EXCLUDES_SALE.search(headline):
        offer = _SALE_NAME.search(headline)
    if not offer:
        return None
    # "Black Friday: up to 40% off" over a members' extra on sale stock is still late.
    return _late(body) or PhaseReading("main", _quote(offer))


def _from_body(body: str) -> PhaseReading | None:
    """Without a cue in the subject, the body decides, but boilerplate may not.

    An early cue counts only when its sentence names a sale besides the cue: a footer's
    "become a member for pre-sale access" names none. A bare "Sale" (a navigation link)
    is not a main sale either; only a discount figure is.
    """
    late = _late(body)
    if late:
        return late
    for pattern in (*_EARLY, *_EARLY_IF_SALE):
        for match in pattern.finditer(body):
            if _SALE_WORD.search(_around(body, match)) and not _not_a_sale_cue(body, match):
                return PhaseReading("early", _quote(match))
    offer = _offer(body)
    return PhaseReading("main", _quote(offer)) if offer else None


def sale_phase(subject: str, body_html: str) -> PhaseReading:
    """Read which phase of a sale a brand newsletter announces.

    * **late**: an extra cut on already-reduced stock ("extra 20% off sale", "already
      reduced", "up to 50% + EXTRA10", "final reductions"). Checked first, because a
      members' extra on sale stock is still a second markdown.
    * **early**: a member pre-sale, private sale or early access to the sale.
    * **main**: the public sale, such as "up to X% off" on its own.
    * **unknown**: none of these. How deep a discount is never decides the phase.

    The subject decides when it says anything; the body only when it does not, because
    footers and navigation repeat the same membership and "Sale" boilerplate in every
    email a brand sends.
    """
    headline, _, body = _phase_text(subject, body_html).partition("\n")
    return _from_headline(headline, body) or _from_body(body) or PhaseReading("unknown")


def _brand_from_sender(sender: str) -> str:
    """Best-effort brand from a sender like 'BOSS <news@hugoboss.com>'."""
    name = sender.split("<")[0].strip().strip('"')
    if name:
        return name
    match = re.search(r"@([\w.-]+)", sender)
    if match:
        return match.group(1).split(".")[0]
    return sender.strip()


def _first_link(body_html: str) -> str:
    if not body_html:
        return ""
    anchor = BeautifulSoup(body_html, "html.parser").find("a", href=True)
    return anchor["href"] if anchor else ""


def parse_newsletter(sender: str, subject: str, body_html: str) -> SaleEvent | None:
    """Extract a SaleEvent from a newsletter email, or None if it is not a sale."""
    text = BeautifulSoup(body_html or "", "html.parser").get_text(" ", strip=True)
    hay = f"{subject} {text}"
    low = hay.lower()

    discounts = [int(m) for m in _DISCOUNT_RE.findall(hay) if 0 < int(m) <= 90]
    max_discount = float(max(discounts)) if discounts else 0.0

    if max_discount == 0.0 and not any(word in low for word in _SALE_WORDS):
        return None

    categories = tuple(
        cat for cat, kws in _CATEGORY_KEYWORDS.items() if any(k in low for k in kws)
    )
    phase = sale_phase(subject, body_html)
    return SaleEvent(
        brand=_brand_from_sender(sender),
        headline=subject.strip(),
        max_discount_pct=max_discount,
        categories=categories,
        url=_first_link(body_html),
        source=sender,
        phase=phase.phase,
        phase_evidence=phase.evidence,
    )


def event_band(event: SaleEvent, config: dict) -> str:
    """Digest band for a sale event: 'must-look' / 'good' / 'skip'.

    Rejects below-tier brands, then ranks by discount depth.
    """
    tier = brand_tier(event.brand, config.get("brands", {}))
    min_tier = config.get("filters", {}).get("min_brand_tier", "any")
    if min_tier == "basket" and tier == "worse":
        return "skip"
    if min_tier == "better" and tier != "better":
        return "skip"

    if event.max_discount_pct >= 50:
        return "must-look"
    if event.max_discount_pct >= 30:
        return "good"
    return "skip"
