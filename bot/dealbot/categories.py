"""Clothing size categories, named in English, Latvian and Russian.

Engine categories mirror ``config.example.yaml`` (its ``sizes:`` and ``deal:`` bands), so a size
set in chat lines up with the engine's price bands. Bot-only categories (dress, skirt, top)
exist because the household includes someone who wears them. The config has no deal bands for
them yet; the private wardrobe run prices them from a need's max price instead.

``tests/bot/test_bot_categories.py`` fails when the config gains a category the bot cannot name.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from .text import fold


@dataclass(frozen=True)
class Category:
    key: str
    names: Mapping[str, str]  # display name per language
    aliases: tuple[str, ...]  # natural forms people type; folded when indexed
    engine: bool = True  # also a category in the engine's config


CATEGORIES: tuple[Category, ...] = (
    Category(
        "tee",
        {"en": "T-shirts", "lv": "T-krekli", "ru": "футболки"},
        (
            "tee", "tees", "t-shirt", "t-shirts", "tshirt", "tshirts", "t shirt", "t shirts",
            "t-krekls", "t-krekla", "t-kreklu", "t-krekli", "t-kreklam", "t krekls",
            "футболка", "футболки", "футболку", "футболок", "футболке",
        ),
    ),
    Category(
        "shirt_casual",
        {"en": "Casual shirts", "lv": "Krekli", "ru": "рубашки"},
        (
            "shirt", "shirts", "casual shirt", "casual shirts",
            "krekls", "krekla", "kreklu", "krekli", "kreklam", "ikdienas krekls",
            "ikdienas krekla",
            "рубашка", "рубашки", "рубашку", "рубашек", "рубашке", "повседневная рубашка",
            "повседневной рубашки",
        ),
    ),
    Category(
        "shirt_formal",
        {"en": "Formal shirts (collar)", "lv": "Formālie krekli (apkakle)",
         "ru": "классические рубашки (воротник)"},
        (
            "formal shirt", "formal shirts", "dress shirt", "dress shirts", "business shirt",
            "collar",
            "formāls krekls", "formālais krekls", "formālā krekla", "lietišķais krekls",
            "lietišķā krekla", "apkakle", "apkakles",
            "классическая рубашка", "классической рубашки", "деловая рубашка",
            "деловой рубашки", "воротник", "воротника",
        ),
    ),
    Category(
        "knitwear",
        {"en": "Knitwear", "lv": "Džemperi", "ru": "трикотаж"},
        (
            "knitwear", "knit", "knits", "jumper", "jumpers", "sweater", "sweaters", "pullover",
            "cardigan",
            "džemperis", "džempera", "džemperi", "džemperu", "džemperim", "svīteris",
            "svītera", "trikotāža", "trikotāžas", "kardigāns", "kardigāna",
            "свитер", "свитера", "свитеров", "джемпер", "джемпера", "кофта", "кофты", "кофту",
            "трикотаж", "трикотажа", "кардиган", "кардигана", "пуловер", "пуловера",
        ),
    ),
    Category(
        "jacket",
        {"en": "Jackets / blazers", "lv": "Žaketes", "ru": "пиджаки"},
        (
            "jacket", "jackets", "blazer", "blazers", "suit jacket", "sport coat", "suit",
            "žakete", "žaketes", "žaketi", "žaketei", "pidžaks", "pidžaka", "uzvalks",
            "uzvalka",
            "пиджак", "пиджака", "жакет", "жакета", "блейзер", "блейзера", "костюм", "костюма",
        ),
    ),
    Category(
        "trousers",
        {"en": "Trousers", "lv": "Bikses", "ru": "брюки"},
        (
            "trousers", "pants", "chinos", "jeans", "slacks",
            "bikses", "bikšu", "biksēm", "džinsi", "džinsu",
            "брюки", "брюк", "штаны", "штанов", "джинсы", "джинсов",
        ),
    ),
    Category(
        "outerwear",
        {"en": "Outerwear", "lv": "Virsdrēbes", "ru": "верхняя одежда"},
        (
            "outerwear", "coat", "coats", "overcoat", "parka", "puffer", "winter jacket",
            "virsdrēbes", "virsdrēbju", "mētelis", "mēteļa", "mēteli", "jaka", "jakas", "jaku",
            "ziemas jaka", "ziemas jakas", "parkas",
            "верхняя одежда", "верхней одежды", "пальто", "куртка", "куртки", "куртку",
            "курток", "парка", "парки", "пуховик", "пуховика",
        ),
    ),
    Category(
        "shoes",
        {"en": "Shoes", "lv": "Apavi", "ru": "обувь"},
        (
            "shoes", "shoe", "footwear", "sneakers", "trainers", "boots", "boot",
            "apavi", "apavu", "apaviem", "kurpes", "kurpju", "zābaki", "zābaku", "botas",
            "botu", "kedas", "kedu",
            "обувь", "обуви", "ботинки", "ботинок", "кроссовки", "кроссовок", "туфли",
            "туфель", "сапоги", "сапог",
        ),
    ),
    Category(
        "accessory",
        {"en": "Accessories", "lv": "Aksesuāri", "ru": "аксессуары"},
        (
            "accessory", "accessories", "belt", "belts", "hat", "hats", "gloves", "scarf",
            "aksesuāri", "aksesuāru", "aksesuārs", "josta", "jostas", "cepure", "cepures",
            "cimdi", "cimdu", "šalle", "šalles",
            "аксессуар", "аксессуары", "аксессуаров", "ремень", "ремня", "шапка", "шапки",
            "перчатки", "перчаток", "шарф", "шарфа",
        ),
    ),
    Category(
        "dress",
        {"en": "Dresses", "lv": "Kleitas", "ru": "платья"},
        (
            "dress", "dresses",
            "kleita", "kleitas", "kleitu", "kleitai",
            "платье", "платья", "платьев",
        ),
        engine=False,
    ),
    Category(
        "skirt",
        {"en": "Skirts", "lv": "Svārki", "ru": "юбки"},
        (
            "skirt", "skirts",
            "svārki", "svārku", "svārkiem",
            "юбка", "юбки", "юбку", "юбок",
        ),
        engine=False,
    ),
    Category(
        "top",
        {"en": "Tops / blouses", "lv": "Topi / blūzes", "ru": "топы / блузки"},
        (
            "top", "tops", "blouse", "blouses",
            "blūze", "blūzes", "blūzi", "blūzei", "topa", "topi",
            "блузка", "блузки", "блузку", "блузок", "блуза", "блузы", "топ", "топа",
        ),
        engine=False,
    ),
)

_BY_KEY = {category.key: category for category in CATEGORIES}


def _index() -> dict[str, str]:
    index: dict[str, str] = {}
    for category in CATEGORIES:
        for name in (category.key, category.key.replace("_", " "), *category.aliases):
            alias = fold(name)
            owner = index.setdefault(alias, category.key)
            if owner != category.key:
                raise ValueError(f"category alias {name!r} is claimed twice")
    return index


_BY_ALIAS = _index()
# Longest first, so "dress shirt" is a formal shirt rather than a dress followed by "shirt".
_ALIAS_RE = re.compile(
    r"(?<![\w-])(?:"
    + "|".join(re.escape(a) for a in sorted(_BY_ALIAS, key=len, reverse=True))
    + r")(?![\w-])"
)


def get(key: str) -> Category | None:
    return _BY_KEY.get(key)


def resolve(word: str) -> str | None:
    """The category key for a key or alias typed on its own, e.g. 'apavi' → 'shoes'."""
    return _BY_ALIAS.get(fold(" ".join(word.split())))


def find(folded_text: str) -> tuple[str, int, int] | None:
    """The first (longest-at-position) category alias in already-folded text: (key, start, end)."""
    match = _ALIAS_RE.search(folded_text)
    if not match:
        return None
    return _BY_ALIAS[match.group(0)], match.start(), match.end()


def label(key: str, language: str) -> str:
    category = _BY_KEY.get(key)
    if category is None:
        return key
    return category.names.get(language) or category.names["en"]


def engine_keys() -> frozenset[str]:
    return frozenset(c.key for c in CATEGORIES if c.engine)


def keys() -> tuple[str, ...]:
    return tuple(c.key for c in CATEGORIES)
