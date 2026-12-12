"""Honest discounts — the three price questions, kept apart.

A shop's struck-through "was" price (``Product.reference_price``, W) is the shop's claim
about itself, and some shops make it up: Sports Direct puts the adult boot's €300 RRP on a
junior boot whose real RRP is about €130, so a €60 boot reads "-80%" (SOURCES.md). Ranking
or describing a deal by W lets the boldest claim win. So W is shown only as the shop's
claim, and a discount is measured against prices that can be checked:

1. **Legal discount** — P against the shop's printed prior price L, the lowest price it
   applied in the 30 days before the reduction (EU Omnibus Art. 6a; *Aldi Süd*, C-330/23).
   ``collector.priorprice`` reads it off the page, and it counts only for the price it was
   printed beside: a size priced on its own is measured against nothing the shop said.
2. **Observed value** — P against what this listing was actually seen selling for in our
   own price log (``PriceMemory.listing``): the shop's past, as watched rather than told.
3. **Affordability** — P against the hunt's absolute price bands. That is the judge's
   question and lives there; it never needs a markdown, so a boot that is simply cheap is
   recognised whether or not anyone discounted it.

Pure and side-effect free.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import Product
from .pricehistory import PriceMemory

# Below this, two prices are "the same". The market analysis behind the roadmap used ±2%
# for exactly that call, and a 1% "markdown" is noise, not a reason to rank anything.
MATERIAL_PCT = 2.0
_CENT = 0.005  # prices are money: compare them at cent resolution, not by float identity

GENUINE, FAKE, UNVERIFIED, NONE = "genuine", "fake", "unverified", "none"
VERDICTS: tuple[str, ...] = (GENUINE, FAKE, UNVERIFIED, NONE)


def _pct_below(price: float, benchmark: float | None) -> float | None:
    """How far ``price`` sits below ``benchmark``, in percent (0 when not below)."""
    if benchmark is None or benchmark <= 0:
        return None
    return max(0.0, (benchmark - price) / benchmark * 100.0)


@dataclass(frozen=True)
class DiscountReading:
    """What can honestly be said about one price's discount, each question on its own."""

    price: float  # P
    claimed_was: float | None = None  # W, only when the shop claims it is above P
    prior_low: float | None = None  # L, only when the shop printed the legal benchmark
    prior_label: str = ""  # the shop's own wording for L, as evidence
    usual: float | None = None  # this listing's median price in our log
    usual_days: float | None = None  # the window that median covers

    @property
    def claimed_pct(self) -> float | None:
        """The reduction the shop's "was" price implies. Its claim, never a measurement."""
        return _pct_below(self.price, self.claimed_was)

    @property
    def legal_pct(self) -> float | None:
        """The reduction against the shop's own 30-day low; None when it printed none."""
        return _pct_below(self.price, self.prior_low)

    @property
    def observed_pct(self) -> float | None:
        """The reduction against this listing's usual price; None without enough history."""
        return _pct_below(self.price, self.usual)

    @property
    def markdown_pct(self) -> float | None:
        """The markdown every honest benchmark we hold agrees on; None when we hold none.

        The smaller reading wins. A price raised more than 30 days ago and then "cut" passes
        the legal test while our longer log shows it back at its usual price — lawful, and
        still not a markdown.
        """
        readings = [p for p in (self.legal_pct, self.observed_pct) if p is not None]
        return min(readings) if readings else None

    @property
    def basis(self) -> str:
        """Which benchmark ``markdown_pct`` came from, in words."""
        legal, observed = self.legal_pct, self.observed_pct
        if legal is not None and (observed is None or legal <= observed):
            return "the shop's 30-day low"
        return "its usual price here" if observed is not None else ""

    @property
    def no_lawful_reduction(self) -> bool:
        """L is known and P is not below it: no reduction at all (*Aldi Süd*, para. 27)."""
        return self.prior_low is not None and self.price >= self.prior_low - _CENT

    @property
    def claim_exceeds_prior(self) -> bool:
        """W is above L, so a headline computed from W overstates the lawful reduction."""
        return (
            self.claimed_was is not None
            and self.prior_low is not None
            and self.claimed_was > self.prior_low + _CENT
        )

    @property
    def verdict(self) -> str:
        """``genuine``, ``fake``, ``unverified`` or ``none`` — about the markdown, not the price.

        *Genuine*: an honest benchmark shows a real markdown. *Fake*: the shop claims one
        and an honest benchmark shows none. *Unverified*: the shop claims one and nothing
        we hold can check it. *None*: no markdown claimed or measured. A cheap boot is
        judged cheap by the hunt's bands whichever of these it is.
        """
        honest = self.markdown_pct
        if honest is not None and honest >= MATERIAL_PCT:
            return GENUINE
        if (self.claimed_pct or 0.0) >= MATERIAL_PCT:
            return FAKE if honest is not None else UNVERIFIED
        return NONE


def read_discount(product: Product, memory: PriceMemory | None = None) -> DiscountReading:
    """Read ``product``'s price against every benchmark that can be checked. Pure.

    ``memory`` is the product's price memory (``pricehistory.summarise_all``); only its
    ``listing`` reading is used, because a markdown is a claim about this listing's own
    past. Thin history says nothing, exactly as it does in the email.
    """
    was = product.reference_price
    prior = product.prior_price
    legal = (
        prior
        if prior is not None
        and prior.is_legal_low
        and prior.price > 0
        and prior.applies_to(product.price)
        else None
    )
    own = memory.listing if memory is not None else None
    known = own is not None and own.enough_history and own.median is not None
    return DiscountReading(
        price=product.price,
        claimed_was=was if was and was > product.price else None,
        prior_low=legal.price if legal else None,
        prior_label=legal.label if legal else "",
        usual=own.median if known else None,
        usual_days=own.span_days if known else None,
    )
