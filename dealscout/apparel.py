"""Clothing listings: what a garment is, how it is sized, its fabric and its branding.

The boots collectors read EU shoe sizes and nothing else: a size table of S/M/L, a suit's
48/50 or a waist and length is "not a size system we can read" there, rightly for boots.
Clothes need their own reading, so this module turns a page into ``Product`` rows for the
wardrobe judge (``dealscout.wardrobe``):

* **Category** from the shop's product type, the title or its tags, in English, Latvian,
  Russian, German, French and Italian. The keys are the wardrobe's categories, the same
  as the size categories in the household bot.
* **Sizes as clothes are sized**: letters (``M``, ``M-L``), numbers (``50``, ``42,5``), a
  waist and length (``W32 L34``, ``32/34``) and one size. :func:`size_matches` compares a
  person's size with a shop's label; ``Product.size_offers`` keeps each size's own price
  beside its own stock, as on the boots side.
* **Fabric** from the product's own text (``dealscout.composition``), never from a listing
  page's text, which belongs to every product on it.
* **Branding**: a big logo, a wordmark or a monogram named in the title or the
  description (:func:`big_logo`). A "small embroidered logo" is not one.

Readers: Shopify ``products.json`` (and a product's ``.js``), schema.org ld+json on a
listing or a product page, and, as fallbacks, the engine's tile and product-page readers.
Every reader is pure: give it a string, get products.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from .collector.htmlproduct import parse_html_product
from .collector.links import parse_html_links
from .collector.ldjson import parse_ldjson_links
from .collector.tiles import parse_product_tiles
from .composition import fold, plain_text, read_composition
from .models import Product, SizeOffer

CATEGORIES = (
    "tee", "shirt_casual", "shirt_formal", "knitwear", "jacket", "trousers", "outerwear",
    "shoes", "accessory", "dress", "skirt", "top",
)

# Keywords per category. Multi-word phrases are matched before single words, so "dress
# shirt" is a formal shirt and "shirt dress" a dress. A "*" ending any word of a phrase
# matches that word's endings ("lietišķ* krekl*" is "lietišķais krekls" and "lietišķie krekli").
_STRONG: dict[str, tuple[str, ...]] = {
    "dress": (
        "dress", "dresses", "shirt dress", "t shirt dress", "knit dress", "gown",
        "kleita*", "плать*", "kleid", "kleider", "robe", "robes", "abito", "abiti", "vestito",
    ),
    "skirt": ("skirt", "skirts", "svārk*", "юбк*", "röcke", "jupe", "jupes", "gonna", "gonne"),
    "top": ("blouse", "blouses", "camisole", "blūz*", "блуз*", "bluse", "blusen", "chemisier", "blusa", "camicetta"),
    "outerwear": (
        "coat", "coats", "overcoat", "parka", "parkas", "puffer", "anorak", "trench", "raincoat",
        "gilet", "down jacket", "winter jacket", "padded jacket", "quilted jacket", "puffer jacket",
        "mētel*", "jaka", "jakas", "ziemas jaka", "пальто", "куртк*", "пуховик*", "парк*", "плащ*",
        "mantel", "mäntel", "daunenjacke", "winterjacke", "steppjacke", "manteau", "doudoune",
        "cappotto", "piumino", "giubbotto",
    ),
    "jacket": (
        "jacket", "jackets", "blazer", "blazers", "sport coat", "suit jacket", "suit",
        "žaket*", "pidžak*", "uzvalk*", "пиджак*", "жакет*", "блейзер*", "костюм*",
        "sakko", "jacke", "blouson", "veste", "giacca", "blazer",
    ),
    "knitwear": (
        "knitwear", "jumper", "jumpers", "sweater", "sweaters", "pullover", "pullovers",
        "cardigan", "cardigans", "sweatshirt", "sweatshirts", "hoodie", "hoodies", "hoody",
        "turtleneck", "roll neck", "rollneck",
        "džemper*", "svīter*", "kardigān*", "trikotāž*",
        "свитер*", "джемпер*", "кардиган*", "пуловер*", "водолазк*", "худи", "свитшот*", "толстовк*",
        "strickjacke", "strickpullover", "kapuzenpullover", "gilet maille", "maglione", "maglia",
        "felpa", "cardigan",
    ),
    "shirt_formal": (
        "dress shirt", "dress shirts", "formal shirt", "formal shirts", "business shirt",
        "business shirts", "smart shirt", "smart shirts", "lietišķ* krekl*",
        "formāl* krekl*", "классическ* рубашк*", "делов* рубашк*", "businesshemd",
        "chemise habillée", "camicia elegante",
    ),
    "shirt_casual": (
        "shirt", "shirts", "overshirt", "overshirts", "polo", "polos", "polo shirt",
        "krekl*", "рубашк*", "рубах*", "поло", "hemd", "hemden", "chemise", "chemises",
        "camicia", "camicie",
    ),
    "tee": (
        "t shirt", "t shirts", "tshirt", "tshirts", "tee", "tees", "henley", "t krekl*",
        "футболк*", "tee shirt", "maglietta", "magliette",
    ),
    "trousers": (
        "trousers", "pants", "chinos", "chino", "jeans", "slacks", "joggers", "shorts",
        "suit trousers", "suit pants", "dress trousers", "dress pants",
        "bikses", "bikš*", "džins*", "брюк*", "штан*", "джинс*", "шорт*",
        "hose", "hosen", "pantalon", "pantalons", "pantaloni", "jean",
    ),
    "shoes": (
        "shoes", "shoe", "sneakers", "sneaker", "trainers", "boots", "boot", "loafers", "loafer",
        "derbies", "derby shoes", "oxford shoes", "dress shoes", "brogues", "sandals", "espadrilles",
        "apavi", "kurpes", "zābak*", "botas", "kedas", "обувь", "ботинк*", "кроссовк*", "туфл*",
        "сапог*", "кед*", "лофер*", "schuhe", "stiefel", "chaussures", "baskets", "bottes",
        "mocassins", "scarpe", "stivali", "mocassini",
    ),
    "accessory": (
        "scarf", "scarves", "hat", "hats", "beanie", "cap", "gloves", "belt", "belts", "tie",
        "ties", "socks", "wallet", "bag",
        "šall*", "cepur*", "cimd*", "jost*", "kaklasait*", "шарф*", "шапк*", "перчатк*", "ремен*",
        "ремн*", "галстук*", "носк*", "schal", "mütze", "handschuhe", "gürtel", "krawatte",
        "écharpe", "bonnet", "gants", "ceinture", "cravate", "sciarpa", "berretto", "guanti",
        "cintura", "cravatta",
    ),
}
# Words that hint at a category only when nothing stronger is named ("Merino Knit").
_WEAK: dict[str, tuple[str, ...]] = {
    "knitwear": (
        "knit", "knitted", "crewneck", "crew neck", "v neck", "zip neck", "half zip", "quarter zip",
        "pull", "sweat",  # French for a jumper and a sweatshirt; English "pull-on", "sweat shorts"
    ),
    "top": ("top", "tops", "topi", "топ", "tank"),
}
# When several categories are named, the first in this order wins: "knitted dress" is a
# dress, a "shirt jacket" a jacket, "boot-cut jeans" trousers.
_PRIORITY = (
    "dress", "skirt", "outerwear", "jacket", "knitwear", "shirt_formal", "shirt_casual",
    "tee", "top", "trousers", "shoes", "accessory",
)

_WORD = re.compile(r"[^\W\d_]+")


Pattern = tuple[tuple[str, bool], ...]  # each word, folded, and whether it is a stem


def _compile(table: dict[str, tuple[str, ...]]) -> dict[str, list[Pattern]]:
    return {
        key: [tuple((fold(word.rstrip("*")), word.endswith("*")) for word in phrase.split()) for phrase in words]
        for key, words in table.items()
    }


_STRONG_PATTERNS = _compile(_STRONG)
_WEAK_PATTERNS = _compile(_WEAK)


def _named(words: list[str], patterns: dict[str, list[Pattern]]) -> dict[str, int]:
    """category → length of its longest phrase found in ``words``."""
    found: dict[str, int] = {}
    for key, phrases in patterns.items():
        for parts in phrases:
            size = len(parts)
            for start in range(len(words) - size + 1):
                if all(
                    words[start + i].startswith(part) if stem else words[start + i] == part
                    for i, (part, stem) in enumerate(parts)
                ):
                    found[key] = max(found.get(key, 0), size)
    return found


def _classify(text: str, patterns: dict[str, list[Pattern]]) -> str:
    words = _WORD.findall(fold(text))
    named = _named(words, patterns) if words else {}
    if not named:
        return ""
    longest = max(named.values())
    if longest > 1:
        # A named phrase ("dress shirt", "down jacket") outranks a single word in it.
        named = {k: v for k, v in named.items() if v == longest}
    return next(key for key in _PRIORITY if key in named)


def classify(title: str, kind: str = "", tags: tuple[str, ...] = ()) -> str:
    """The wardrobe category of a garment, or "" when nothing names one.

    The shop's own product type is asked first, then the title, then its tags; a weak hint
    ("knit", "top") is used only when none of them names a category outright.
    """
    for patterns, order in ((_STRONG_PATTERNS, (kind, title)), (_WEAK_PATTERNS, (title, kind))):
        for text in (*order, " ".join(tags)):
            found = _classify(text, patterns)
            if found:
                return found
    return ""


# ── branding ────────────────────────────────────────────────────────
_BIG_LOGO = tuple(
    fold(p) for p in (
        "big logo", "large logo", "oversized logo", "maxi logo", "logo print", "printed logo",
        "all over logo", "allover logo", "all over print", "logo tape", "logo band",
        "logo graphic", "graphic logo", "bold branding", "big pony", "monogram", "wordmark",
        "liels logo", "lielu logo", "logo apdruk", "monogramm", "большой логотип",
        "крупный логотип", "принт с логотипом", "логотип по всей", "монограмм", "logoprint",
        "logodruck", "logostreifen", "großes logo", "grosses logo", "monogramme", "grand logo",
        "logo imprimé", "monogramma", "logo grande", "stampa logo", "maxi logo",
    )
)
_LOGO_WORD = re.compile(r"(?<![\w])(?:logo\w*|логотип\w*|лого)(?![\w])")
_SMALL_BEFORE = re.compile(
    r"(?:small|tiny|mini|discreet|subtle|tonal|embroidered|chest|mazs|maz[aā]|neliel\w*|izš[uū]t\w*"
    r"|маленьк\w*|небольш\w*|вышит\w*|тонов\w*|klein\w*|dezent\w*|gestickt\w*|petit\w*|discr[eè]t\w*"
    r"|brod[eé]\w*|piccol\w*|ricamat\w*)\s+$"
)
_NO_LOGO = re.compile(
    r"(?:logo[\s-]?free|no logos?|without (?:a )?logo|unbranded|bez logo|без логотип\w*|ohne logo"
    r"|sans logo|senza logo)"
)


def big_logo(title: str, description: str = "") -> str:
    """The words that make a garment's branding big, or "" when none are stated.

    In the description only an explicit phrase counts ("logo print", "monogram"); a bare
    "logo" there is usually the small embroidered kind. In the title a bare "logo" does
    count: "Logo T-shirt" is sold on its logo.
    """
    for text, bare_counts in ((title, True), (description, False)):
        folded = " ".join(fold(text).replace("-", " ").split())
        if not folded or _NO_LOGO.search(folded):
            continue
        for phrase in _BIG_LOGO:
            if phrase in folded:
                return phrase
        if bare_counts:
            for match in _LOGO_WORD.finditer(folded):
                if not _SMALL_BEFORE.search(folded[: match.start()]):
                    return match.group(0)
    return ""


# ── sizes ───────────────────────────────────────────────────────────
ONE_SIZE = "*"
_LETTERS = {
    "xxxs": "xxxs", "3xs": "xxxs", "xxs": "xxs", "2xs": "xxs", "xs": "xs", "s": "s", "m": "m",
    "l": "l", "xl": "xl", "xxl": "xxl", "2xl": "xxl", "xxxl": "xxxl", "3xl": "xxxl",
    "xxxxl": "xxxxl", "4xl": "xxxxl", "small": "s", "medium": "m", "large": "l",
    "xlarge": "xl", "xxlarge": "xxl", "extra small": "xs", "extra large": "xl",
}
_ONE_SIZE = (
    "one size", "onesize", "os", "o s", "uni", "unisize", "universal", "universals", "default title",
    "единыи размер", "один размер", "einheitsgroße", "einheitsgrosse", "taille unique", "tu",
    "taglia unica",
)
_SYSTEMS = ("eu", "it", "fr", "de", "int")  # all read as the EU number
_FOREIGN = ("uk", "us", "jp")  # kept as part of the size: UK 10 is not EU 10
_FRACTIONS = {"½": ".5", "⅓": ".33", "⅔": ".67", " 1/2": ".5", " 1/3": ".33", " 2/3": ".67"}
_NUMBER = re.compile(r"\d{1,3}(?:\.\d{1,2})?")
_WAIST_LENGTH = re.compile(r"^w?\s*(\d{2})\s*(?:/|x|l|\s)\s*l?\s*(\d{2})$")
_WAIST = re.compile(r"^w\s*(\d{2})$")


def _number(text: str) -> str:
    value = float(text)
    return f"{value:g}" if value != int(value) else str(int(value))


def size_keys(label: str, category: str = "") -> frozenset[str]:
    """What a size label covers, as comparable keys.

    ``M-L`` → {m, l}; ``EU 50`` → {50}; ``W32/L34`` → {w32l34, w32}; ``UK 10`` → {uk10};
    one size → {"*"}. Unreadable labels give no keys.
    """
    text = fold(str(label or "")).strip()
    for glyph, decimal in _FRACTIONS.items():
        text = text.replace(glyph, decimal)
    text = re.sub(r"(\d),(\d)", r"\1.\2", text)
    text = re.sub(r"\b(eu|it|fr|de|int|uk|us|jp)(?=\d)", r"\1 ", text)
    text = " ".join(text.replace("-", " ").replace("–", " ").replace("/", " / ").split())
    if text.replace(" / ", " ") in _ONE_SIZE or text.replace(" / ", "/") in ("o/s", "t/u"):
        return frozenset({ONE_SIZE})
    text = re.sub(r"\b(?:size|sizes|izmers|размер|grosse|taille|taglia)\b", " ", text)
    text = re.sub(r"\bx\s+large\b", "xlarge", re.sub(r"\bxx\s+large\b", "xxlarge", text))
    text = " ".join(text.split())
    if not text:
        return frozenset()
    words = text.split()
    foreign = next((w for w in words if w in _FOREIGN), "")
    if foreign:
        rest = "".join(w for w in words if w != foreign and w != "/")
        return frozenset({foreign + rest}) if rest else frozenset()
    if words[0] in _SYSTEMS:
        text = " ".join(words[1:])
    if not text:
        return frozenset()
    compact = text.replace(" ", "")
    waist = _WAIST.match(compact)
    if waist:
        return frozenset({f"w{waist.group(1)}"})
    pair = _WAIST_LENGTH.match(text) or _WAIST_LENGTH.match(compact)
    trousers = category == "trousers" or compact.startswith("w")
    if pair and trousers:
        w, length = pair.group(1), pair.group(2)
        return frozenset({f"w{w}l{length}", f"w{w}"})
    keys: set[str] = set()
    for part in re.split(r"\s*/\s*|\s+|\(|\)", text):
        part = part.strip()
        if not part:
            continue
        if part in _LETTERS:
            keys.add(_LETTERS[part])
        elif _NUMBER.fullmatch(part):
            keys.add(_number(part))
    if not keys and text in _LETTERS:
        keys.add(_LETTERS[text])
    return frozenset(keys)


_FULL_PAIR = re.compile(r"^w\d+l\d+$")


def size_matches(wanted: str, offered: str, category: str = "") -> bool:
    """True when a shop's size label covers a person's size (or is one size).

    A waist and length must both agree when both sides state them; a label that gives only
    the waist matches on the waist.
    """
    have = size_keys(offered, category)
    if ONE_SIZE in have:
        return True
    want = size_keys(wanted, category)
    full_want = {k for k in want if _FULL_PAIR.match(k)}
    full_have = {k for k in have if _FULL_PAIR.match(k)}
    if full_want and full_have:
        return bool(full_want & full_have)
    return bool(want & have)


def matching_offers(product: Product, wanted: str) -> list[SizeOffer]:
    return [o for o in product.size_offers if size_matches(wanted, o.size, product.category)]


def price_for_size(product: Product, wanted: str) -> Product:
    """``product`` priced for the wanted size: that size's own price, in stock first.

    Unchanged when the shop prices no size on its own or does not make the size.
    """
    mine = matching_offers(product, wanted)
    if not mine:
        return product
    pick = min([o for o in mine if o.available] or mine, key=lambda o: (o.price, o.size))
    was = pick.reference_price
    return replace(
        product, price=pick.price, reference_price=was if was and was > pick.price else None,
        priced_size=pick.size,
    )


# ── readers ─────────────────────────────────────────────────────────
@dataclass(frozen=True)
class PageReading:
    """What one page said: its platform, its priced products, and its currency."""

    platform: str  # "shopify" | "ld+json" | "tiles" | "product page" | ""
    products: tuple[Product, ...] = ()
    currency: str = ""  # "" = the page did not say
    links: int = 0  # product links seen with no price beside them


_SIZE_OPTION = {
    fold(n) for n in (
        "size", "sizes", "größe", "grosse", "taille", "taglia", "talla", "izmērs", "izmers",
        "размер", "maat", "storlek", "størrelse", "koko", "rozmiar", "waist", "collar",
    )
}
_SHOPIFY_MARKERS = ("cdn.shopify.com", "Shopify.shop", "shopify-section", "myshopify.com")
_SHOPIFY_CURRENCY = re.compile(
    r'Shopify\.currency\s*=\s*\{[^}]*?"active"\s*:\s*"([A-Z]{3})"[^}]*?"rate"\s*:\s*"?([\d.]+)'
)
_META_CURRENCY = re.compile(
    r'(?:property="(?:og|product):price:currency"|itemprop="priceCurrency")[^>]*content="([A-Z]{3})"'
    r'|content="([A-Z]{3})"[^>]*(?:property="(?:og|product):price:currency"|itemprop="priceCurrency")'
)


_EURO = re.compile(r"\d\s?€|€\s?\d|\d\s?EUR\b")
_OTHER_MONEY = re.compile(r"£\s?\d|US\$|\$\s?\d{1,5}[.,]\d{2}\b|\d\s?(?:GBP|USD)\b")


def _float(value: Any) -> float | None:
    try:
        number = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def is_shopify(html: str) -> bool:
    return any(marker in html for marker in _SHOPIFY_MARKERS)


def page_currency(html: str) -> tuple[str, float | None]:
    """The currency a page prices in and, on Shopify, its rate against the shop's own.

    A Shopify shop shows prices converted for the visitor's market (rate ≠ 1); its
    ``products.json`` stays in the shop's base currency, so it is only read as the page's
    currency when the rate is 1.
    """
    found = _SHOPIFY_CURRENCY.search(html)
    if found:
        return found.group(1), _float(found.group(2))
    meta = _META_CURRENCY.search(html)
    if meta:
        return meta.group(1) or meta.group(2), None
    return "", None


def shopify_json_url(url: str) -> str:
    """The JSON a Shopify collection or product page offers, or "" for any other page."""
    parts = urlsplit(url)
    segments = [s for s in parts.path.split("/") if s]
    for index, segment in enumerate(segments[:-1]):
        handle = segments[index + 1]
        prefix = "/".join(segments[:index])
        base = f"/{prefix}" if prefix else ""
        if segment == "collections" and index + 2 == len(segments):
            return urlunsplit((parts.scheme, parts.netloc, f"{base}/collections/{handle}/products.json", "limit=250", ""))
        if segment == "products" and index + 2 == len(segments):
            return urlunsplit((parts.scheme, parts.netloc, f"{base}/products/{handle.removesuffix('.js')}.js", "", ""))
    return ""


def _garment(
    *, title: str, kind: str, tags: tuple[str, ...], text: str, brand: str, url: str,
    source: str, currency: str, offers: list[SizeOffer], sized: bool, materials_text: str = "",
) -> Product | None:
    prices = [o.price for o in offers]
    if not prices:
        return None
    category = classify(title, kind, tags)
    if category == "shirt_casual" and offers and all(_collar(o.size) for o in offers):
        category = "shirt_formal"
    composition = read_composition(materials_text or text)
    claims = [o.reference_price for o in offers if o.reference_price]
    price = min(prices)
    return Product(
        title=title,
        category=category,
        price=price,
        reference_price=max(claims) if claims and max(claims) > price else None,
        currency=currency or "",
        url=url,
        materials=composition.as_materials() if composition else {},
        has_big_logo=bool(big_logo(f"{title} {' '.join(tags)}", text)),
        brand=brand,
        source=source,
        sizes=frozenset(o.size for o in offers if o.available) if sized else frozenset(),
        sizes_known=sized,
        size_offers=tuple(offers) if sized else (),
    )


def _collar(label: str) -> bool:
    """A shirt size given as a collar: 37–46 cm, or 14–18 inches."""
    keys = size_keys(label)
    try:
        return bool(keys) and all(37 <= float(k) <= 46 or 14 <= float(k) <= 18.5 for k in keys)
    except ValueError:
        return False


def _shopify_offers(node: dict, cents: bool) -> tuple[list[SizeOffer], bool]:
    variants = [v for v in node.get("variants") or [] if isinstance(v, dict)]
    options = node.get("options") or []
    names = [fold(o.get("name") if isinstance(o, dict) else o) for o in options]
    index = next((i for i, n in enumerate(names) if n in _SIZE_OPTION), None)
    if index is None and len(variants) == 1 and fold(variants[0].get("title")) == "default title":
        index = -1  # one variant, no size: one size
    by_size: dict[str, list[dict]] = {}
    for variant in variants:
        label = "One size" if index == -1 else str(variant.get(f"option{(index or 0) + 1}") or "").strip()
        if index is None or not label:
            continue
        by_size.setdefault(label, []).append(variant)

    def money(value: Any) -> float | None:
        if cents and isinstance(value, int):
            return value / 100 if value > 0 else None
        return _float(value)

    offers: list[SizeOffer] = []
    for label, rows in by_size.items():
        stocked = [v for v in rows if v.get("available") is not False]
        pool = stocked or rows
        price = min((p for p in (money(v.get("price")) for v in pool) if p), default=None)
        if price is None:
            continue
        claims = [c for c in (money(v.get("compare_at_price")) for v in pool) if c and c > price]
        offers.append(SizeOffer(label, price, bool(stocked), max(claims) if claims else None))
    if offers:
        return offers, True
    prices = [p for p in (money(v.get("price")) for v in variants) if p]
    if not prices:
        return [], False
    return [SizeOffer("", min(prices), any(v.get("available") is not False for v in variants))], False


def read_shopify(payload: str, url: str, currency: str = "") -> list[Product]:
    """Garments from Shopify ``products.json`` or a product's ``.js`` (pure)."""
    try:
        data = json.loads(payload)
    except (TypeError, ValueError):
        return []
    if isinstance(data, dict) and isinstance(data.get("products"), list):
        nodes, cents = data["products"], False
    elif isinstance(data, dict) and isinstance(data.get("variants"), list):
        nodes, cents = [data], "body_html" not in data
    else:
        return []
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    source = parts.netloc.removeprefix("www.")
    products: list[Product] = []
    for node in nodes:
        if not isinstance(node, dict) or not node.get("handle"):
            continue
        vendor = str(node.get("vendor") or "").strip()
        name = str(node.get("title") or "").strip()
        own = not vendor or fold(vendor) in fold(name) or fold(vendor) in fold(source)
        title = name if own else f"{vendor} {name}"
        tags = node.get("tags") or []
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",")]
        offers, sized = _shopify_offers(node, cents)
        garment = _garment(
            title=title, kind=str(node.get("product_type") or node.get("type") or ""),
            tags=tuple(str(t) for t in tags if str(t).strip()),
            text=plain_text(str(node.get("body_html") or node.get("description") or "")),
            brand=vendor, url=f"{origin}/products/{node['handle']}", source=source,
            currency=currency, offers=offers, sized=sized,
        )
        if garment is not None:
            products.append(garment)
    return products


