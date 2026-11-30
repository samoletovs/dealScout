"""Reading sizes, prices and dates out of plain language — or declining to.

The rule throughout: **unknown stays unknown**. A fragment that does not clearly state a size,
a price or a date is never coerced into one; the caller leaves it in the item text, where the
person can see it, rather than saving a guess they never made.
"""

from __future__ import annotations

import re
from datetime import date

from .text import fold

# ── sizes ──────────────────────────────────────────────────────────
MAX_SIZE_CHARS = 16
_SIZE_CHARS = re.compile(r"^[0-9a-z][0-9a-z.,/⅓⅔½¼¾ '\"+-]*$", re.IGNORECASE)
_LETTER_SIZE = re.compile(r"^(?:\d?x{0,4}[sl]|m)(?:[-/](?:\d?x{0,4}[sl]|m))?$")
# Cyrillic letters that look like the Latin size letters people mean.
_LOOKALIKE = str.maketrans({"м": "m", "М": "M", "х": "x", "Х": "X", "ѕ": "s", "Ѕ": "S"})
_SIZE_SYSTEMS = {"eu", "uk", "us", "it", "fr", "de", "int", "w", "l"}
# A decimal comma carries one digit (37,5). "42,43" is two sizes written as a list.
_STRAY_COMMA = re.compile(r"(?<!\d),|,(?!\d(?!\d))")
_LEADING_NUMBER = re.compile(r"(?:(?:eu|uk|us|it|fr|w) ?)?(\d{1,3})(?![\dx])")
# Neighbouring sizes sit within this many units (42/43, 50/52, 128/134); a size and a price don't.
NEIGHBOURING_SIZES = 6


def _size_token(token: str) -> bool:
    """One word of a size: a number (with at most a few letters), a letter size or a system."""
    word = token.casefold()
    if word in _SIZE_SYSTEMS or not word.strip("/-") or _LETTER_SIZE.fullmatch(word):
        return True
    if any(ch.isdigit() or ch in "⅓⅔½¼¾" for ch in word):
        return sum(ch.isalpha() for ch in word) <= 3
    return False


def clean_size(value: str) -> str | None:
    """A size as typed (``42``, ``EU50``, ``M-L``, ``37⅓``, ``W32 L34``), or None if it isn't one."""
    text = " ".join(str(value or "").translate(_LOOKALIKE).split()).strip(" .,:;=")
    if not text or len(text) > MAX_SIZE_CHARS or not _SIZE_CHARS.match(text):
        return None
    compact = text.replace(" ", "").casefold()
    if _LETTER_SIZE.fullmatch(compact):
        return text.upper()
    if not any(ch.isdigit() or ch in "⅓⅔½¼¾" for ch in text):
        return None
    # "42, jacket 50" is two sizes or a sentence, never one size: a comma may only be a
    # decimal comma (37,5), and every word must look like part of a size.
    if _STRAY_COMMA.search(text) or not all(_size_token(word) for word in text.split()):
        return None
    return text


def _size_kind(size: str) -> int | str | None:
    """'letters' for M or 3XL, the leading number for 42, EU 50 or W32 L34, else None."""
    folded = size.casefold()
    if _LETTER_SIZE.fullmatch(folded.replace(" ", "")):
        return "letters"
    number = _LEADING_NUMBER.match(folded)
    return int(number.group(1)) if number else None


def alternative_sizes(first: str, second: str) -> bool:
    """Whether two sizes read as a choice between them ("M or L", "50, 52").

    Both must be sizes of the same kind: two letter sizes, or two numbers close enough to be
    neighbouring sizes. "42, 80" is a size and a price; "42, 2 pairs" is a size and a count.
    """
    a, b = clean_size(first), clean_size(second)
    if a is None or b is None:
        return False
    kind_a, kind_b = _size_kind(a), _size_kind(b)
    if isinstance(kind_a, int) and isinstance(kind_b, int):
        return abs(kind_a - kind_b) <= NEIGHBOURING_SIZES
    return kind_a == kind_b == "letters"


# ── prices ─────────────────────────────────────────────────────────
MAX_PRICE = 100_000.0
_NUMBER = r"(\d{1,6}(?:[.,]\d{1,2})?)"
# A number with a currency on either side: €80, 80 €, 80eur, 80 euro, 80 евро.
_CURRENCY_LEAD = re.compile(r"(?:€|eur\b|euro\b)\s*" + _NUMBER)
_CURRENCY_TAIL = re.compile(_NUMBER + r"\s*(?:€|eur\b|euro\b|eiro\b|евро\b|евр\b)")
_BARE = re.compile(r"^\s*(?:€\s*)?" + _NUMBER + r"\s*(?:€|eur|euro|eiro|евро)?\s*$")


def _amount(text: str) -> float | None:
    try:
        value = float(text.replace(",", "."))
    except ValueError:
        return None
    if value <= 0 or value > MAX_PRICE:
        return None
    return round(value, 2)


def price_with_currency(folded: str) -> tuple[float, int, int] | None:
    """The first amount that names its currency, as (value, start, end) in folded text."""
    found = [m for m in (_CURRENCY_LEAD.search(folded), _CURRENCY_TAIL.search(folded)) if m]
    if not found:
        return None
    match = min(found, key=lambda m: m.start())
    value = _amount(match.group(1))
    return (value, match.start(), match.end()) if value is not None else None


def parse_price(text: str) -> float | None:
    """A price given on its own (a positional ``/needs`` field): '80', '€80', '79.90 eur'."""
    match = _BARE.match(fold(text))
    return _amount(match.group(1)) if match else None


