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
  with numbers nearby, and is never read.
* **A low belongs to the price it was printed beside** (``PriorPrice.for_price``). When a
  page carries several and they disagree, the one beside the product's price wins. If
  that price is nowhere to be seen, the answer is unknown.

Pure: no network, no clock, no state.
"""

from __future__ import annotations

import re
from html import unescape

from ..models import LOWEST_PRIOR, PriorPrice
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

_HIDDEN = re.compile(r"<(script|style|template|noscript)\b.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_BLOCK = re.compile(
    r"<\s*(?:br|/?(?:p|div|li|ul|ol|tr|table|section|article|h[1-6]|dl|dt|dd|header|footer|form))\b[^>]*>",
    re.IGNORECASE,
)
_TAG = re.compile(r"<[^>]+>")

# A low ten times the price, or a tenth of it, is a misread, not a markdown.
_PLAUSIBLE = (0.1, 10.0)


def visible_text(html: str) -> str:
    """The page as a reader sees it: no scripts or styles, one line per block element."""
    text = _HIDDEN.sub(" ", html)
    text = _BLOCK.sub("\n", text)
    text = unescape(_TAG.sub(" ", text)).replace("\xa0", " ").replace("\u202f", " ")
    text = re.sub(r"[^\S\n]+", " ", text)
    return re.sub(r"[^\S\n]*\n\s*", "\n", text).strip()


def _amount(match: re.Match[str]) -> float | None:
    raw = match.group("a") or match.group("b") or match.group("c")
    return _money(raw) if raw else None


def _beside(text: str, label: re.Match[str]) -> tuple[float, int] | None:
    """The amount printed with this label, and where it sits, or None."""
    rest = text[label.end():]
    for form in (_AFTER_COLON, _AFTER_INLINE):
        found = form.match(rest)
        if found and (value := _amount(found)):
            return value, label.end() + found.start()
    before = _BEFORE_BRACKET.search(text[max(0, label.start() - 40):label.start()])
    if before and (value := _amount(before)):
        return value, label.start()
    return None


def _nearest(found: list[tuple[float, int, re.Match[str]]], text: str, for_price: float | None):
    """The one reading to trust among several, or None when they disagree beyond help."""
    if len({round(value, 2) for value, _, _ in found}) == 1:
        return found[0]
    if for_price is None:
        return None
    anchors = [
        m.start()
        for m in re.finditer(_AMOUNT, text, re.IGNORECASE)
        if (value := _amount(m)) is not None and abs(value - for_price) < 0.005
    ]
    if not anchors:
        return None
    return min(found, key=lambda item: min(abs(item[1] - a) for a in anchors))


def read_prior_price(html: str, for_price: float | None = None) -> PriorPrice | None:
    """The prior price this page prints for the price ``for_price``, or None.

    ``for_price`` is the price the caller read on the same page. It is kept on the result,
    because a low speaks only about the price it was printed beside: a size priced on its
    own is a different price, and is not measured against it. It also settles which low
    is meant on a page that prints several, and bounds a misread.
    """
    text = visible_text(html)
    if not text:
        return None
    legal: list[tuple[float, int, re.Match[str]]] = []
    for pattern in _LEGAL_RE:
        for label in pattern.finditer(text):
            beside = _beside(text, label)
            if beside:
                legal.append((beside[0], beside[1], label))
    if legal:
        chosen = _nearest(legal, text, for_price)
        if chosen is None:
            return None
        value, _, label = chosen
        return _checked(
            PriorPrice(value, LOWEST_PRIOR, int(label.group("days")), _clean(label.group(0)), for_price)
        )
    for benchmark, pattern in _OTHER_RE:
        for label in pattern.finditer(text):
            beside = _beside(text, label)
            if beside:
                days = label.groupdict().get("days")
                return _checked(
                    PriorPrice(beside[0], benchmark, int(days or 0), _clean(label.group(0)), for_price)
                )
    return None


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
