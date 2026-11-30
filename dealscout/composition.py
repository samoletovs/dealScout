"""Fibre composition read from product text in six languages, or "unknown".

The quality bar's fibre rule needs one number: the natural-fibre share of the main fabric.
Shops state it in their own language and word order: "70% wool, 30% polyamide",
"Obermaterial: 70 % Schurwolle", "70% vilna, 30% poliamīds", "шерсть 70%, полиамид 30%",
"laine 70 %", "70% lana". English, Latvian, Russian, German, French and Italian are read.

A page that states nothing has an *unknown* composition. That is not "0% natural": the
wardrobe judge says "verify on click" for it and never rejects it silently.

Only the main fabric counts. A lining, a filling or rib trims are labelled as such and
skipped. An unlabelled list that adds up to more than 100% is split where each part
completes ("100% wool 100% polyester" is a wool shell with a polyester lining), and the
first part is the main fabric.

A list that adds up to less than 100% says nothing about the rest. Its natural share is a
range (:meth:`Composition.natural_range`), and :func:`fabric_check` passes or fails it only
when the whole range sits on one side of the threshold.

A percentage counts only when the words beside it name one fibre, read outward from the
number through descriptors ("organic", "virgin", "jersey") and stopping at any other word.
So "100% merino wool sourced from Australia" is wool, while "save 30% on wool jumpers" is
not a composition, and a negative share ("-50% wool coats") is a discount.

Pure and side-effect free.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from html import unescape

NATURAL, MAN_MADE, OTHER = "natural", "man-made", "other"
PASS, FAIL, UNKNOWN = "pass", "fail", "unknown"

# Canonical fibre → (kind, aliases). Aliases are written naturally and folded on load; one
# ending in "*" matches any word starting with it, which covers Latvian and Russian case
# endings ("шерсть", "шерсти"; "kokvilna", "kokvilnas").
_FIBRES: dict[str, tuple[str, tuple[str, ...]]] = {
    "cotton": (NATURAL, (
        "cotton", "pima", "supima", "kokviln*", "хлоп*", "baumwolle", "coton", "cotone",
    )),
    "wool": (NATURAL, (
        "wool", "lambswool", "merino*", "viln*", "шерст*", "меринос*", "wolle", "schurwolle",
        "merinowolle", "lammwolle", "laine", "lana",
    )),
    "cashmere": (NATURAL, ("cashmere", "kašmir*", "кашемир*", "kaschmir", "cachemire")),
    "silk": (NATURAL, ("silk", "zīd*", "шелк*", "шёлк*", "seide", "soie", "seta")),
    "linen": (NATURAL, (
        "linen", "flax", "lins", "lina", "linu", "lini", "лен", "лён", "льн*", "leinen", "lin",
        "lino",
    )),
    "hemp": (NATURAL, ("hemp", "kaņep*", "конопл*", "hanf", "chanvre", "canapa")),
    "alpaca": (NATURAL, ("alpaca", "alpaka*", "альпак*", "alpaga")),
    "mohair": (NATURAL, ("mohair", "mohēr*", "мохер*")),
    "camel": (NATURAL, ("camel", "kamieļ*", "верблюж*", "kamelhaar", "chameau", "cammello")),
    "yak": (NATURAL, ("yak", "jaka vilna")),
    "angora": (NATURAL, ("angora*", "ангор*")),
    "vicuna": (NATURAL, ("vicuna", "vicuña", "викунь*", "vigogne", "vigogna")),
    "ramie": (NATURAL, ("ramie", "ramī*", "рами")),
    "jute": (NATURAL, ("jute", "džut*", "джут*", "juta")),
    "polyester": (MAN_MADE, ("polyester", "poliest*", "полиэстер*", "полиэфир*")),
    "polyamide": (MAN_MADE, ("polyamid*", "nylon", "poliamīd*", "neilon*", "полиамид*", "нейлон*", "poliammide")),
    "acrylic": (MAN_MADE, ("acrylic", "akril*", "акрил*", "polyacryl", "acryl", "acrylique", "acrilico")),
    "elastane": (MAN_MADE, (
        "elastane", "spandex", "lycra", "elastān*", "эластан*", "лайкр*", "elasthan", "élasthanne",
        "elastan", "elastam", "elastomultiester",
    )),
    "viscose": (MAN_MADE, ("viscose", "rayon", "viskoz*", "вискоз*", "viskose", "viscosa")),
    "modal": (MAN_MADE, ("modal", "модал*")),
    "lyocell": (MAN_MADE, ("lyocell", "tencel", "liocel*", "лиоцел*")),
    "cupro": (MAN_MADE, ("cupro", "купро")),
    "acetate": (MAN_MADE, ("acetate", "triacetate", "acetāt*", "ацетат*", "acetat", "acétate", "acetato")),
    "polypropylene": (MAN_MADE, ("polypropylene", "polipropilēn*", "полипропилен*", "polypropylen", "polypropylène", "polipropilene")),
    "polyurethane": (MAN_MADE, ("polyurethane", "poliuretān*", "полиуретан*", "polyurethan", "polyuréthane", "poliuretano")),
    "metallic": (MAN_MADE, ("metallic", "lurex", "metāl*", "металл*", "metallfaser", "métallique", "metallica")),
    "other": (OTHER, ("other", "others", "citas", "citi", "прочие", "прочих", "другие", "sonstige", "andere", "autres", "altre")),
}

# Words that may stand beside a fibre without making the phrase something else.
_DESCRIPTORS = (
    "organic", "recycled", "virgin", "new", "extra", "fine", "superfine", "pure", "premium",
    "certified", "rws", "gots", "ocs", "grs", "bci", "bio", "mulberry", "sea", "island",
    "egyptian", "lambs", "lamb", "baby", "mercerised", "mercerized", "combed", "brushed",
    "boiled", "shetland", "merino", "fibre", "fibres", "fiber", "fibers", "blend", "yarn",
    "fabric", "jersey", "twill", "poplin", "oxford", "pique", "piqué", "flannel", "denim",
    "canvas", "knit", "rib", "fleece", "terry", "loopback", "chambray", "corduroy", "velvet",
    "tweed", "gabardine", "seersucker", "interlock", "crepe", "satin", "hair", "of", "and",
    "composition", "material", "materials", "content",
    # Latvian
    "organisk*", "pārstrādāt*", "dabīg*", "šķiedr*", "audum*", "dzij*", "trikotāž*", "sastāvs",
    "materiāls", "materiāli", "jēra", "un",
    # Russian
    "органическ*", "переработанн*", "натуральн*", "волокн*", "ткань", "ткани", "пряж*",
    "трикотаж*", "состав", "материал", "мериносов*", "овечь*", "и",
    # German
    "recycelt*", "reine", "reiner", "faser*", "stoff", "garn", "zusammensetzung", "und",
    # French
    "biologique", "recyclé*", "vierge", "fibre", "fil", "tissu", "matière", "et", "de", "d",
    # Italian
    "biologico", "riciclat*", "vergine", "filato", "tessuto", "maglia", "composizione",
    "materiale", "e", "di",
)

# Section labels: the main fabric, or a part that is not the main fabric.
_MAIN_LABELS = (
    "shell", "outer", "outershell", "main", "body", "self", "exterior", "upper",
    "virsmateriāl*", "virspuse", "pamatmateriāl*", "pamataudum*", "ārēj*",
    "верх", "основн*", "наружн*", "внешн*",
    "obermaterial", "oberstoff", "außenmaterial", "aussenmaterial", "hauptmaterial", "hauptstoff",
    "principal*", "extérieur", "dessus", "esterno", "principale",
)
_PART_LABELS = (
    "lining", "linings", "filling", "fill", "padding", "wadding", "insulation", "trim", "trims",
    "ribbing", "ribs", "cuff", "cuffs", "pocket", "pockets", "pocketing", "insert", "inserts",
    "panel", "panels", "contrast", "embroidery", "sole", "outsole", "insole",
    "odere", "oderējum*", "pildījum*", "apdare", "rievojum*", "kabat*", "zole",
    "подкладк*", "наполнител*", "утеплител*", "отделк*", "манжет*", "карман*", "подошв*", "вставк*",
    "futter", "füllung", "besatz", "bündchen", "taschenfutter", "einsatz", "sohle", "wattierung",
    "doublure", "garnissage", "rembourrage", "ouatine", "poches", "semelle", "empiècement",
    "fodera", "imbottitura", "finiture", "polsini", "tasche", "suola", "inserti",
)

_PERCENT = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{1,2})?)\s?%")
_WORD = re.compile(r"[^\W\d_]+")
_HARD_BREAK = re.compile(r"[,;|•·\n()\[\]/]|\.\s|\.$")
_TAG = re.compile(r"<[^>]+>")
_MINUS = re.compile(r"[-−–]\s*$")
LABEL_WINDOW = 40  # characters before a list in which its section label is looked for
MAX_PHRASE = 48  # characters of words a fibre phrase may span
MAX_GAP = 80  # characters between two percentages of one list
_COMPLETE = 0.99
_EPSILON = 1e-9


def fold(text: str) -> str:
    """Casefolded, without diacritics: ``Kašmirs`` → ``kasmirs``, ``Шёлк`` → ``шелк``."""
    decomposed = unicodedata.normalize("NFD", str(text or "").casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _patterns(words: tuple[str, ...]) -> list[tuple[tuple[str, ...], bool]]:
    """Each alias as (folded words, last word is a stem)."""
    out = []
    for word in words:
        stem = word.endswith("*")
        out.append((tuple(fold(word.rstrip("*")).split()), stem))
    return out


_FIBRE_PATTERNS = {name: _patterns(aliases) for name, (_, aliases) in _FIBRES.items()}
_DESCRIPTOR_PATTERNS = _patterns(_DESCRIPTORS)
_MAIN_PATTERNS = _patterns(_MAIN_LABELS)
_PART_PATTERNS = _patterns(_PART_LABELS)
KINDS = {name: kind for name, (kind, _) in _FIBRES.items()}


def _word_matches(word: str, target: str, stem: bool) -> bool:
    return word.startswith(target) if stem else word == target


def _spans(words: list[str], patterns: list[tuple[tuple[str, ...], bool]]) -> list[tuple[int, int]]:
    """Every (start, end) word span where one of ``patterns`` matches."""
    found = []
    for parts, stem in patterns:
        size = len(parts)
        for start in range(len(words) - size + 1):
            if all(
                _word_matches(words[start + i], part, stem and i == size - 1)
                for i, part in enumerate(parts)
            ):
                found.append((start, start + size))
    return found


def _label(text: str) -> str:
    """"main", "part" or "" for the words in ``text`` (the nearest label wins)."""
    words = _WORD.findall(fold(text))
    best = (-1, "")
    for kind, patterns in (("main", _MAIN_PATTERNS), ("part", _PART_PATTERNS)):
        for start, _ in _spans(words, patterns):
            if start > best[0]:
                best = (start, kind)
    return best[1]


def _fibre(phrase: str, *, forward: bool) -> str | None:
    """The fibre named by the words next to a percentage, or None.

    Reads outward from the percentage (``forward`` for "70% wool", backward for "wool 70%")
    while the words are fibres, descriptors or section labels, and stops at the first other
    word. Exactly one fibre must be named there: none, or two ("cotton elastane"), is not a
    share anyone can use.
    """
    words = _WORD.findall(fold(phrase))
    if not words:
        return None
    named: list[str | None] = [None] * len(words)
    covered = [False] * len(words)
    for name, patterns in _FIBRE_PATTERNS.items():
        for start, end in _spans(words, patterns):
            named[start:end] = [name] * (end - start)
            covered[start:end] = [True] * (end - start)
    for patterns in (_DESCRIPTOR_PATTERNS, _MAIN_PATTERNS, _PART_PATTERNS):
        for start, end in _spans(words, patterns):
            covered[start:end] = [True] * (end - start)
    order = range(len(words)) if forward else range(len(words) - 1, -1, -1)
    found: set[str] = set()
    for index in order:
        if not covered[index]:
            break
        if named[index]:
            found.add(named[index])
    return found.pop() if len(found) == 1 else None


@dataclass(frozen=True)
class Composition:
    """A main fabric's fibres as stated: ``(("wool", 0.7), ("polyamide", 0.3))``."""

    fibres: tuple[tuple[str, float], ...]

    @property
    def stated(self) -> float:
        """How much of the fabric the label accounts for (1.0 when complete)."""
        return sum(share for _, share in self.fibres)

    @property
    def complete(self) -> bool:
        return self.stated >= _COMPLETE

    def natural_range(self) -> tuple[float, float]:
        """The natural share as (lowest, highest) the label allows."""
        natural = sum(share for name, share in self.fibres if KINDS.get(name) == NATURAL)
        if self.complete:
            share = natural / self.stated
            return share, share
        return natural, natural + (1.0 - self.stated)

    def describe(self) -> str:
        """``70% wool, 30% polyamide``; a partial label says what it leaves out."""
        text = ", ".join(f"{share * 100:.4g}% {name}" for name, share in self.fibres)
        return text if self.complete else f"{text} (rest not stated)"

    def as_materials(self) -> dict[str, float]:
        """In ``Product.materials`` form."""
        return {name: share for name, share in self.fibres}