# ── schema.org ld+json ──────────────────────────────────────────────
def _types(node: dict) -> set[str]:
    kind = node.get("@type")
    return {str(k) for k in kind} if isinstance(kind, list) else {str(kind)}


def _ld_nodes(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    found: list[dict] = []

    def walk(data: Any) -> None:
        if isinstance(data, list):
            for item in data:
                walk(item)
        elif isinstance(data, dict):
            if _types(data) & {"Product", "ProductGroup"}:
                found.append(data)
                return
            for key in ("@graph", "itemListElement", "item", "mainEntity"):
                if key in data:
                    walk(data[key])

    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            walk(json.loads(tag.string or tag.get_text() or ""))
        except (TypeError, ValueError):
            continue
    return found


def _ld_offers(raw: Any) -> list[dict]:
    if isinstance(raw, dict):
        inner = raw.get("offers")
        if isinstance(inner, (list, dict)) and "AggregateOffer" in _types(raw):
            return _ld_offers(inner)
        return [raw]
    if isinstance(raw, list):
        return [o for o in raw if isinstance(o, dict)]
    return []


def _ld_stock(offer: dict) -> bool:
    text = fold(str(offer.get("availability") or "")).replace("_", "")
    return not text or "instock" in text or "limitedavailability" in text


def _ld_claim(offer: dict, price: float) -> float | None:
    for spec in _ld_offers(offer.get("priceSpecification")):
        kind = str(spec.get("priceType") or "")
        value = _float(spec.get("price"))
        if value and value > price and ("Strikethrough" in kind or "ListPrice" in kind):
            return value
    listed = _float(offer.get("listPrice"))
    return listed if listed and listed > price else None


def _ld_garment(node: dict, url: str, page_text: str) -> Product | None:
    name = str(node.get("name") or "").strip()
    rows: list[tuple[str, dict]] = [("", o) for o in _ld_offers(node.get("offers"))]
    for variant in node.get("hasVariant") or []:
        if not isinstance(variant, dict):
            continue
        label = str(variant.get("size") or "").strip()
        if not label:
            tail = str(variant.get("name") or "")
            label = tail[len(name):].strip(" -–—:,/") if name and tail.startswith(name) else ""
        rows += [(label, o) for o in _ld_offers(variant.get("offers"))]
    currency = ""
    by_size: dict[str, SizeOffer] = {}
    loose: list[SizeOffer] = []
    for label, offer in rows:
        price = _float(offer.get("price") or offer.get("lowPrice"))
        if price is None:
            continue
        currency = currency or str(offer.get("priceCurrency") or "")
        size = label or str(offer.get("size") or "").strip()
        entry = SizeOffer(size, price, _ld_stock(offer), _ld_claim(offer, price))
        if size and size_keys(size):
            held = by_size.get(size)
            if held is None or (entry.available and not held.available) or (
                entry.available == held.available and entry.price < held.price
            ):
                by_size[size] = entry
        else:
            loose.append(entry)
    offers = list(by_size.values()) or loose
    brand = node.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    link = str(node.get("url") or "").strip()
    material = node.get("material")
    if isinstance(material, list):
        material = " ".join(str(m) for m in material)
    description = plain_text(str(node.get("description") or ""))
    return _garment(
        title=name or url, kind=str(node.get("category") or ""), tags=(),
        text=f"{description}\n{page_text}" if page_text else description,
        brand=str(brand or "").strip(), url=urljoin(url, link) if link else url,
        source=urlsplit(url).netloc.removeprefix("www."), currency=currency,
        offers=offers, sized=bool(by_size), materials_text=str(material or ""),
    )


def read_ldjson(html: str, url: str) -> list[Product]:
    """Garments in a page's schema.org ld+json, on a listing or a product page (pure).

    The page's own text is read for fabric only when the page is about one product: on a
    listing it belongs to every product on it.
    """
    nodes = _ld_nodes(html)
    single = len(nodes) == 1
    page_text = BeautifulSoup(html, "html.parser").get_text("\n", strip=True) if single else ""
    products: list[Product] = []
    seen: set[tuple[str, str]] = set()
    for node in nodes:
        garment = _ld_garment(node, url, page_text)
        if garment is None or (garment.url, garment.title) in seen:
            continue
        seen.add((garment.url, garment.title))
        products.append(garment)
    return products


def _with_garment_facts(product: Product, currency: str, text: str = "") -> Product:
    composition = read_composition(text) if text else None
    return replace(
        product,
        category=classify(product.title),
        currency=currency,
        materials=composition.as_materials() if composition else {},
        has_big_logo=bool(big_logo(product.title)),
        sizes=frozenset() if not product.sizes_known else product.sizes,
    )


def read_page(body: str, url: str, currency: str = "") -> PageReading:
    """Every priced garment a page states, read by the first reader that recognises it.

    ``currency`` is the page's currency when the caller knows it (a Shopify JSON payload
    states none). Pure.
    """
    body = body.removeprefix("\ufeff")
    text = body.lstrip()
    if text.startswith("{"):
        products = read_shopify(body, url, currency)
        return PageReading("shopify" if products else "", tuple(products), currency)
    own, _rate = page_currency(body)
    if not own and _EURO.search(body) and not _OTHER_MONEY.search(body):
        own = "EUR"
    found = read_ldjson(body, url)
    if found:
        currency_of = {p.currency for p in found if p.currency}
        return PageReading("ld+json", tuple(found), own or (currency_of.pop() if len(currency_of) == 1 else ""))
    tiles = parse_product_tiles(body, url, "")
    if tiles:
        return PageReading("tiles", tuple(_with_garment_facts(p, own) for p in tiles), own)
    single = parse_html_product(body, url, "")
    if single is not None:
        page_text = BeautifulSoup(body, "html.parser").get_text("\n", strip=True)
        return PageReading("product page", (_with_garment_facts(single, own, page_text),), own)
    links = parse_ldjson_links(body, url) or parse_html_links(body, url)
    return PageReading("", (), own, links=len(links))


def enrich(product: Product, html: str) -> Product:
    """``product`` with the fabric, sizes and branding its own page states (pure).

    Only adds what the listing left unknown; a known value is never replaced.
    """
    found = read_ldjson(html, product.url)
    page = found[0] if len(found) == 1 else None
    materials = product.materials
    if not materials:
        if page is not None and page.materials:
            materials = page.materials
        else:
            composition = read_composition(BeautifulSoup(html, "html.parser").get_text("\n", strip=True))
            materials = composition.as_materials() if composition else {}
    updates: dict[str, Any] = {"materials": materials}
    if page is not None:
        if not product.sizes_known and page.sizes_known:
            updates.update(sizes=page.sizes, sizes_known=True, size_offers=page.size_offers)
        if not product.has_big_logo and page.has_big_logo:
            updates["has_big_logo"] = True
        if not product.currency and page.currency:
            updates["currency"] = page.currency
    return replace(product, **updates)
