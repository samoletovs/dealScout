"""Brand sale and archive pages (``data/market/brand_pages.yaml``), for the household bot.

When a household member adds a favourite brand, the bot looks the brand up here and offers
its known sale or archive page to watch, with the brand's buying move and any red flag from
the market playbook (chapter 4): Ted Baker not shipping to Latvia, Luca Faloni never on
sale, Baltman defunct.

Every entry is public market knowledge with a source, an evidence tag and a
``last_verified`` date (``dealscout.marketdata``). None is live-verified: the research host
could not reach any brand site, so ``live_verified`` is false throughout and the bot says
so. A page is listed only where the research recorded its address; for the other brands
the bot asks for the link instead of guessing one.

Pure apart from reading the shipped file.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .composition import fold
from .marketdata import Provenance, load_yaml, provenance, provenance_problems, stale_entries

BRAND_PAGES_FILE = "brand_pages.yaml"
MAX_AGE_DAYS = 183  # sale pages move between seasons
KINDS = ("sale", "archive", "surplus", "outlet")
PLATFORMS = ("shopify", "unknown")
ROBOTS = ("allows", "disallows", "unknown")
SHIPS = ("yes", "no", "unknown")


def brand_key(name: str) -> str:
    """How a brand name is compared: no case, accents, dots, apostrophes or spacing."""
    return re.sub(r"[^\w]+", "", re.sub(r"[.'’`´&]", "", fold(name)))


@dataclass(frozen=True)
class BrandPage:
    url: str
    kind: str
    label: str
    platform: str
    robots: str


@dataclass(frozen=True)
class Brand:
    id: str
    brand: str
    aliases: tuple[str, ...]
    move: str
    trap: str
    warning: str
    webshop: str
    pages: tuple[BrandPage, ...]
    ships_to_lv: str
    channel: str
    live_verified: bool
    provenance: Provenance

    @property
    def keys(self) -> frozenset[str]:
        return frozenset(brand_key(n) for n in (self.brand, *self.aliases))

    @classmethod
    def from_dict(cls, data: dict) -> Brand:
        return cls(
            id=str(data["id"]).strip(),
            brand=str(data["brand"]).strip(),
            aliases=tuple(str(a).strip() for a in data.get("aliases") or ()),
            move=str(data.get("move") or "").strip(),
            trap=str(data.get("trap") or "").strip(),
            warning=str(data.get("warning") or "").strip(),
            webshop=str(data.get("webshop") or "").strip(),
            pages=tuple(
                BrandPage(
                    url=str(p["url"]).strip(),
                    kind=str(p.get("kind") or "sale").strip(),
                    label=str(p.get("label") or "").strip(),
                    platform=str(p.get("platform") or "unknown").strip(),
                    robots=str(p.get("robots") or "unknown").strip(),
                )
                for p in data.get("pages") or ()
            ),
            ships_to_lv=str(data.get("ships_to_lv") or "unknown").strip(),
            channel=str(data.get("channel") or "").strip(),
            live_verified=bool(data.get("live_verified")),
            provenance=provenance(data),
        )


def _https(value: object) -> bool:
    return isinstance(value, str) and value.startswith("https://") and " " not in value


def validate(data: dict, today: date | None = None) -> list[str]:
    """Everything wrong with the file: provenance, fields, URLs and duplicate names."""
    rows = data.get("brands")
    if not isinstance(rows, list) or not rows:
        return ["brands: expected a non-empty list"]
    problems: list[str] = []
    seen_ids: set[str] = set()
    seen_keys: dict[str, str] = {}
    for index, row in enumerate(rows):
        where = f"brands.{index}"
        if not isinstance(row, dict):
            problems.append(f"{where}: expected a mapping")
            continue
        problems += provenance_problems(row, where, today)
        ident = str(row.get("id") or "")
        if not re.fullmatch(r"[a-z0-9-]+", ident) or ident in seen_ids:
            problems.append(f"{where}.id: missing, malformed or duplicated")
        seen_ids.add(ident)
        if not str(row.get("brand") or "").strip() or not str(row.get("move") or "").strip():
            problems.append(f"{where}: brand and move are required")
        for name in (row.get("brand"), *(row.get("aliases") or ())):
            key = brand_key(str(name or ""))
            if key in seen_keys and seen_keys[key] != ident:
                problems.append(f"{where}: name {name!r} is already {seen_keys[key]}'s")
            seen_keys[key] = ident
        if row.get("ships_to_lv") not in SHIPS:
            problems.append(f"{where}.ships_to_lv: expected one of {SHIPS}")
        if not isinstance(row.get("live_verified"), bool):
            problems.append(f"{where}.live_verified: expected true or false")
        if "webshop" in row and not _https(row["webshop"]):
            problems.append(f"{where}.webshop: expected an https URL")
        pages = row.get("pages")
        if not isinstance(pages, list):
            problems.append(f"{where}.pages: expected a list (empty when no page is recorded)")
            continue
        for number, page in enumerate(pages):
            at = f"{where}.pages.{number}"
            if not isinstance(page, dict) or not _https(page.get("url")):
                problems.append(f"{at}.url: expected an https URL")
                continue
            for field, allowed in (("kind", KINDS), ("platform", PLATFORMS), ("robots", ROBOTS)):
                if page.get(field) not in allowed:
                    problems.append(f"{at}.{field}: expected one of {allowed}")
    return problems


def stale(data: dict, today: date, max_age_days: int = MAX_AGE_DAYS) -> list[tuple[str, date]]:
    rows = [row for row in data.get("brands") or [] if isinstance(row, dict)]
    return stale_entries(((f"brands.{row.get('id')}", row) for row in rows), today, max_age_days)


@functools.lru_cache(maxsize=4)
def load(data_dir: Path | None = None) -> tuple[Brand, ...]:
    """The shipped brand pages. Raises if any entry is unsourced or malformed."""
    data = load_yaml(BRAND_PAGES_FILE, data_dir)
    problems = validate(data)
    if problems:
        raise ValueError("brand pages are invalid:\n  " + "\n  ".join(problems))
    return tuple(Brand.from_dict(row) for row in data["brands"])


def find(name: str, data_dir: Path | None = None) -> Brand | None:
    """The entry for a brand as someone typed it ("apc", "A.P.C.", "Hugo Boss"), or None."""
    key = brand_key(name)
    if not key:
        return None
    return next((brand for brand in load(data_dir) if key in brand.keys), None)
