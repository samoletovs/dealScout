"""Prior-price reader — the 30-day low a shop prints beside a reduced price.

Since 28 May 2022 every announced price reduction in the EU must state the "prior price":
the lowest price the trader applied in the 30 days before the reduction (Art. 6a of
Directive 98/6/EC, added by the Omnibus Directive; *Aldi Süd*, C-330/23). In Latvia, goods
on sale for less than 30 days use the last 7 (Cabinet Regulation No. 178, point 14.1).
That printed number, **L**, is the one discount benchmark a shop is legally bound to, so
it is worth more than the struck-through "was" price beside it (docs/market/01 §8).

This module finds it in a page's visible text and nothing else. The rules:

* **Only an explicit window sets L.** A label must name the lowest price *and* the period
  ("Zemākā cena pēdējo 30 dienu laikā", "Lowest price in the last 30 days"). "Prior price",
  "RRP" or "was" names no period, so it is not L.
* **Other benchmarks are recorded as what they are.** A median price (Zalando) or a lowest
  historical price (COS) is stored with its own benchmark and never read as L.
* **The amount must sit with its label.** Either straight after it, or after its colon, or
  just before it in brackets. A label that ends a sentence, with an unrelated "free
  delivery over €50" in the next block, reads as nothing.
* **Scripts are not the page.** A translation table in JavaScript holds the same words,
  with numbers nearby, and is never read. Nor is the page title in the browser tab.
* **A low belongs to the price it was printed beside.** It counts only when it follows one
  of the product's own prices in the same price block: within 300 characters, with at most
  two lines that print other amounts between them (a line of words alone, such as a VAT
  note, does not count). Nothing may come between them except the product's own amounts
  or amounts on the price's own line. Its own amounts are its prices, its was prices and
  the saving. A was price is one the caller read, or an amount printed inside an element
  the page strikes through or marks as old, above the price: an empty "old-price" span or
  a struck "Sold out" does not make the next amount a was price.
  ``PriorPrice.for_price`` records which price it was: the nearest one the page does not
  mark as a was price, so a struck amount that another size happens to sell at never takes
  the low. A size priced on its own is only ever measured against a low printed beside its
  price.
* **Only the first price box that prints a price is this product's.** A product page leads
  with its own price box. A related product at the same price further down cannot lend
  this one its low when a link to its own page comes before its price, or when it is
  printed outside the low's price block. A price printed twice within one box (Shopify's
  Dawn theme prints a hidden regular price before the sale price) is still one box. Three
  blind spots remain. Two can still lend another product's low: a same-priced product
  printed *above* the price box, and a product inside the price block whose every amount
  could be the box's own (this price with no link before it, or only struck amounts above
  this price). A link between two printings of the price (a sticky bar above the box, an
  add-to-cart button before a "Total" line) makes the box's low unreadable, which costs a
  reading but never invents one.
* **Two lows claiming the same price is no answer.** The page is ambiguous, so it reads as
  nothing.

Pure: no network, no clock, no state.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from html import unescape

from ..models import LOWEST_PRIOR, PriorPrice, Product
from .htmlproduct import _money

#: Other prior-price benchmarks a shop may print. Stored as such, never read as L.
MEDIAN = "median"
LOWEST_HISTORICAL = "lowest-historical"

_DAYS = r"(?P<days>30|7)"
# Connector words between a label's head and its window ("in the last", "z ostatnich"):
# letters only, so no number or price can hide inside them.
_LINK = r"(?:\s+[^\W\d_]+){0,4}?"
# "… before the discount", which many labels end with, in each label language.
_BEFORE = (
    r"(?:\s+(?:before|vor|pirms|przed|antes|avant|prima|voor|iki|prie[sš]|enne|f[oö]re|f[oø]r"
    r"|ennen)(?:\s+[^\W\d_]+){1,3})?"
)


def _forward(head: str, unit: str) -> str:
    """'<lowest price> … <30> <days>', the order most languages use."""
    return rf"\b(?:{head}){_LINK}\s+{_DAYS}\s*-?\s*(?:{unit})"


# The legal label in every language a tracked shop writes, plus the ones the research
# found in use (docs/market/01 §8). Diacritics are optional throughout, because some
# shops serve pages without them.
_LEGAL = (
    # en — "Lowest price in the last 30 days", PrestaShop's "within 30 days before promotion"
    _forward(r"lowest\s+(?:total\s+)?price", r"days?\b"),
    rf"\b{_DAYS}\s*-?\s*day\s+(?:lowest\s+price|low(?:est)?)\b",
    # lv — "Zemākā cena pēdējo 30 dienu laikā", Decathlon's "Zemākā cena 30 dienu laikā"
    _forward(r"zem[aā]k[aā]\s+(?:[^\W\d_]+\s+)?cena", r"dien[^\W\d_]*(?:\s+laik[aā])?"),
    rf"\bp[eē]d[eē]j[^\W\d_]*\s+{_DAYS}\s+dien[^\W\d_]*(?:\s+laik[aā])?\s+zem[aā]k[aā]\s+cena",
    # lt — "Mažiausia kaina per pastaruosius 30 dienų"
    _forward(r"ma[zž]iausia\s+(?:[^\W\d_]+\s+)?kaina", r"dien[^\W\d_]*|d\."),
    rf"\bpaskutini[^\W\d_]*\s+{_DAYS}\s+dien[^\W\d_]*\s+ma[zž]iausia\s+kaina",
    # et — "Viimase 30 päeva madalaim hind", "Madalaim hind viimase 30 päeva jooksul"
    _forward(r"madalaim\s+hind", r"p[aä]eva[^\W\d_]*(?:\s+jooksul)?"),
    rf"\bviimase\s+{_DAYS}\s+p[aä]eva\s+madalaim\s+hind",
    # de — "Der niedrigste Preis der letzten 30 Tage", "Niedrigster Gesamtpreis …"
    _forward(
        r"(?:niedrigste|g[uü]nstigste)[^\W\d_]*\s+(?:[^\W\d_]+\s+)?[^\W\d_]*preis|tiefstpreis",
        r"tage[^\W\d_]*",
    ),
    rf"\b{_DAYS}\s*-?\s*tage\s*-?\s*(?:tiefst|best)preis",
    # fr — "Le prix le plus bas des 30 derniers jours"
    _forward(r"prix\s+le\s+plus\s+bas", r"(?:derniers\s+)?jours"),
    # it — "Il prezzo più basso degli ultimi 30 giorni"
    _forward(r"prezzo\s+(?:pi[uù]\s+basso|minimo)", r"giorni"),
    # es — "El precio más bajo de los últimos 30 días"
    _forward(r"precio\s+(?:m[aá]s\s+bajo|m[ií]nimo)", r"d[ií]as"),
    # pl — "Najniższa cena w ciągu ostatnich 30 dni", "… z 30 dni przed obniżką"
    _forward(r"najni[zż]sza\s+cena", r"dni"),
    # sv — "Det lägsta priset under de senaste 30 dagarna"
    _forward(r"l[aä]gsta\s+pris[^\W\d_]*", r"dag[^\W\d_]*"),
    # nl — "Laagste prijs in de afgelopen 30 dagen" (voetbalshop.nl)
    _forward(r"laagste\s+prijs", r"dagen"),
    # da — "Laveste pris de seneste 30 dage"
    _forward(r"laveste\s+pris", r"dage[^\W\d_]*"),
    # pt — "Preço mais baixo dos últimos 30 dias"
    _forward(r"pre[cç]o\s+mais\s+baixo", r"dias"),
    # fi — "Alin hinta viimeisen 30 päivän aikana"
    _forward(r"alin\s+hinta", r"p[aä]iv[^\W\d_]*(?:\s+aikana)?"),
)

_WINDOW = r"(?:(?:\s+[^\W\d_]+){0,4}?\s+(?P<days>\d{1,3})\s*-?\s*[^\W\d_]+)?"
_OTHER = (
    (
        MEDIAN,
        r"\b(?:(?:medi[aā]n|m[eé]dian)[^\W\d_]*\s+(?:[^\W\d_]+\s+){0,2}?"
        r"(?:price|preis|ceny|cena|prix|precio|prezzo|prijs|pris|kaina|hind)"
        r"|(?:prix|precio|prezzo|cena|price)\s+m[eé]dian[^\W\d_]*)\b" + _WINDOW,
    ),
    (
        LOWEST_HISTORICAL,
        r"\b(?:lowest\s+historical\s+price|historical(?:ly)?\s+lowest\s+price"
        r"|lowest\s+price\s+ever|all[\s-]time\s+low"
        r"|historisch[^\W\d_]*\s+(?:tiefst|niedrigst)[^\W\d_]*\s*preis)\b",
    ),
)

_CURRENCY = r"(?:€|eur\b|euro\b|zł|pln\b|kr\b|sek\b|dkk\b|nok\b|£|gbp\b|\$|usd\b)"
_NUMBER = r"\d{1,3}(?:[ .,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
# A price says so: a currency on either side, or exactly two decimals. A bare "38" is a
# size, and "-30%" is a discount, not a price.
_AMOUNT = (
    rf"(?:{_CURRENCY}\s?(?P<a>{_NUMBER})|(?P<b>{_NUMBER})\s?{_CURRENCY}|(?P<c>\d+[.,]\d{{2}}))"
    r"(?!\s*%)(?![\d])"
)
_TAIL = r"(?:[^\S\n]+[^\W\d_]+){0,5}?"  # "… before the discount", on the label's own line

_LEGAL_RE = tuple(re.compile(p + _BEFORE, re.IGNORECASE) for p in _LEGAL)
_OTHER_RE = tuple((benchmark, re.compile(p, re.IGNORECASE)) for benchmark, p in _OTHER)
_AFTER_COLON = re.compile(rf"{_TAIL}[^\S\n]*[:=][^\S\n]*\n?[^\S\n]*{_AMOUNT}", re.IGNORECASE)
_AFTER_INLINE = re.compile(rf"[^\S\n]*[-–—]?[^\S\n]*{_AMOUNT}", re.IGNORECASE)
_BEFORE_BRACKET = re.compile(rf"{_AMOUNT}[^\S\n]*\([^\S\n]*$", re.IGNORECASE)

_HIDDEN = re.compile(
    r"<(script|style|template|noscript|title)\b.*?</\1\s*>", re.IGNORECASE | re.DOTALL
)
_BLOCK = re.compile(
    r"<\s*(?:br|/?(?:p|div|li|ul|ol|tr|table|section|article|h[1-6]|dl|dt|dd|header|footer|form))\b[^>]*>",
    re.IGNORECASE,
)
_TAG = re.compile(r"<[^>]+>")

_AMOUNT_RE = re.compile(_AMOUNT, re.IGNORECASE)

# How a page marks a "was" price: struck through, or a class or id that says so. These are
# the tile reader's old-price classes, the product-page reader's RRP markers, the German
# "UVP", the list, compare-at and original prices of Shopware and Shopify themes, and the
# "line-through" utility class (Tailwind; Shopware 5's "price--line-through"). Bare
# "compare" is left out: Magento's "Add to Compare" link is "tocompare". So is Magento 1's
# "regular-price". It is the current price when nothing is reduced, and reading it as a
# "was" would let a neighbour's price pass as this product's own.
_OPEN_TAG = re.compile(r"<(?P<name>[a-z][\w-]*)\b(?P<attrs>[^>]*)>", re.IGNORECASE)
_CLASS_OR_ID = re.compile(r"\b(?:class|id)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))", re.IGNORECASE)
_STRUCK_TAGS = frozenset({"s", "del", "strike"})
_WAS_TOKENS = frozenset({"old", "was"})
_WAS_MARKERS = (
    "old-price", "oldprice", "price-old", "price--old", "was-price", "wasprice", "price-was",
    "price--was", "ticketprice", "rrp", "uvp", "list-price", "listprice", "compare-at",
    "compare_at", "compareat", "price--compare", "compare-price", "compareprice",
    "original-price", "originalprice", "line-through",
)
# The reader's own marks: private-use characters, which no page prints. A link mark is set
# where a link starts, since another product's tile links to its own page. A "was" element's
# content is marked at both ends, so only the amounts it prints itself count as its own.
_WAS_OPEN = "\ue000"
_WAS_CLOSE = "\ue002"
_LINK_MARK = "\ue001"
_UNMARK = str.maketrans({_WAS_OPEN: " ", _WAS_CLOSE: " ", _LINK_MARK: " "})
_WAS_MARKS = re.compile(f"[{_WAS_OPEN}{_WAS_CLOSE}]")
_HREF = re.compile(r"\bhref\s*=", re.IGNORECASE)
# "with-list-price" (Shopware) sits on the current price and says it has a list price.
_MODIFIER = re.compile(r"(?:^|[^a-z0-9])(?:with|has)[-_]?$")
_ELEMENT_REACH = 1500  # characters of markup a "was" element may hold; a longer one wraps more

# A low ten times the price, or a tenth of it, is a misread, not a markdown.
_PLAUSIBLE = (0.1, 10.0)
_CENT = 0.005  # prices are money: compare them at cent resolution
_AMOUNT_LINES = 2  # lines that print other amounts, allowed between a price and its low
_REACH = 300  # characters: a price block, not a page


def visible_text(html: str) -> str:
    """The page as a reader sees it: no scripts or styles, one line per block element."""
    text = _HIDDEN.sub(" ", html)
    text = _BLOCK.sub("\n", text)
    text = unescape(_TAG.sub(" ", text)).replace("\xa0", " ").replace("\u202f", " ")
    text = re.sub(r"[^\S\n]+", " ", text)
    return re.sub(r"[^\S\n]*\n\s*", "\n", text).strip()


def _names_was(token: str) -> bool:
    """Whether a class or id token names a "was" price.

    A marker counts where a part of the name starts: at the token's start, after a
    separator, or at a capital ("lblTicketPrice"). Inside a word it is another name:
    "bold-price" is no old price, and "wishlist-price" no list price. After "with" or "has"
    it describes the current price, which comes with a was price ("with-list-price").
    """
    lower = token.lower()
    if lower in _WAS_TOKENS:
        return True
    for marker in _WAS_MARKERS:
        at = lower.find(marker)
        while at >= 0:
            starts = at == 0 or not lower[at - 1].isalnum() or (at < len(token) and token[at].isupper())
            if starts and not _MODIFIER.search(lower[:at]):
                return True
            at = lower.find(marker, at + 1)
    return False


def _marks_was(tag: re.Match[str]) -> bool:
    """Whether this opening tag starts an element that prints a "was" price."""
    if tag.group("name").lower() in _STRUCK_TAGS:
        return True
    return any(
        _names_was(token)
        for found in _CLASS_OR_ID.finditer(tag.group("attrs"))
        for token in (found.group(1) or found.group(2) or found.group(3) or "").split()
    )


@lru_cache(maxsize=64)
def _tags_named(name: str) -> re.Pattern[str]:
    return re.compile(rf"<(/?){re.escape(name)}\b[^>]*>", re.IGNORECASE)


def _element_end(html: str, name: str, start: int) -> int | None:
    """Where the element whose opening tag ends at ``start`` closes, or None if not nearby.

    Nested elements of the same name are counted, so Magento's ``<span class="old-price">``
    ends after the spans inside it that hold its amount, not at the first ``</span>``.
    """
    depth = 1
    for tag in _tags_named(name).finditer(html, start, min(len(html), start + _ELEMENT_REACH)):
        if tag.group(1):
            depth -= 1
            if not depth:
                return tag.start()
        elif not tag.group(0).endswith("/>"):
            depth += 1
    return None


def _with_marks(html: str) -> str:
    """``html`` with the reader's marks: at each link, and around each "was" element's content."""
    marks: list[tuple[int, bool, str]] = []
    for tag in _OPEN_TAG.finditer(html):
        name = tag.group("name").lower()
        if name == "a" and _HREF.search(tag.group("attrs")):
            marks.append((tag.end(), False, _LINK_MARK))
        elif _marks_was(tag) and (end := _element_end(html, name, tag.end())) is not None:
            marks.append((tag.end(), False, _WAS_OPEN))
            marks.append((end, True, _WAS_CLOSE))
    # In page order; where an empty element opens and closes at once, the opening comes first.
    marks.sort(key=lambda mark: mark[:2])
    parts: list[str] = []
    last = 0
    for at, _, mark in marks:
        parts += (html[last:at], mark)
        last = at
    parts.append(html[last:])
    return "".join(parts)


def _was_printed(marked: str, starts: list[int]) -> set[int]:
    """The amounts (by start) printed inside a "was" element.

    Where on the page, not which value: a neighbour's sell price can equal some other
    product's struck-through price, and must not pass as a "was" price because of it. And
    inside the element, not beside it: an empty "old-price" span, a struck "Sold out" or an
    "RRP" caption prints no price, so the amount after it is not one.
    """
    spans: list[tuple[int, int]] = []
    depth = opened = 0
    for mark in _WAS_MARKS.finditer(marked):
        if mark.group() == _WAS_OPEN:
            opened = opened if depth else mark.end()
            depth += 1
        elif depth:
            depth -= 1
            if not depth:
                spans.append((opened, mark.start()))
    begins = [begin for begin, _ in spans]
    inside: set[int] = set()
    for start in starts:
        index = bisect_right(begins, start) - 1
        if index >= 0 and start < spans[index][1]:
            inside.add(start)
    return inside


def _amount(match: re.Match[str]) -> float | None:
    raw = match.group("a") or match.group("b") or match.group("c")
    return _money(raw) if raw else None


@dataclass(frozen=True)
class _Label:
    """One printed low: what it says, and where it and its amount sit in the text."""

    benchmark: str
    days: int
    text: str
    value: float
    start: int  # the label and its amount, taken as one region
    end: int
    amount: tuple[int, int]


def _number_span(match: re.Match[str], offset: int) -> tuple[int, int]:
    group = next(g for g in ("a", "b", "c") if match.group(g))
    start, end = match.span(group)
    return offset + start, offset + end


def _beside(text: str, label: re.Match[str]) -> tuple[float, tuple[int, int]] | None:
    """The amount printed with this label, and where it sits, or None."""
    rest = text[label.end():]
    for form in (_AFTER_COLON, _AFTER_INLINE):
        found = form.match(rest)
        if found and (value := _amount(found)):
            return value, _number_span(found, label.end())
    offset = max(0, label.start() - 40)
    before = _BEFORE_BRACKET.search(text[offset:label.start()])
    if before and (value := _amount(before)):
        return value, _number_span(before, offset)
    return None


def _labels(text: str) -> list[_Label]:
    """Every printed low on the page with its amount, in page order, one per amount."""
    found: dict[tuple[int, int], _Label] = {}
    readers = [(LOWEST_PRIOR, pattern) for pattern in _LEGAL_RE] + list(_OTHER_RE)
    for benchmark, pattern in readers:
        for label in pattern.finditer(text):
            beside = _beside(text, label)
            if beside is None:
                continue
            value, amount = beside
            days = label.groupdict().get("days")
            found.setdefault(
                amount,
                _Label(
                    benchmark,
                    int(days or 0),
                    _clean(label.group(0)),
                    value,
                    min(label.start(), amount[0]),
                    max(label.end(), amount[1]),
                    amount,
                ),
            )
    return sorted(found.values(), key=lambda label: label.start)


def _block_top(text: str, position: int, starts: list[int]) -> int:
    """Where the price block holding ``position`` can begin, counting upwards.

    It takes ``position``'s own line and the lines above it, up to the one that is
    ``_AMOUNT_LINES + 1`` lines up among those printing an amount (``starts``, sorted).
    That is the price's own line plus at most ``_AMOUNT_LINES`` between it and the low.
    Lines of words alone, like "inkl. MwSt. zzgl. Versandkosten", are passed over.
    """
    start = text.rfind("\n", 0, position) + 1
    counted = 0
    while start > 0 and start > position - _REACH and counted <= _AMOUNT_LINES:
        above = text.rfind("\n", 0, start - 1) + 1
        index = bisect_left(starts, above)
        if index < len(starts) and starts[index] < start:
            counted += 1
        start = above
    return start


def _near(value: float, amounts: Iterable[float]) -> bool:
    return any(abs(value - other) < _CENT for other in amounts)


def _linked_between(links: list[int], start: int, end: int) -> bool:
    index = bisect_right(links, start)
    return index < len(links) and links[index] < end


def _anchor(
    text: str,
    label: _Label,
    floor: int,
    prices: list[tuple[int, int, float]],
    sells: tuple[float, ...],
    own: set[float],
    was_at: set[int],
    links: list[int],
) -> float | None:
    """The product price this label was printed beside, or None.

    The nearest of the product's own prices above the label, in the same price block, with
    nothing between them but the product's own amounts or amounts on the price's own line
    (the price box: its was price, its saving). It must be in the first price box that
    prints that price: an earlier one outside this block, or before a link, means this is
    a related product that happens to cost the same.
    """
    top = max(floor, _block_top(text, label.start, [p[0] for p in prices]), label.start - _REACH)
    block = [p for p in prices if top <= p[0] and p[1] <= label.start]
    # The price the box sells at, never its struck "was", which may equal another size's own
    # price: with only a "was" above the label, whose low it is cannot be told.
    ours = [
        index
        for index, (at, _, value) in enumerate(block)
        if _near(value, sells) and at not in was_at
    ]
    if not ours:
        return None
    index = ours[-1]
    start, end, value = block[index]
    first = next(at for at, _, other in prices if _near(value, [other]))
    if first < start and (first < top or _linked_between(links, first, start)):
        return None
    # The was prices this block prints, and the saving each makes, are its own too. A was
    # price is above the price it was struck beside; a lower struck amount is not this one's.
    was = {at: amount for at, _, amount in block if at in was_at and amount > value + _CENT}
    mine = own | set(was.values()) | {w - value for w in was.values()}
    line_end = text.find("\n", end)
    line_end = len(text) if line_end < 0 else line_end
    foreign = [
        p for p in block[index + 1:]
        if p[0] > line_end and p[0] not in was and not _near(p[2], mine)
    ]
    return None if foreign else value


def _positive(values: Iterable[float | None] | float | None) -> tuple[float, ...]:
    if values is None:
        return ()
    if isinstance(values, (int, float)):
        values = (values,)
    return tuple(float(v) for v in values if v is not None and float(v) > 0)


def read_prior_price(
    html: str,
    prices: Iterable[float | None] | float | None,
    was: Iterable[float | None] = (),
) -> PriorPrice | None:
    """The prior price this page prints beside one of the product's own ``prices``, or None.

    ``prices`` are the prices the caller read for this product, its sizes' own included;
    ``was`` are the "was" prices it read. An amount the page prints inside an element it
    strikes through or marks as old counts too, where it is printed and when it is above
    the price. A low counts only when it follows one of
    ``prices`` in the same price block (see the module notes), and the result's
    ``for_price`` is the price it followed. A low the reader cannot tie to this product is
    not this product's, so the answer is None rather than a guess.
    """
    sells = _positive(prices)
    if not sells:
        return None
    page = _HIDDEN.sub(" ", html)
    if not _labels(visible_text(page)):
        return None
    # Read again with each link and each "was" element's content marked, so the price box's
    # own was prices are known by where they are printed. Each mark becomes a space, so
    # positions agree in both texts.
    marked = visible_text(_with_marks(page))
    text = marked.translate(_UNMARK)
    labels = _labels(text)
    claimed = [label.amount for label in labels]
    amounts = [
        (match.start(), match.end(), value)
        for match in _AMOUNT_RE.finditer(text)
        if (value := _amount(match)) is not None
        and not any(match.start() < end and start < match.end() for start, end in claimed)
    ]
    struck = _positive(was)
    own = set(sells) | set(struck) | {w - p for w in struck for p in sells if w > p}
    # A caller reading ld+json rarely knows W, but the page marks it where it prints it.
    was_at = _was_printed(marked, [start for start, _, _ in amounts])
    links = [mark.start() for mark in re.finditer(_LINK_MARK, marked)]
    tied: list[tuple[_Label, float]] = []
    floor = 0
    for label in labels:
        price = _anchor(text, label, floor, amounts, sells, own, was_at, links)
        if price is not None:
            tied.append((label, price))
        floor = max(floor, label.end)
    for legal in (True, False):
        group = [(label, price) for label, price in tied if (label.benchmark == LOWEST_PRIOR) == legal]
        if not group:
            continue
        if len({round(label.value, 2) for label, _ in group}) > 1:
            return None
        label, price = group[0]
        return _checked(PriorPrice(label.value, label.benchmark, label.days, label.text, price))
    return None


def read_for(
    html: str,
    *products: Product,
    prices: Iterable[float | None] = (),
    was: Iterable[float | None] = (),
) -> PriorPrice | None:
    """The low ``html`` prints beside any of these products' own prices, sizes included.

    ``prices`` and ``was`` add amounts the caller read from the page in some other way, such
    as the per-size prices and RRPs of its size table.
    """
    sells = [
        *prices,
        *(p for product in products for p in (product.price, *(o.price for o in product.size_offers))),
    ]
    struck = [
        *was,
        *(
            w
            for product in products
            for w in (product.reference_price, *(o.reference_price for o in product.size_offers))
        ),
    ]
    return read_prior_price(html, sells, struck)


def _checked(prior: PriorPrice) -> PriorPrice | None:
    if prior.price <= 0:
        return None
    if prior.for_price:
        low, high = _PLAUSIBLE
        if not low * prior.for_price <= prior.price <= high * prior.for_price:
            return None
    return prior


def _clean(label: str) -> str:
    return re.sub(r"\s+", " ", label).strip()