def from_materials(materials: dict[str, float] | None) -> Composition | None:
    """A ``Product.materials`` mapping read back as a composition (None when empty)."""
    fibres = tuple((str(k), float(v)) for k, v in (materials or {}).items() if v and v > 0)
    return Composition(fibres) if fibres else None


def fabric_check(composition: Composition | None, minimum: float) -> str:
    """``pass``, ``fail`` or ``unknown`` against a natural-fibre minimum (0..1)."""
    if composition is None:
        return UNKNOWN
    low, high = composition.natural_range()
    if low + _EPSILON >= minimum:
        return PASS
    if high + _EPSILON < minimum:
        return FAIL
    return UNKNOWN


def plain_text(html: str) -> str:
    """Markup as text, one line per block, entities decoded."""
    text = re.sub(r"(?i)<\s*(?:br|/p|/li|/div|/tr|/h\d)\b[^>]*>", "\n", str(html or ""))
    return unescape(_TAG.sub(" ", text))


def _clean(text: str) -> str:
    return (
        str(text or "")
        .replace("\u00a0", " ")
        .replace("\u202f", " ")
        .replace("％", "%")
    )


def _tail(gap: str) -> str:
    """The words just before a list: after the last break, at most ``LABEL_WINDOW`` long."""
    cut = 0
    for match in _HARD_BREAK.finditer(gap):
        cut = match.end()
    return gap[cut:][-LABEL_WINDOW:]


