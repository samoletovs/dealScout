"""One household member's profile: brands, an avoid list, sizes, needs and watched pages.

Every mutation reports exactly what moved, so the chat can say "added Sunspel; COS was already
there" instead of a vague "done". A silent or partial edit to someone's saved profile is
indistinguishable from a bug.

Favourites and the avoid list are mutually exclusive: liking a brand you were avoiding moves it,
and the reply says so. Brand names keep the spelling the person typed and compare
case- and diacritic-insensitively.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from . import categories
from .fields import clean_size
from .text import fold

SCHEMA_VERSION = 1
MAX_BRANDS = 60
MAX_AVOID = 60
MAX_NEEDS = 30
MAX_PAGES = 30
MAX_MUTED = 30
MAX_BRAND_CHARS = 40
MAX_ITEM_CHARS = 80
MAX_NOTE_CHARS = 80
MAX_URL_CHARS = 500

_EDGE = " \t\"'«»“”„‘’`,;:!?()[]{}<>"
# Words that are glue in a sentence, never a brand on their own.
_NOT_A_BRAND = {
    fold(word)
    for word in (
        "and", "or", "the", "a", "an", "it", "this", "that", "them", "please", "thanks",
        "brand", "brands", "favourite", "favourites", "favorite", "favorites", "list",
        "un", "vai", "lūdzu", "paldies", "zīmols", "zīmolu", "zīmoli", "zīmolus", "izlase",
        "izlasei",
        "и", "или", "пожалуйста", "спасибо", "бренд", "бренды", "бренда", "избранное",
    )
}
_URLISH = re.compile(r"(?:://|^www\.|@)", re.IGNORECASE)


def _tidy(text: str, limit: int) -> str:
    cleaned = " ".join(str(text or "").split()).strip(_EDGE)
    # A final dot is sentence punctuation ("add COS.") unless the name is an abbreviation
    # that is full of dots anyway ("A.P.C.").
    while cleaned.endswith(".") and "." not in cleaned[:-1]:
        cleaned = cleaned[:-1].rstrip(_EDGE)
    cleaned = cleaned.lstrip(".").strip(_EDGE)
    return cleaned if len(cleaned) <= limit else ""


def clean_brand(name: str) -> str | None:
    """A brand name as typed, or None if it cannot be one (empty, a URL, a filler word…)."""
    text = _tidy(name, MAX_BRAND_CHARS)
    if not text or _URLISH.search(text) or not any(ch.isalnum() for ch in text):
        return None
    if fold(text) in _NOT_A_BRAND:
        return None
    return text


def clean_item(text: str) -> str | None:
    """A needed item ("wool jumper"), 2–80 characters with at least one letter."""
    cleaned = _tidy(text, MAX_ITEM_CHARS)
    if len(cleaned) < 2 or not any(ch.isalpha() for ch in cleaned):
        return None
    return cleaned


def clean_note(text: str) -> str:
    return " ".join(str(text or "").split())[:MAX_NOTE_CHARS].strip()


def _key(name: str) -> str:
    return fold(name)


@dataclass
class Need:
    item: str
    size: str = ""
    max_price: float | None = None
    deadline: str = ""  # ISO date, "" = none stated
    added: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "item": self.item,
            "size": self.size,
            "max_price": self.max_price,
            "deadline": self.deadline,
            "added": self.added,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Need | None:
        item = clean_item(str(data.get("item") or ""))
        if not item:
            return None
        price = data.get("max_price")
        try:
            max_price = float(price) if price not in (None, "") else None
        except (TypeError, ValueError):
            max_price = None
        return cls(
            item=item,
            size=clean_size(str(data.get("size") or "")) or "",
            max_price=max_price,
            deadline=str(data.get("deadline") or "")[:10],
            added=str(data.get("added") or ""),
        )


@dataclass
class Page:
    url: str
    note: str = ""
    added: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"url": self.url, "note": self.note, "added": self.added}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Page | None:
        url = str(data.get("url") or "").strip()
        if not url or len(url) > MAX_URL_CHARS:
            return None
        return cls(url=url, note=clean_note(str(data.get("note") or "")),
                   added=str(data.get("added") or ""))


@dataclass
class ListChange:
    """What a brand edit actually did, name by name."""

    added: list[str] = field(default_factory=list)
    already: list[str] = field(default_factory=list)
    moved: list[str] = field(default_factory=list)  # taken off the other list
    removed: list[str] = field(default_factory=list)
    removed_other: list[str] = field(default_factory=list)  # removed from the other list
    missing: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)  # not a brand, or the list is full

    @property
    def changed(self) -> bool:
        return bool(self.added or self.moved or self.removed or self.removed_other)


def _find(items: list[str], name: str) -> int:
    key = _key(name)
    for index, existing in enumerate(items):
        if _key(existing) == key:
            return index
    return -1


@dataclass
class Profile:
    language: str = "en"
    brands: list[str] = field(default_factory=list)
    avoid: list[str] = field(default_factory=list)
    sizes: dict[str, str] = field(default_factory=dict)
    needs: list[Need] = field(default_factory=list)
    pages: list[Page] = field(default_factory=list)
    paused: bool = False
    muted: list[str] = field(default_factory=list)
    created: str = ""
    updated: str = ""

    # ── brands ──────────────────────────────────────────────────────
    def _add(self, names: list[str], target: list[str], other: list[str], cap: int) -> ListChange:
        change = ListChange()
        for raw in names:
            name = clean_brand(raw)
            if name is None:
                change.refused.append(raw)
                continue
            if _find(target, name) >= 0:
                change.already.append(target[_find(target, name)])
                continue
            if len(target) >= cap:
                change.refused.append(name)
                continue
            elsewhere = _find(other, name)
            if elsewhere >= 0:
                other.pop(elsewhere)
                change.moved.append(name)
            else:
                change.added.append(name)
            target.append(name)
        return change

    def add_brands(self, names: list[str]) -> ListChange:
        return self._add(names, self.brands, self.avoid, MAX_BRANDS)

    def add_avoid(self, names: list[str]) -> ListChange:
        return self._add(names, self.avoid, self.brands, MAX_AVOID)

    def remove_brands(self, names: list[str]) -> ListChange:
        """Remove from favourites; a name found only on the avoid list is removed from there."""
        change = ListChange()
        for raw in names:
            name = clean_brand(raw) or _tidy(raw, MAX_BRAND_CHARS)
            index = _find(self.brands, name)
            if index >= 0:
                change.removed.append(self.brands.pop(index))
                continue
            index = _find(self.avoid, name)
            if index >= 0:
                change.removed_other.append(self.avoid.pop(index))
                continue
            change.missing.append(name or raw)
        return change

    def remove_avoid(self, names: list[str]) -> ListChange:
        change = ListChange()
        for raw in names:
            name = clean_brand(raw) or _tidy(raw, MAX_BRAND_CHARS)
            index = _find(self.avoid, name)
            if index >= 0:
                change.removed.append(self.avoid.pop(index))
            else:
                change.missing.append(name or raw)
        return change

    # ── sizes ───────────────────────────────────────────────────────
    def set_size(self, category: str, size: str) -> str | None:
        """Set a size; returns the previous value (None if there was none)."""
        if categories.get(category) is None:
            raise ValueError(f"unknown category: {category}")
        previous = self.sizes.get(category)
        self.sizes[category] = size
        return previous

    def clear_size(self, category: str) -> str | None:
        return self.sizes.pop(category, None)

    # ── needs ───────────────────────────────────────────────────────
    def add_need(self, need: Need) -> int | None:
        """Append a need; returns its 1-based number, or None when the list is full."""
        if len(self.needs) >= MAX_NEEDS:
            return None
        self.needs.append(need)
        return len(self.needs)

    def remove_need(self, number: int) -> Need | None:
        if 1 <= number <= len(self.needs):
            return self.needs.pop(number - 1)
        return None

    # ── watched pages ───────────────────────────────────────────────
    def page_index(self, url: str) -> int:
        for index, page in enumerate(self.pages):
            if page.url == url:
                return index
        return -1

    def add_page(self, page: Page) -> tuple[str, int]:
        """('added' | 'already' | 'full', 1-based number or 0)."""
        existing = self.page_index(page.url)
        if existing >= 0:
            return "already", existing + 1
        if len(self.pages) >= MAX_PAGES:
            return "full", 0
        self.pages.append(page)
        return "added", len(self.pages)

    def remove_page(self, number: int = 0, url: str = "") -> tuple[int, Page] | None:
        index = number - 1 if number else self.page_index(url)
        if 0 <= index < len(self.pages):
            return index + 1, self.pages.pop(index)
        return None

    # ── feeds ───────────────────────────────────────────────────────
    def mute(self, feed: str) -> bool:
        if feed in self.muted or len(self.muted) >= MAX_MUTED:
            return False
        self.muted.append(feed)
        return True

    def unmute(self, feed: str) -> bool:
        if feed not in self.muted:
            return False
        self.muted.remove(feed)
        return True

    # ── persistence ─────────────────────────────────────────────────
    def to_dict(self) -> dict[str, Any]:
        return {
            "v": SCHEMA_VERSION,
            "language": self.language,
            "brands": list(self.brands),
            "avoid": list(self.avoid),
            "sizes": dict(self.sizes),
            "needs": [n.to_dict() for n in self.needs],
            "pages": [p.to_dict() for p in self.pages],
            "paused": self.paused,
            "muted": list(self.muted),
            "created": self.created,
            "updated": self.updated,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Profile:
        """Tolerant load: anything malformed is dropped rather than failing the whole profile."""
        data = data if isinstance(data, dict) else {}

        def names(key: str, cap: int) -> list[str]:
            out: list[str] = []
            for raw in data.get(key) or []:
                name = clean_brand(str(raw))
                if name and _find(out, name) < 0 and len(out) < cap:
                    out.append(name)
            return out

        sizes: dict[str, str] = {}
        for key, value in (data.get("sizes") or {}).items():
            size = clean_size(str(value))
            if categories.get(str(key)) is not None and size:
                sizes[str(key)] = size
        needs = [n for n in (Need.from_dict(x) for x in data.get("needs") or [] if isinstance(x, dict)) if n]
        pages = [p for p in (Page.from_dict(x) for x in data.get("pages") or [] if isinstance(x, dict)) if p]
        language = str(data.get("language") or "en")
        return cls(
            language=language if language in ("en", "lv", "ru") else "en",
            brands=names("brands", MAX_BRANDS),
            avoid=names("avoid", MAX_AVOID),
            sizes=sizes,
            needs=needs[:MAX_NEEDS],
            pages=pages[:MAX_PAGES],
            paused=bool(data.get("paused", False)),
            muted=[str(f) for f in (data.get("muted") or [])][:MAX_MUTED],
            created=str(data.get("created") or ""),
            updated=str(data.get("updated") or ""),
        )
