"""Data models for dealScout."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum


class LogoPolicy(str, Enum):
    """How tolerant the owner is of visible branding."""

    NONE = "none"
    TONAL_ONLY = "tonal_only"
    SMALL_OK = "small_ok"
    ANY = "any"


@dataclass(frozen=True)
class WatchItem:
    """An item the owner wants tracked."""

    url: str
    category: str
    note: str = ""


@dataclass(frozen=True)
class SizeOffer:
    """One size's own offer: its price and its stock, read off the same variant.

    A shop that prices every size separately (Shopify variants, one schema.org Offer per
    size) can charge €55 for an adult EU 44 and €95 for the junior EU 37.5 of the same boot.
    Pairing the cheapest of those prices with "EU 37.5 in stock" invents an offer the shop
    never made, so a size's price is only ever read together with that size's stock.
    """

    size: str  # normalised EU size, e.g. "37.5"
    price: float
    available: bool
    reference_price: float | None = None  # this size's own "was" price — the shop's claim


# The only prior-price benchmark that is the legal one: the lowest price the shop applied in
# the 30 days before a reduction (Omnibus Art. 6a; Latvia allows 7 days for goods on sale
# for less than 30). Zalando's "median price" and COS's "lowest historical price" are other
# benchmarks and must be recorded as such, never as this one.
LOWEST_PRIOR = "lowest-prior"


@dataclass(frozen=True)
class PriorPrice:
    """A price the shop itself prints as its earlier price, e.g. "lowest in the last 30 days".

    Filled by ``collector.priorprice`` from the page's own words. Only a label that
    explicitly states the prior-price window may set ``benchmark=LOWEST_PRIOR``; ``label``
    keeps the shop's own wording as the evidence behind the number.

    ``for_price`` is the price the shop printed it beside. A low speaks about that price
    only: once a product is priced for one size, and that size costs something else, the
    shop has said nothing about it (``applies_to``). None means the reader could not tell,
    and the low is taken to describe the product's price, as before.
    """

    price: float
    benchmark: str = LOWEST_PRIOR
    days: int = 30
    label: str = ""
    for_price: float | None = None

    @property
    def is_legal_low(self) -> bool:
        """True when this is the shop's legal prior price (L), not some other benchmark."""
        return self.benchmark == LOWEST_PRIOR and 0 < self.days <= 30

    def applies_to(self, price: float) -> bool:
        """Whether this was printed for ``price`` — the like-with-like rule for a low."""
        return self.for_price is None or abs(self.for_price - price) < 0.005


@dataclass(frozen=True)
class Product:
    """A snapshot of a product as seen on a page or feed."""

    title: str
    category: str
    # What the listing costs. Once priced for a hunt this is the wanted size's own price
    # (`priced_size` names the size); otherwise it is the listing's price, which for a shop
    # that prices sizes separately is its cheapest size — and may belong to any of them.
    price: float
    # The shop's struck-through "was" price. It is the shop's claim about itself: shown as
    # such, never ranked on (see dealscout.discount for the prices that are).
    reference_price: float | None
    currency: str
    url: str
    materials: dict[str, float] = field(default_factory=dict)  # e.g. {"wool": 1.0}
    has_big_logo: bool = False
    quality_signals: frozenset[str] = frozenset()
    care: str = ""  # e.g. "machine wash" / "dry clean only"
    brand: str = ""  # used for brand-tier filtering
    source: str = ""  # store/seller (from Shopping) — for grouping + marketplace filtering
    condition: str = "new"  # "new" | "used" | "refurbished" | "pre-owned" (from Shopping)
    attrs: dict[str, str] = field(default_factory=dict)  # extracted spec, e.g. {"soleplate": "AG"}
    sizes: frozenset[str] = frozenset()  # in-stock sizes, normalised (e.g. {"37", "37.5"})
    sizes_known: bool = False  # False = the page never told us; don't infer "out of stock"
    # Product image URLs as the feed served them, most-representative first. These come from
    # the *same* payload we already read for price/size/stock (Shopify `/products.json`), so
    # keeping them costs no extra request. Retrieval is not a licence to republish: a URL
    # here is fit for an internal design spike, and for public display only once an affiliate
    # (or other) licence covers the image. `image_seen_at` is the ISO-8601 UTC instant the
    # feed served these URLs — merchant CDNs rotate image URLs (Shopify appends a `?v=`
    # cache-buster), so a stored link is only trustworthy relative to when it was last seen.
    images: tuple[str, ...] = ()
    image_seen_at: str = ""  # ISO-8601 UTC, e.g. "2026-08-28T14:03:11Z"; "" = never captured
    # Every size the shop priced individually, with that size's own stock. Empty when the
    # shop states one price for the whole listing (most rendered pages): that price is then
    # kept, but it is never presented as a particular size's price.
    size_offers: tuple[SizeOffer, ...] = ()
    priced_size: str = ""  # the size `price` belongs to; "" = the listing's price
    prior_price: PriorPrice | None = None  # the shop's printed prior price, as it printed it
    # Read from its own product page (collector.collect), where the printed 30-day low was
    # looked for too. A feed or listing-tile find has not had its page read.
    from_page: bool = False


