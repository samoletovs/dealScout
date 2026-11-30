"""The channel map: where unsold stock goes, and how each channel reaches Rīga.

``data/market/channels.yaml`` records, for every shop, outlet, archive and second-hand
platform the market research covered:

* its stage on the inventory waterfall;
* whether it ships to Latvia;
* what delivery and returns cost (unknown stays unknown);
* whether it sits inside the EU's customs zone;
* how far to trust it;
* how its data can be read without breaking golden rule 4.

The boots shortlist uses it for one thing: to tell a shop inside the EU from one outside
it, so a UK or US find is priced with duty, fees and VAT (``landedcost.quote``) instead
of the shelf price plus postage. The private wardrobe runs can use the rest.

A shop the map places inside the EU, or does not know at all, keeps the old ranking of
price plus delivery. Only a shop the map says is outside the EU, or whose customs
position it records as unknown, gets a customs quote. That way the map can only add
honesty, never quietly reorder the boots list.
"""

from __future__ import annotations

import functools
import logging
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .landedcost import ROUTES, ZONES, ImportTerms
from .marketdata import (
    UNKNOWN,
    Provenance,
    amount,
    is_amount,
    load_yaml,
    parse_day,
    provenance,
    provenance_problems,
)

logger = logging.getLogger(__name__)

CHANNELS_FILE = "channels.yaml"
# SOURCES.md finds that a shop changes platform or stops shipping to Latvia about once a
# year, but the research expects delivery fees to move every season. Half a year splits it.
MAX_AGE_DAYS = 183

# The waterfall of docs/market/01 §1, in order, plus second-hand, which runs beside it.
STAGES = (
    "full-price",
    "promo",
    "season-sale",
    "outlet",
    "off-price",
    "flash-sale",
    "archive",
    "stock-lot",
    "second-hand",
    "donation",
)
SHIPS = ("yes", "no", "in-person", UNKNOWN)


@dataclass(frozen=True)
class Channel:
    """One channel, as the map records it. ``None`` amounts are unknown, not zero."""

    id: str
    name: str
    hosts: tuple[str, ...]
    categories: tuple[str, ...]
    stages: tuple[str, ...]
    ships_to_lv: str
    ships_note: str
    delivery_cost: float | None
    free_over: float | None
    delivery_note: str
    returns_cost: float | None
    returns_days: int | None
    returns_note: str
    customs_zone: str
    ships_from: str
    import_route: str
    price_vat: float
    trust: str
    data_access: str
    provenance: Provenance

    def import_terms(self) -> ImportTerms:
        """The customs facts a delivered-cost quote needs, as this channel records them."""
        return ImportTerms(
            zone=self.customs_zone,
            route=self.import_route,
            price_vat=self.price_vat,
            origin=self.ships_from,
        )

    def shipping_for(self, price: float) -> float | None:
        """Delivery for an order of ``price``, honouring a free-delivery threshold."""
        if self.free_over is not None and price >= self.free_over:
            return 0.0
        return self.delivery_cost

    @classmethod
    def from_dict(cls, data: dict) -> Channel:
        delivery = data.get("delivery") or {}
        returns = data.get("returns") or {}
        customs = data.get("customs") or {}
        days = returns.get("days")
        return cls(
            id=str(data["id"]).strip(),
            name=str(data["name"]).strip(),
            hosts=tuple(normalise_host(h) for h in data.get("hosts") or ()),
            categories=tuple(str(c).strip() for c in data.get("categories") or ()),
            stages=tuple(str(s).strip() for s in data.get("stages") or ()),
            ships_to_lv=str(data["ships_to_lv"]).strip(),
            ships_note=str(data.get("ships_note") or "").strip(),
            delivery_cost=amount(delivery.get("cost")),
            free_over=amount(delivery.get("free_over")),
            delivery_note=str(delivery.get("note") or "").strip(),
            returns_cost=amount(returns.get("cost")),
            returns_days=int(days) if isinstance(days, int) and not isinstance(days, bool) else None,
            returns_note=str(returns.get("note") or "").strip(),
            customs_zone=str(customs.get("zone") or UNKNOWN).strip(),
            ships_from=str(customs.get("ships_from") or "").strip(),
            import_route=str(customs.get("route") or UNKNOWN).strip().lower(),
            price_vat=float(customs.get("price_vat") or 0.0),
            trust=str(data["trust"]).strip(),
            data_access=str(data["data_access"]).strip(),
            provenance=provenance(data),
        )


def normalise_host(host: object) -> str:
    """A bare lower-case host: no scheme, no ``www.``, no path or port."""
    text = str(host or "").strip().lower()
    text = text.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0]
    return text.removeprefix("www.")


