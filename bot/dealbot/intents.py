"""Plain language → one profile edit, in English, Latvian or Russian. No model involved.

Rules, carried over from elvScout where each one fixed a real bug:

1. **Specific before general.** "remove need 2", "remove page 2" and "remove shoe size" are
   tried before "remove <brand>".
2. **Negation before affirmation.** "nepatīk" contains "patīk", "не нравится" contains
   "нравится", "stop avoiding" contains "avoid". Leads are anchored at the start of the
   message and the negative forms are tried first.
3. **A deletion request is the whole message.** "forget me" deletes; "forget COS" does not.
4. **Ambiguity fails closed.** A message that matches nothing is ``unknown``; the bot answers
   with examples and never guesses an edit to someone's saved profile.

Matching runs on folded text (see ``text.py``), so "izmers" matches "izmērs" and "ВСЁ" matches
"все"; names, items and notes keep the person's own spelling.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from . import categories
from .fields import (
    alternative_sizes,
    clean_size,
    date_at,
    find_strong_date,
    parse_date,
    parse_price,
    price_with_currency,
)
from .profile import Need, clean_item, clean_note
from .text import Folded, fold, normalise


@dataclass(frozen=True)
class Intent:
    action: str
    names: tuple[str, ...] = ()
    category: str = ""
    size: str = ""
    number: int = 0
    need: Need | None = None
    url: str = ""
    note: str = ""
    language: str = ""
    feed: str = ""
    target: str = ""
    payload: str = ""
    error: str = ""


def _re(pattern: str) -> re.Pattern[str]:
    """Compile a pattern written in natural spelling, folded exactly like the input."""
    for escape in ("\\S", "\\W", "\\D", "\\B"):
        if escape in pattern:  # folding would lowercase it into its opposite
            raise ValueError(f"uppercase escape {escape} in an intent pattern")
    return re.compile(fold(pattern))


# ── whole-message intents ───────────────────────────────────────────
_FORGET = _re(
    r"(?:please )?(?:forget (?:me|everything|all about me)|delete (?:my data|all my data|everything)"
    r"|aizmirsti (?:mani|visu)|(?:iz)?dzēs (?:manus datus|visus manus datus|visu)"
    r"|забудь (?:меня|всё|обо мне)|удали (?:мои данные|все мои данные|всё))"
)
_WHOLE: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("help", _re(r"help|\?|what can you do|commands|how does this work|palīdzība|palīdzi"
                 r"|ko tu proti|komandas|помощь|помоги|что ты умеешь|команды")),
    ("profile", _re(r"(?:my |show (?:my )?)?profile|what do you know about me|(?:mans )?profils"
                    r"|parādi (?:manu )?profilu|ko tu par mani zini|(?:мой )?профиль"
                    r"|покажи (?:мой )?профиль|что ты (?:обо мне|про меня) знаешь")),
    ("brands_list", _re(r"(?:my |show (?:my )?)?(?:brands|favou?rites)|(?:mani )?zīmoli"
                        r"|(?:mana )?izlase|(?:мои )?бренды|избранное|любимые бренды")),
    ("avoid_list", _re(r"(?:my )?avoid(?: list)?|avoided|(?:ko )?nerādīt|(?:что )?не показывать")),
    ("sizes_list", _re(r"(?:my )?sizes|(?:mani )?izmēri|(?:мои )?размеры")),
    ("needs_list", _re(r"(?:my )?needs|(?:my |shopping )?list|(?:manas )?vajadzības"
                       r"|(?:iepirkumu )?saraksts|(?:мой )?список(?: покупок)?|(?:что )?нужно купить")),
    ("pages_list", _re(r"(?:my |watched )?pages|watchlist|(?:manas )?lapas|(?:мои )?страницы")),
    ("pause", _re(r"pause|stop|stop sending|pauze|pauzē|apturi|пауза|стоп|(?:поставь )?на паузу")),
    ("resume", _re(r"resume|continue|unpause|start again|turpini|atsāc|продолжай|продолжить"
                   r"|возобнови")),
    ("why", _re(r"why|why this(?: one)?|kāpēc|почему")),
    ("bought_list", _re(r"bought|(?:my )?purchases|(?:mani )?pirkumi|nopirktais|(?:мои )?покупки"
                        r"|купленное")),
)
_LANGUAGES = (
    ("en", _re(r"english|in english|speak english|angliski|по-английски|на английском")),
    ("lv", _re(r"latviski|latviešu(?: valodā)?|in latvian|speak latvian|по-латышски|на латышском")),
    ("ru", _re(r"по-русски|по русски|русский|на русском|krieviski|in russian|speak russian")),
)

# ── structured edits ────────────────────────────────────────────────
_URL = re.compile(r"https?://[^\s]+", re.IGNORECASE)
_NUMBER_MARK = r"(?:(?:no\.?|nr\.?|№|#) ?)?"

_CHECK = _re(
    r"(?:check|test|can you read|pārbaudi|vai vari nolasīt|vai vari izlasīt|проверь|можешь прочитать)"
    r" (?=https?://)"
)
_PAGE_ADD = _re(
    r"(?:watch|follow|track|monitor|add page|add|sekot|seko|vēro|pievieno lapu|pievieno"
    r"|следи за|следи|отслеживай|добавь страницу|добавь) (?=https?://)"
)
_PAGE_REMOVE = _re(
    r"(?:unwatch|stop watching|remove page|delete page|drop page|nesekot|pārstāj sekot(?: lapai)?"
    r"|noņem lapu|dzēs lapu|izdzēs lapu|не следи за|перестань следить за|убери страницу"
    r"|удали страницу) " + _NUMBER_MARK + r"(?:(\d{1,2})|(?=https?://))"
)
_NEED_REMOVE = _re(
    r"(?:remove need|delete need|drop need|need done|done|got|izsvītro|dzēs vajadzību"
    r"|izdzēs vajadzību|noņem vajadzību|вычеркни|удали пункт|убери пункт|удали из списка"
    r"|убери из списка) " + _NUMBER_MARK + r"(\d{1,2})"
)
_NEED_ADD = _re(
    r"(?:i need|we need|need|add need|add to (?:my )?list|man vajag|mums vajag|vajag"
    r"|vajadzīgs|vajadzīga|vajadzīgi|nepieciešams|nepieciešama|nepieciešami|pievieno vajadzību"
    r"|pievieno sarakstam|мне нужен|мне нужна|мне нужно|мне нужны|нам нужен|нам нужна"
    r"|нам нужно|нам нужны|нужен|нужна|нужно|нужны|надо|добавь в список)(?![\w-])[ :,-]*"
)
_SIZE_WORD = _re(
    r"(?<![\w-])(?:sizes|size|izmēri|izmērs|izmēru|izmēra|izmērā|izmēriem|размеры|размер"
    r"|размера|размеру|р-р)(?![\w-])"
)
_SIZE_FILLER = _re(
    r"(?<![\w-])(?:my|is|for|of|the|mans|mana|manu|ir|priekš|мой|моя|мою|мои|у меня|это|для"
    r"|у)(?![\w-])|[:=]"
)
_CLEAR_LEAD = _re(
    r"(?:remove|clear|delete|reset|forget|dzēs|izdzēs|noņem|notīri|aizmirsti|удали|убери"
    r"|сбрось|очисти|забудь) "
)
_AVOID_REMOVE = _re(
    r"(?:stop avoiding|unavoid|don't avoid|dont avoid|show again|vairs neizvairies no"
    r"|neizvairies no|pārstāj izvairīties no|atkal rādi|больше не избегай|не избегай"
    r"|перестань избегать|снова показывай) "
)
_AVOID_ADD = _re(
    r"(?:avoid|i don't like|i dont like|don't like|dont like|i dislike|dislike|never show"
    r"|don't show|dont show|hide|izvairies no|man nepatīk|nepatīk|negribu|nerādi|избегай"
    r"|мне не нравится|не нравится|не хочу|не показывай|скрой) "
)
_BRAND_REMOVE = _re(r"(?:remove|delete|drop|unlike|noņem|izdzēs|dzēs|izņem|убери|удали) ")
_BRAND_ADD = _re(
    r"(?:add|i like|like|i love|love|favourite|favorite|pievieno|man patīk|patīk|добавь"
    r"|мне нравится|нравится|я люблю|люблю) "
)
_BRAND_HEAD = _re(r"^(?:(?:the )?brands?|zīmol(?:u|us|s|i)|бренды?) ")
_BRAND_TAIL = _re(
    r" (?:(?:to|from|in|into|on) (?:my )?(?:favou?rites|brands|list|avoid list)"
    r"|izlasei|izlasē|no izlases|sarakstam|no saraksta|в избранное|из избранного|в бренды"
    r"|из брендов|в список|из списка)$"
)
_PLAIN_SPLIT = re.compile(r"\s*(?:,|;|\s(?:and|un|и)\s)\s*", re.IGNORECASE)
_LITERAL_SPLIT = re.compile(r"\s*[,;]\s*")

# Needs: sizes, deadlines and prices read out of the sentence; the rest is the item.
# Inside a size a comma is only a decimal comma with one digit, so "42,5,līdz 80 €" stops at
# "42,5" and "50,52" is two sizes. Thirds may be written out: "37 1/3".
_SIZE_CHAR = r"(?:[\w./⅓⅔½-]|,(?=\d(?!\d)))"
_SIZE_VALUE = (
    r"(w ?\d{2}(?:[ /]?l ?\d{2})?"
    r"|(?:(?:eu|uk|us|it|fr) ?)?\d{1,3} (?:[12]/3|1/2)(?![\w/])"
    r"|(?:eu|uk|us|it|fr) ?\d(?:" + _SIZE_CHAR + r"*[\w⅓⅔½])?"
    r"|[\w⅓⅔½](?:" + _SIZE_CHAR + r"{0,6}[\w⅓⅔½])?)"
)
# A size word, with the size after it ("size 42", "размер 42") or before it ("42 размера",
# "42. izmērā", "M size"). The word must end where its word ends: the "s" of "sizes" is not size S.
_NEED_SIZE_WORD = _re(
    r"(?<![\w-])(?:sizes|size|izmēri|izmērs|izmēru|izmērā|izm\.|размеры|размера|размер|р-р)"
    r"(?!(?!\d)\w)"
)
_NEED_SIZE_AFTER = _re(r" ?[:=]? ?" + _SIZE_VALUE)
_NEED_SIZE_BEFORE = _re(
    r"(?<![\w/.,-])((?:eu |uk |us )?\d{1,3}(?:[.,]\d{1,2}|⅓|⅔|½| [12]/3| 1/2|/\d{1,3})?"
    r"|[a-z]{1,4}(?:-[a-z]{1,4})?)(?:-?го)?\.? $"
)
# Words a size may come before ("42 размера", "42. izmērā", "M size"), and the ones it usually does.
_SIZE_WORD_BEFORE = frozenset(fold(w) for w in ("izmērs", "izmērā", "izmēru", "size", "размер", "размера"))
_SIZE_WORD_FOLLOWS = frozenset(fold(w) for w in ("izmērā", "размера"))
# Longest text a size and its trimmings can take up beside a word or another size.
_SIZE_REACH = 40
# A choice of sizes ("M,L", "50, 52", "M or L", "42 или 43 размера") is a decision the person
# hasn't made yet. Saving one of them would be a guess, so the whole phrase stays in the item.
# The other size must be plainly a size: "31.12." is a date, "39.90", "45eur" and "45 €" prices,
# and a decimal size is a half or whole one (10.5, 27.0), so "15.6" is a date too.
_SIZE_OR = r"(?:or|and|vai|jeb|un|или|либо|и)"
_SIZE_JOIN = r"(?: ?[,;/] ?| " + _SIZE_OR + r" )"
_PLAIN_SIZE = (
    r"((?:(?:eu|uk|us|it|fr) ?)?\d{1,3}(?:[.,][05]|⅓|⅔|½| [12]/3| 1/2)?|w ?\d{2}(?: ?l ?\d{2})?"
    r"|\d?x{0,4}[sl]|m)(?![\w/⅓⅔½-]|[.,]\d)"
)
_PLAIN = _re(_PLAIN_SIZE)
_SIZE_NEXT = _re(r"\.?" + _SIZE_JOIN + _PLAIN_SIZE)
_SIZE_PREVIOUS = _re(r"(?<![\w/.,⅓⅔½-])" + _PLAIN_SIZE + r"\.?" + _SIZE_JOIN + r"$")
_PRICE_AFTER = _re(r" ?(?:€|eur|euro|eiro|евро|%)(?!\w)")
_COUNT_AFTER = _re(
    r" ?(?:pairs|pair|pcs|pieces|piece|gab|pāri|pārus|pāris|шт|штук|штуки|пар|пары|пара)(?![\w-])"
)
# What marks text already read. Not a space or a letter, so nothing reads across it.
_BLOT = "\x00"
_DEADLINE_LEAD = _re(
    r"(?<![\w-])(?:by|until|till|before|deadline|due|no later than|līdz|termiņš|ne vēlāk kā"
    r"|до|к|ко|не позже|срок(?: до)?) "
)
_PRICE_LEAD = _re(
    r"(?<![\w-])(?:under|below|max|maximum|up to|at most|less than|budget|ne vairāk kā"
    r"|lētāk par|maksimums|budžets|zem|līdz|не дороже|дешевле|максимум|бюджет|не больше|до)"
    r" ?(?:€ ?)?(\d{1,6}(?:[.,]\d{1,2})?)(?: ?(?:€|eur|euro|eiro|евро))?(?!\w|[.,]\d)"
)
_ITEM_HEAD = _re(r"^(?:(?:to )?buy|a|an|some|nopirkt|купить) ")
_ITEM_TAIL = _re(r"(?: (?:and|un|и))+$")

# List separators: any semicolon, and any comma except a decimal one ("42,5" stays a size).
_COMMAS = re.compile(r"(?:\s*(?:;|,(?!\d)|(?<!\d),|(?<=\s),|,(?=\s))\s*)+")
_FEED = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
_TARGET = re.compile(r"^@?([A-Za-z0-9_]{3,32}|-?\d{3,20})$")


# ── helpers ─────────────────────────────────────────────────────────
def _remainder(f: Folded, spans: list[tuple[int, int]], start: int = 0) -> tuple[str, str]:
    """(folded, original) text of ``f`` from ``start`` with ``spans`` cut out, spaces collapsed."""
    keep = [True] * len(f.text)
    for a, b in spans:
        for i in range(max(a, 0), min(b, len(keep))):
            keep[i] = False
    for i in range(min(start, len(keep))):
        keep[i] = False
    pieces: list[tuple[int, int]] = []
    begin = None
    for i, flag in enumerate([*keep, False]):
        if flag and begin is None:
            begin = i
        elif not flag and begin is not None:
            pieces.append((begin, i))
            begin = None
    folded = " ".join(" ".join(f.text[a:b].split()) for a, b in pieces if f.text[a:b].strip())
    original = " ".join(" ".join(f.original(a, b).split()) for a, b in pieces if f.text[a:b].strip())
    return _tidy_commas(folded), _tidy_commas(original)


def _tidy_commas(text: str) -> str:
    return _COMMAS.sub(", ", text).strip(" ,;.-")


def _names(original: str, literal: bool) -> tuple[str, ...]:
    text = original.strip()
    if not literal:
        folded = fold(text)
        head = _BRAND_HEAD.match(folded)
        if head:
            text = Folded(text).original(head.end())
            folded = fold(text)
        tail = _BRAND_TAIL.search(folded)
        if tail:
            text = Folded(text).original(0, tail.start())
    splitter = _LITERAL_SPLIT if literal else _PLAIN_SPLIT
    return tuple(part.strip() for part in splitter.split(text) if part.strip())


def _url_at(f: Folded, pos: int) -> tuple[str, str]:
    """(url, note) starting at folded position ``pos``; the URL keeps its original case."""
    match = _URL.match(f.text, pos)
    if not match:
        return "", ""
    url = f.original(match.start(), match.end()).rstrip(").,;!?»”'\"")
    note = clean_note(f.original(match.end()).strip(" -—:,"))
    return url, note


# ── sizes ───────────────────────────────────────────────────────────
def _size(f: Folded) -> Intent | None:
    t = f.text
    clear = _CLEAR_LEAD.match(t)
    keyword = list(_SIZE_WORD.finditer(t))
    found = categories.find(t)
    if not keyword:
        # "<category> <value>" on its own, e.g. "shoes 42", "apavi 42", "обувь 42".
        if found and found[1] == 0 and not clear:
            if categories.find(t[found[2]:]):
                return Intent("unknown", error="size_one")
            size = clean_size(f.original(found[2]))
            if size:
                return Intent("size_set", category=found[0], size=size)
        return None
    if found is None:
        return Intent("unknown", error="size_category")
    spans = [(m.start(), m.end()) for m in keyword] + [(found[1], found[2])]
    spans += [(m.start(), m.end()) for m in _SIZE_FILLER.finditer(t)]
    if clear:
        spans.append((0, clear.end()))
    rest_folded, rest = _remainder(f, spans)
    if clear:
        return Intent("size_clear", category=found[0]) if not rest_folded else None
    if not rest_folded:
        return Intent("unknown", error="size_value")
    if categories.find(rest_folded):
        return Intent("unknown", error="size_one")
    size = clean_size(rest)
    if size is None:
        return Intent("unknown", error="size_value", size=rest[:20])
    return Intent("size_set", category=found[0], size=size)


# ── needs ───────────────────────────────────────────────────────────
def _really_a_size(t: str, a: int, b: int, start: int, today: date) -> bool:
    """Whether size-shaped ``t[a:b]`` is one: not a price ("до 45", "45 €"), a count or a date.

    A number straight after a deadline word ("к 1.5", "termiņš 15.6.") is a date as well.
    """
    if _PRICE_AFTER.match(t, b) or _COUNT_AFTER.match(t, b) or date_at(t, a, today, named=True):
        return False
    window = max(start, a - _SIZE_REACH)
    if any(lead.end() == a for lead in _DEADLINE_LEAD.finditer(t, window, a)):
        return False
    return not any(lead.end(1) == b for lead in _PRICE_LEAD.finditer(t, window, b))


def _plainly_a_size(t: str, a: int, b: int, start: int, today: date) -> bool:
    return _PLAIN.fullmatch(t, a, b) is not None and _really_a_size(t, a, b, start, today)


def _need_size(f: Folded, start: int, today: date) -> tuple[tuple[int, int], int, int, str] | None:
    """The size beside the first size word that has one: (span to cut, start, end, size).

    Most words lead their size ("size 42"); Latvian and Russian may put it first ("42. izmērā",
    "42 размера"). When both sides hold something size-shaped, a price, count or date loses
    outright ("к 1.5. размера M/L", "42 размера 2 пары"), and if both are, the word gives no size.
    Of two sizes the plain one wins, and failing that the word's usual order decides ("42 размера
    80", "need 2 size 42 shirts").
    """
    t = f.text
    for word in _NEED_SIZE_WORD.finditer(t, start):
        sides: list[tuple[tuple[int, int], int, int]] = []
        after = _NEED_SIZE_AFTER.match(t, word.end())
        if after:
            sides.append(((word.start(), after.end()), *after.span(1)))
        if word.group(0) in _SIZE_WORD_BEFORE:
            before = _NEED_SIZE_BEFORE.search(t, max(start, word.start() - _SIZE_REACH), word.start())
            if before:
                sides.append(((before.start(), word.end()), *before.span(1)))
        sizes = [(cut, a, b, value) for cut, a, b in sides if (value := clean_size(f.original(a, b)))]
        if len(sizes) == 2:
            (_, after_a, after_b, _), (_, before_a, before_b, _) = sizes
            # Before its word, a price or date is never the size ("к 1.5. размера M/L", "до 45
            # размера M/L"). After it, "10.5." may be a half size ending the sentence, but "15.12."
            # can only be a date.
            before_out = not _really_a_size(t, before_a, before_b, start, today) or (
                date_at(t, before_a, today, strong=True) is not None
            )
            after_out = not _really_a_size(t, after_a, after_b, start, today) or (
                date_at(t, after_a, today, strong=True) is not None and not _PLAIN.fullmatch(t, after_a, after_b)
            )
            if before_out or after_out:
                if before_out and after_out:
                    continue
                return sizes[1] if after_out else sizes[0]
            after_plain = _plainly_a_size(t, after_a, after_b, start, today)
            before_plain = _plainly_a_size(t, before_a, before_b, start, today)
            if after_plain != before_plain:
                return sizes[0] if after_plain else sizes[1]
            return sizes[1] if word.group(0) in _SIZE_WORD_FOLLOWS else sizes[0]
        if sizes:
            return sizes[0]
    return None


def _size_choice(t: str, a: int, b: int, start: int, today: date) -> tuple[int, int] | None:
    """Where the choice of sizes around ``t[a:b]`` lies ("M or L", "42 или 43 размера"), if any."""
    first, last = a, b
    previous = _SIZE_PREVIOUS.search(t, max(start, a - _SIZE_REACH), a)
    if (
        previous
        and _really_a_size(t, *previous.span(1), start, today)
        and alternative_sizes(t[a:b], previous.group(1))
    ):
        first = previous.start(1)
    following = _SIZE_NEXT.match(t, last)
    while (
        following
        and _really_a_size(t, *following.span(1), start, today)
        and alternative_sizes(t[a:b], following.group(1))
    ):
        last = following.end(1)
        following = _SIZE_NEXT.match(t, last)
    return (first, last) if (first, last) != (a, b) else None


def _masked(t: str, spans: list[tuple[int, int]], start: int) -> str:
    """``t`` with everything before ``start`` and inside ``spans`` blotted out; positions are kept.

    A blot is not a space, so a number before it and a month after it never join into a date.
    """
    return "".join(_BLOT if i < start or any(a <= i < b for a, b in spans) else ch for i, ch in enumerate(t))


def _need(f: Folded, start: int, today: date) -> Intent:
    t = f.text
    spans: list[tuple[int, int]] = []
    # A choice of sizes stays in the item, but is never read again as a date or a price.
    choices: list[tuple[int, int]] = []
    size = ""
    found_size = _need_size(f, start, today)
    if found_size:
        cut, a, b, value = found_size
        choice = _size_choice(t, a, b, start, today)
        if choice:
            choices.append(choice)
        else:
            size = value
            spans.append(cut)

    # Each later reading sees only text no earlier one took: "size 10.5." is not also 10 May.
    deadline: date | None = None
    unread = _masked(t, spans + choices, start)
    for match in _DEADLINE_LEAD.finditer(unread, start):
        found = date_at(unread, match.end(), today)
        if found:
            deadline = found[0]
            spans.append((match.start(), found[1]))
            break
    if deadline is None:
        strong = find_strong_date(unread, today)
        if strong:
            deadline = strong[0]
            spans.append((strong[1], strong[2]))

    max_price: float | None = None
    masked = _masked(t, spans + choices, start)
    lead = _PRICE_LEAD.search(masked)
    with_currency = price_with_currency(masked)
    if lead and (with_currency is None or lead.start() <= with_currency[1]):
        max_price = parse_price(lead.group(1))
        if max_price is not None:
            spans.append((lead.start(), lead.end()))
    elif with_currency:
        max_price = with_currency[0]
        spans.append((with_currency[1], with_currency[2]))

    item_folded, item = _remainder(f, spans, start)
    head = _ITEM_HEAD.match(item_folded)
    if head:
        item = Folded(item).original(head.end())
        item_folded = fold(item)
    tail = _ITEM_TAIL.search(item_folded)
    if tail:
        item = Folded(item).original(0, tail.start())
    cleaned = clean_item(item)
    if cleaned is None:
        return Intent("unknown", error="need_item")
    need = Need(
        item=cleaned,
        size=size,
        max_price=max_price,
        deadline=deadline.isoformat() if deadline else "",
    )
    return Intent("need_add", need=need)


def _positional_need(body: str, today: date) -> Intent:
    """``/needs add item; size; max price; deadline`` — every field after the item optional."""
    parts = [p.strip() for p in body.split(";")]
    parts += [""] * (4 - len(parts))
    if len(parts) > 4:
        return Intent("unknown", error="need_fields")
    item = clean_item(parts[0])
    if item is None:
        return Intent("unknown", error="need_item")
    size = clean_size(parts[1]) if parts[1] else ""
    price = parse_price(parts[2]) if parts[2] else None
    deadline = parse_date(parts[3], today) if parts[3] else None
    if size is None or (parts[2] and price is None) or (parts[3] and deadline is None):
        return Intent("unknown", error="need_fields")
    return Intent(
        "need_add",
        need=Need(item=item, size=size, max_price=price,
                  deadline=deadline.isoformat() if deadline else ""),
    )


# ── slash commands ──────────────────────────────────────────────────
def _target(text: str) -> str:
    match = _TARGET.match(text.strip())
    return match.group(0).lstrip("@").casefold() if match else ""


def _command(text: str, today: date) -> Intent:
    head, _, rest = text.partition(" ")
    name = fold(head[1:].split("@", 1)[0])
    rest = rest.strip()
    words = rest.split(maxsplit=1)
    sub = fold(words[0]) if words else ""
    tail = words[1].strip() if len(words) > 1 else ""

    simple = {
        "help": "help", "profile": "profile", "why": "why", "bought": "bought_list",
        "pause": "pause", "resume": "resume", "forget": "forget", "users": "users",
        "sizes": "sizes_list",
    }
    if name == "start":
        return Intent("start", payload=rest[:64])
    if name in simple and not rest:
        return Intent(simple[name])
    if name in ("brands", "avoid"):
        if not rest or sub == "list":
            return Intent("brands_list" if name == "brands" else "avoid_list")
        names = _names(tail, literal=True)
        if sub in ("add", "remove") and names:
            prefix = "brands" if name == "brands" else "avoid"
            return Intent(f"{prefix}_{sub}", names=names)
        return Intent("unknown", error=f"{name}_usage")
    if name == "size":
        if not rest:
            return Intent("sizes_list")
        category = categories.resolve(words[0]) if words else None
        if category is None:
            return Intent("unknown", error="size_category")
        if fold(tail) in ("clear", "-", "none", "dzēst", "удалить"):
            return Intent("size_clear", category=category)
        size = clean_size(tail)
        if size is None:
            return Intent("unknown", error="size_value", size=tail[:20])
        return Intent("size_set", category=category, size=size)
    if name == "needs":
        if not rest or sub == "list":
            return Intent("needs_list")
        if sub == "add":
            return _positional_need(tail, today)
        if sub == "remove" and tail.isdigit():
            return Intent("need_remove", number=int(tail))
        return Intent("unknown", error="needs_usage")
    if name == "pages":
        if not rest or sub == "list":
            return Intent("pages_list")
        if sub == "add" and _URL.match(tail):
            f = Folded(tail)
            url, note = _url_at(f, 0)
            return Intent("page_add", url=url, note=note)
        if sub == "remove":
            if tail.isdigit():
                return Intent("page_remove", number=int(tail))
            if _URL.match(tail):
                return Intent("page_remove", url=tail.split()[0])
        return Intent("unknown", error="pages_usage")
    if name == "check":
        if _URL.match(rest):
            return Intent("check", url=rest.split()[0])
        return Intent("unknown", error="check_usage")
    if name == "language":
        code = fold(rest)
        for language, pattern in _LANGUAGES:
            if code == language or pattern.fullmatch(code):
                return Intent("language", language=language)
        return Intent("unknown", error="language_usage")
    if name in ("mute", "unmute"):
        if not rest:
            return Intent("mute_list") if name == "mute" else Intent("unknown", error="mute_usage")
        feed = rest.casefold()
        if not _FEED.match(feed):
            return Intent("unknown", error="mute_usage")
        return Intent(name, feed=feed)
    if name == "invite":
        if not rest:
            return Intent("invite_link")
        if fold(rest) in ("cancel", "atcelt", "отмена", "отменить"):
            return Intent("invite_cancel")  # "@cancel" would still be a username
        target = _target(rest)
        return Intent("invite", target=target) if target else Intent("unknown", error="invite_usage")
    if name == "revoke":
        target = _target(rest)
        return Intent("revoke", target=target) if target else Intent("unknown", error="revoke_usage")
    return Intent("unknown", error="command")


# ── entry point ─────────────────────────────────────────────────────
def parse(message: str, today: date) -> Intent:
    """Classify one chat message."""
    text = normalise(message).replace("’", "'")
    if not text:
        return Intent("unknown")
    if text.startswith("/"):
        return _command(text, today)

    f = Folded(text)
    t = f.text
    whole = t.rstrip(" .!)")
    if _FORGET.fullmatch(whole):
        return Intent("forget")
    for action, pattern in _WHOLE:
        if pattern.fullmatch(whole):
            return Intent(action)
    for language, pattern in _LANGUAGES:
        if pattern.fullmatch(whole):
            return Intent("language", language=language)

    match = _CHECK.match(t)
    if match:
        url, _ = _url_at(f, match.end())
        return Intent("check", url=url)
    match = _PAGE_REMOVE.match(t)
    if match:
        if match.group(1):
            return Intent("page_remove", number=int(match.group(1)))
        url, _ = _url_at(f, match.end())
        return Intent("page_remove", url=url)
    match = _PAGE_ADD.match(t)
    if match:
        url, note = _url_at(f, match.end())
        return Intent("page_add", url=url, note=note)
    match = _NEED_REMOVE.fullmatch(whole)
    if match:
        return Intent("need_remove", number=int(match.group(1)))
    match = _NEED_ADD.match(t)
    if match:
        if match.end() >= len(t):
            return Intent("unknown", error="need_item")
        return _need(f, match.end(), today)

    sized = _size(f)
    if sized is not None:
        return sized

    for pattern, action in (
        (_AVOID_REMOVE, "avoid_remove"),
        (_AVOID_ADD, "avoid_add"),
        (_BRAND_REMOVE, "brands_remove"),
        (_BRAND_ADD, "brands_add"),
    ):
        match = pattern.match(t)
        if match:
            names = _names(f.original(match.end()), literal=False)
            return Intent(action, names=names) if names else Intent("unknown")

    url = _URL.search(t)
    if url:
        return Intent("url_hint", url=f.original(url.start(), url.end()))
    return Intent("unknown")