@dataclass(frozen=True)
class Verdict:
    """The judge's decision about a product."""

    is_deal: bool
    score: float
    reasons: tuple[str, ...]
    band: str = "reject"  # must-buy | good | regular | reject


@dataclass(frozen=True)
class Feedback:
    """A user's 👍/👎 reaction to a surfaced deal, read back from an email reply."""

    url: str
    verdict: str  # "up" | "down"
    when: str = ""  # ISO date, if known


@dataclass(frozen=True)
class Change:
    """What the monitor noticed about a product since the previous run."""

    product: Product
    kind: str  # "new" | "price-drop" | "back-in-stock" | "seen"
    previous_price: float | None = None

    @property
    def is_news(self) -> bool:
        """True when this is worth emailing about (i.e. not just still-there)."""
        return self.kind != "seen"


@dataclass(frozen=True)
class SaleEvent:
    """A sale announced in a brand newsletter (brand-level, not per-item)."""

    brand: str
    headline: str
    max_discount_pct: float
    categories: tuple[str, ...]
    url: str
    source: str = ""  # sender address / domain
    phase: str = "unknown"  # early | main | late | unknown (newsletters.sale_phase)
    phase_evidence: str = ""  # the words that decided the phase, as the email put them


def _tuple(value: object) -> tuple[str, ...]:
    """Coerce a scalar or list from YAML into a tuple of trimmed strings."""
    if value is None:
        return ()
    if isinstance(value, (list, tuple, set, frozenset)):
        return tuple(str(v).strip() for v in value if str(v).strip())
    text = str(value).strip()
    return (text,) if text else ()