# ── dates ──────────────────────────────────────────────────────────
# Stems are folded (no diacritics; Russian й→и). Order matters only for readability.
_MONTHS: tuple[tuple[str, int], ...] = (
    (r"jan(?:uary)?|janv\w*|январ\w*|янв", 1),
    (r"feb(?:ruary)?|febr\w*|феврал\w*|фев", 2),
    (r"mar(?:ch)?|mart\w*|март\w*|мар", 3),
    (r"apr(?:il)?|april\w*|апрел\w*|апр", 4),
    (r"may|maij\w*|ма[яи]", 5),
    (r"june?|junij\w*|июн\w*", 6),
    (r"july?|julij\w*|июл\w*", 7),
    (r"aug(?:ust)?|august\w*|август\w*|авг", 8),
    (r"sep(?:t(?:ember)?)?|septembr\w*|сентябр\w*|сен", 9),
    (r"oct(?:ober)?|okt\w*|октябр\w*|окт", 10),
    (r"nov(?:ember)?|novembr\w*|ноябр\w*|ноя", 11),
    (r"dec(?:ember)?|decembr\w*|декабр\w*|дек", 12),
)
_MONTH_ALT = "|".join(f"(?:{stem})" for stem, _ in _MONTHS)
_MONTH_RES = [(re.compile(rf"^(?:{stem})$"), number) for stem, number in _MONTHS]

_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")
# dd.mm.yyyy, dd/mm/yy …: a stated year makes it unmistakably a date.
_NUMERIC_YEAR = re.compile(r"(\d{1,2})[./](\d{1,2})[./](\d{4}|\d{2})(?![\d])\.?")
# "15.12." — the Latvian way to write a date without a year. The trailing dot is the signal.
_NUMERIC_DOT = re.compile(r"(\d{1,2})\.(\d{1,2})\.(?=\s|,|;|$)")
# "15.12" or "15/12": only a date after an explicit deadline word, because on its own it may
# just as well be a size ("10.5") or a price.
_NUMERIC_BARE = re.compile(r"(\d{1,2})[./](\d{1,2})(?![\d.,/])")
_DAY_MONTH = re.compile(
    rf"(\d{{1,2}})(?:st|nd|rd|th|\.|-?го)?\s+({_MONTH_ALT})(?!\w)\.?(?:\s+(\d{{4}}))?"
)
_MONTH_DAY = re.compile(
    rf"({_MONTH_ALT})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?!\d)(?:,?\s+(\d{{4}}))?"
)


def _month(word: str) -> int | None:
    for pattern, number in _MONTH_RES:
        if pattern.match(word):
            return number
    return None


def _make(year: int | None, month: int | None, day: int, today: date) -> date | None:
    """A real calendar date; a missing year means the next time that day comes round."""
    if month is None:
        return None
    if year is not None and year < 100:
        year += 2000
    candidates = [year] if year is not None else [today.year, today.year + 1]
    for candidate in candidates:
        try:
            value = date(candidate, month, day)
        except ValueError:
            continue
        if year is not None or value >= today:
            return value
    return None


def _read(match: re.Match[str], kind: str, today: date) -> date | None:
    groups = match.groups()
    if kind == "iso":
        return _make(int(groups[0]), int(groups[1]), int(groups[2]), today)
    if kind == "numeric":
        year = int(groups[2]) if len(groups) > 2 and groups[2] else None
        return _make(year, int(groups[1]), int(groups[0]), today)
    if kind == "day_month":
        year = int(groups[2]) if groups[2] else None
        return _make(year, _month(groups[1]), int(groups[0]), today)
    year = int(groups[2]) if groups[2] else None
    return _make(year, _month(groups[0]), int(groups[1]), today)


_STRONG = (
    (_ISO, "iso"), (_NUMERIC_YEAR, "numeric"), (_NUMERIC_DOT, "numeric"),
    (_DAY_MONTH, "day_month"), (_MONTH_DAY, "month_day"),
)
_ANY = (*_STRONG, (_NUMERIC_BARE, "numeric"))
_NAMED = ((_DAY_MONTH, "day_month"), (_MONTH_DAY, "month_day"))
_NOT_AFTER = re.compile(r"[\w.,/]$")


def date_at(
    folded: str, pos: int, today: date, *, strong: bool = False, named: bool = False
) -> tuple[date, int] | None:
    """A date starting exactly at ``pos``: (date, end).

    Any form after a deadline word. With ``strong``, only a form that cannot be anything else on
    its own (a year, a month name, "dd.mm."). With ``named``, only a date that names its month
    ("15 Dec", "15. decembrī"): numbers alone, even "10.5." ending a sentence, may be a half size.
    """
    for pattern, kind in _NAMED if named else _STRONG if strong else _ANY:
        match = pattern.match(folded, pos)
        if match:
            value = _read(match, kind, today)
            if value:
                return value, match.end()
    return None


def find_strong_date(folded: str, today: date) -> tuple[date, int, int] | None:
    """The first date that cannot be anything else (has a year, a month name or 'dd.mm.')."""
    found: list[tuple[date, int, int]] = []
    for pattern, kind in _STRONG:
        for match in pattern.finditer(folded):
            if match.start() and _NOT_AFTER.search(folded[: match.start()]):
                continue
            value = _read(match, kind, today)
            if value:
                found.append((value, match.start(), match.end()))
    if not found:
        return None
    return min(found, key=lambda item: (item[1], -item[2]))


def parse_date(text: str, today: date) -> date | None:
    """A date given on its own (a positional ``/needs`` field), in any form."""
    folded = fold(" ".join(text.split())).strip()
    found = date_at(folded, 0, today)
    if not found:
        return None
    value, end = found
    return value if not folded[end:].strip(" .,") else None