def _phrase_after(text: str, end: int, limit: int) -> str:
    window = text[end:limit]
    stop = _HARD_BREAK.search(window)
    return window[: stop.start()] if stop else window


def _phrase_before(text: str, floor: int, start: int) -> str:
    window = text[floor:start]
    cut = 0
    for match in _HARD_BREAK.finditer(window):
        cut = match.end()
    return window[cut:]


def _split_complete(pairs: list[tuple[str, float]]) -> list[list[tuple[str, float]]]:
    """Cut a list where its shares complete 100%, so a shell and a lining come apart."""
    parts: list[list[tuple[str, float]]] = [[]]
    total = 0.0
    for name, share in pairs:
        if total >= _COMPLETE:
            parts.append([])
            total = 0.0
        parts[-1].append((name, share))
        total += share
    return [p for p in parts if p]


def _merge(pairs: list[tuple[str, float]]) -> tuple[tuple[str, float], ...]:
    merged: dict[str, float] = {}
    for name, share in pairs:
        merged[name] = merged.get(name, 0.0) + share
    return tuple(merged.items())


def read_composition(text: str) -> Composition | None:
    """The main fabric's composition stated in ``text``, or None when it states none."""
    clean = _clean(text)
    tokens = [
        (m.start(), m.end(), float(m.group(1).replace(",", ".")))
        for m in _PERCENT.finditer(clean)
    ]
    # A composition share is never negative: "-30% wool coats" is a discount.
    tokens = [t for t in tokens if 0 < t[2] <= 100 and not _MINUS.search(clean[max(0, t[0] - 2):t[0]])]
    if not tokens:
        return None

    # Group the percentages into lists, each with the label written before it.
    runs: list[tuple[str, list[tuple[int, int, float]]]] = []
    previous_end = 0
    for start, end, value in tokens:
        gap = clean[previous_end:start]
        label = _label(_tail(gap))
        if not runs or label or len(gap) > MAX_GAP:
            runs.append((label, []))
        runs[-1][1].append((start, end, value))
        previous_end = end

    for label, run in runs:
        if label == "part":
            continue
        pairs = _pairs(clean, run)
        if not pairs:
            continue
        main = _split_complete(pairs)[0]
        return Composition(_merge(main))
    return None


def _pairs(text: str, run: list[tuple[int, int, float]]) -> list[tuple[str, float]]:
    """(fibre, share) pairs of one list, read "70% wool" or "wool 70%" as the list is written."""
    after: list[str | None] = []
    before: list[str | None] = []
    for index, (start, end, _) in enumerate(run):
        limit = run[index + 1][0] if index + 1 < len(run) else min(len(text), end + MAX_PHRASE)
        floor = run[index - 1][1] if index else max(0, start - MAX_PHRASE)
        after.append(_fibre(_phrase_after(text, end, limit), forward=True))
        before.append(_fibre(_phrase_before(text, floor, start), forward=False))
    hits_after = sum(name is not None for name in after)
    hits_before = sum(name is not None for name in before)
    names = after if hits_after >= hits_before else before
    return [
        (name, value / 100.0)
        for name, (_, _, value) in zip(names, run)
        if name is not None
    ]


def fibres_named(text: str) -> frozenset[str]:
    """The fibres a phrase names anywhere in it ("wool jumper" → {"wool"}), in any language."""
    words = _WORD.findall(fold(text))
    return frozenset(
        name for name, patterns in _FIBRE_PATTERNS.items()
        if KINDS[name] != OTHER and _spans(words, patterns)
    )