def _price(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class Hunt:
    """One declarative search: what to find, for whom, and what makes it a deal.

    A hunt is the unit of repeatability. "Elite football boots, EU 37, under €100"
    and "running shoes for me" are two hunts over the same engine — the difference
    is entirely config, never code.

    Requirements are matched against ``Product.attrs`` (see ``spec.extract_attrs``).
    An attribute the page never stated is *unknown*, not *failed*: the product is
    still surfaced but flagged unverified and capped below "must-buy", so a human
    confirms on click. That keeps the engine a co-pilot rather than a gatekeeper.
    """

    enabled: bool = True
    id: str = ""
    label: str = ""
    category: str = ""
    for_whom: str = ""
    currency: str = "EUR"
    deliver_to: str = ""
    sizes: tuple[str, ...] = ()  # acceptable sizes, normalised (e.g. ("37", "37.5"))
    # Per-brand overrides, because a size is a brand's opinion rather than a measurement.
    # adidas sizes in thirds and its EU 37 is 37⅓; Nike's equivalent for the same foot is
    # 37.5 and it makes no thirds at all. Searching both lists against both brands surfaces
    # boots that will not fit and hides ones that will, so the brand picks the list.
    # Falls back to `sizes` for a brand not named here.
    sizes_by_brand: dict[str, tuple[str, ...]] = field(default_factory=dict)
    brands: tuple[str, ...] = ()  # ranked, most-wanted first — drives preference scoring
    require: dict[str, tuple[str, ...]] = field(default_factory=dict)  # attr -> allowed values
    prefer: dict[str, tuple[str, ...]] = field(default_factory=dict)  # attr -> ranked values
    exclude_models: tuple[str, ...] = ()  # substring match on title — e.g. one already owned
    exclude_urls: tuple[str, ...] = ()
    exclude_sources: tuple[str, ...] = ()
    # Attributes where "the page didn't say" means reject, not flag. Use for anything read
    # only from the title: no amount of clicking will make a title state a tier it omits,
    # so flagging it would surface the same unresolvable candidate on every future run.
    require_stated: tuple[str, ...] = ()
    must_buy: float | None = None  # 🟢 grab instantly
    good_offer: float | None = None  # 🟡 worth it
    never_above: float | None = None  # ⛔ hard reject
    min_reference_price: float | None = None  # RRP gate — proves it is a flagship, not a lookalike
    min_discount_pct: float = 0.0
    require_size_in_stock: bool = True
    require_new: bool = True
    brands_only: bool = False  # when True, `brands` is a hard filter, not just a ranking
    # An observation-only hunt feeds the price log but never emails. It exists for breadth:
    # to observe the *whole* Nike/adidas range across every tier and size so the archive has
    # depth, rather than the owner's narrow buying slice. The shortlist still scouts, judges
    # and logs it (that is the point — the log wants those prices), but skips render and
    # email, because a shortlist of the entire range in every size is not a buy signal, it
    # is noise that would bury the one hunt that is. Kept separate from `enabled` so the two
    # decisions stay independent: "run this hunt" and "email me its results" are not the
    # same question, and folding them would force the archive to either spam or go dark.
    observe_only: bool = False
    queries: tuple[str, ...] = ()  # search strings for the scout
    watch: tuple[str, ...] = ()  # listing/product URLs to poll directly
    # Magento storefronts read through their own GraphQL API, for shops that render
    # nothing server-side. Each entry: {sitemap, graphql, origin, match}. See magento.py.
    catalogs: tuple[dict, ...] = ()
    notes: str = ""
    # When the item is needed by. The buy/wait recommender (dealscout.recommend) never
    # advises waiting for a sale that starts too late to arrive by then.
    deadline: date | None = None

    def sizes_for(self, product_brand: str, product_title: str = "") -> tuple[str, ...]:
        """The sizes wanted *for this brand* — falling back to the hunt's default list.

        A shoe size is a brand's opinion, not a measurement: adidas EU 37 is printed 37⅓,
        while Nike's equivalent for the same foot is 37.5 and Nike makes no thirds at all.
        Matching both lists against both brands both surfaces boots that will not fit and,
        worse, buries the ones that will.

        The brand is read from the product's brand field first and its title second, since
        a single-brand retailer often names neither in the title but does set the brand.
        """
        if not self.sizes_by_brand:
            return self.sizes
        haystack = f"{product_brand} {product_title}".lower()
        for brand, sizes in self.sizes_by_brand.items():
            if brand and brand in haystack:
                return sizes or self.sizes
        return self.sizes

    @classmethod
    def from_dict(cls, data: dict) -> Hunt:
        """Build a Hunt from a YAML mapping, tolerating scalars where lists are allowed."""
        price = data.get("price") or {}
        exclude = data.get("exclude") or {}
        return cls(
            enabled=bool(data.get("enabled", True)),
            id=str(data.get("id") or "").strip(),
            label=str(data.get("label") or "").strip(),
            category=str(data.get("category") or "").strip(),
            for_whom=str(data.get("for") or data.get("for_whom") or "").strip(),
            currency=str(data.get("currency") or "EUR").strip(),
            deliver_to=str(data.get("deliver_to") or "").strip(),
            sizes=_tuple(data.get("sizes")),
            sizes_by_brand={
                str(k).strip().lower(): _tuple(v)
                for k, v in (data.get("sizes_by_brand") or {}).items()
            },
            brands=_tuple(data.get("brands")),
            require={k: _tuple(v) for k, v in (data.get("require") or {}).items()},
            require_stated=_tuple(data.get("require_stated")),
            prefer={k: _tuple(v) for k, v in (data.get("prefer") or {}).items()},
            exclude_models=_tuple(exclude.get("models")),
            exclude_urls=_tuple(exclude.get("urls")),
            exclude_sources=_tuple(exclude.get("sources")),
            must_buy=_price(price.get("must_buy")),
            good_offer=_price(price.get("good_offer")),
            never_above=_price(price.get("never_above")),
            min_reference_price=_price(price.get("min_reference_price")),
            min_discount_pct=float(price.get("min_discount_pct") or 0),
            require_size_in_stock=bool(data.get("require_size_in_stock", True)),
            require_new=bool(data.get("require_new", True)),
            brands_only=bool(data.get("brands_only", False)),
            observe_only=bool(data.get("observe_only", False)),
            queries=_tuple(data.get("queries")),
            watch=_tuple(data.get("watch")),
            catalogs=tuple(c for c in (data.get("catalogs") or []) if isinstance(c, dict)),
            notes=str(data.get("notes") or "").strip(),
            deadline=_deadline(data.get("deadline"), str(data.get("id") or "")),
        )


def _deadline(value: object, hunt_id: str) -> date | None:
    """A hunt's ``deadline:``, a YYYY-MM-DD day. A malformed one fails loudly, like stale config."""
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise ValueError(f"hunt {hunt_id!r}: deadline must be a date (YYYY-MM-DD), got {value!r}") from exc