@dataclass(frozen=True)
class ChannelMap:
    channels: tuple[Channel, ...]

    @functools.cached_property
    def _by_host(self) -> dict[str, Channel]:
        return {host: channel for channel in self.channels for host in channel.hosts}

    def for_host(self, host: str) -> Channel | None:
        """The channel a host belongs to, trying parent domains (``eu.x.com`` → ``x.com``)."""
        name = normalise_host(host)
        while name.count(".") >= 1:
            found = self._by_host.get(name)
            if found is not None:
                return found
            name = name.split(".", 1)[1]
        return None

    def get(self, channel_id: str) -> Channel | None:
        return next((c for c in self.channels if c.id == channel_id), None)


def validate(data: dict, today: date | None = None) -> list[str]:
    """Everything wrong with a channel file. An empty list means it can be loaded."""
    rows = data.get("channels")
    if not isinstance(rows, list) or not rows:
        return ["channels: expected a non-empty list"]
    problems: list[str] = []
    seen_ids: set[str] = set()
    seen_hosts: dict[str, str] = {}
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            problems.append(f"channels[{index}]: expected a mapping")
            continue
        cid = str(row.get("id") or "").strip()
        where = f"channels.{cid or index}"
        if not cid:
            problems.append(f"channels[{index}]: no id")
        elif cid in seen_ids:
            problems.append(f"{where}: duplicate id")
        seen_ids.add(cid)
        problems.extend(provenance_problems(row, where, today))
        problems.extend(_field_problems(row, where))
        for host in row.get("hosts") or ():
            bare = normalise_host(host)
            if bare in seen_hosts:
                problems.append(f"{where}: host {bare} already belongs to {seen_hosts[bare]}")
            seen_hosts[bare] = cid
    return problems


def _field_problems(row: dict, where: str) -> list[str]:
    problems: list[str] = []
    for key in ("name", "trust", "data_access"):
        if not str(row.get(key) or "").strip():
            problems.append(f"{where}: no {key}")
    if not isinstance(row.get("hosts", []), list):
        problems.append(f"{where}: hosts must be a list (it may be empty)")
    if not row.get("categories"):
        problems.append(f"{where}: no categories")
    stages = row.get("stages") or []
    if not stages:
        problems.append(f"{where}: no stages")
    bad = [s for s in stages if s not in STAGES]
    if bad:
        problems.append(f"{where}: unknown stage(s) {bad}; use {list(STAGES)}")
    ships = row.get("ships_to_lv")
    if isinstance(ships, bool) or ships not in SHIPS:
        problems.append(f"{where}: ships_to_lv must be one of {list(SHIPS)} (quoted), got {ships!r}")

    for block in ("delivery", "returns"):
        terms = row.get(block)
        if not isinstance(terms, dict) or "cost" not in terms:
            problems.append(f"{where}: {block}.cost is required (a number, 0, or unknown)")
        elif not is_amount(terms["cost"]):
            problems.append(f"{where}: {block}.cost must be a number or 'unknown'")
    free_over = (row.get("delivery") or {}).get("free_over")
    if free_over is not None and (not is_amount(free_over) or isinstance(free_over, str)):
        problems.append(f"{where}: delivery.free_over must be a number")

    customs = row.get("customs")
    if not isinstance(customs, dict) or customs.get("zone") not in ZONES:
        problems.append(f"{where}: customs.zone must be one of {list(ZONES)}")
        return problems
    route = customs.get("route")
    if route is not None and str(route).lower() not in ROUTES:
        problems.append(f"{where}: customs.route must be one of {list(ROUTES)}")
    price_vat = customs.get("price_vat")
    if price_vat is not None and (
        isinstance(price_vat, bool) or not isinstance(price_vat, (int, float)) or not 0 <= price_vat < 1
    ):
        problems.append(f"{where}: customs.price_vat must be a rate between 0 and 1")
    if customs["zone"] == "EU" and (route is not None or price_vat):
        problems.append(f"{where}: an EU channel has no import route or export VAT")
    return problems


def stale(data: dict, today: date, max_age_days: int = MAX_AGE_DAYS) -> list[str]:
    """The channels not re-checked within ``max_age_days``, as readable lines."""
    out: list[str] = []
    for row in data.get("channels") or []:
        checked = parse_day(row.get("last_verified")) if isinstance(row, dict) else None
        if checked is not None and (today - checked).days > max_age_days:
            out.append(f"channels.{row.get('id')}: last verified {checked}, {(today - checked).days} days ago")
    return out


@functools.lru_cache(maxsize=4)
def load(data_dir: Path | None = None) -> ChannelMap:
    """The shipped channel map. Raises if any entry is unsourced or malformed."""
    data = load_yaml(CHANNELS_FILE, data_dir)
    problems = validate(data)
    if problems:
        raise ValueError("channel map is invalid:\n  " + "\n  ".join(problems))
    return ChannelMap(tuple(Channel.from_dict(row) for row in data["channels"]))


def for_host(host: str) -> Channel | None:
    """The shipped map's channel for a host, or None when the map does not know it."""
    return load().for_host(host)
