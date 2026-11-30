"""Compose the periodic digest from judged newsletter sale-events."""

from __future__ import annotations

import logging

from .feedback import feedback_text
from .models import SaleEvent

logger = logging.getLogger(__name__)

_BAND_TITLE = {"must-look": "🟢 Must-look", "good": "🟡 Good offers"}

# Which phase of its sale a brand is in decides whether waiting pays (docs/market/01 §3,
# docs/market/04 §4). Unknown is left unsaid rather than guessed.
_PHASE_LABEL = {
    "early": "early: members or pre-sale",
    "main": "main sale",
    "late": "late: extra off reduced stock",
}
_PHASE_SOURCE = (
    "https://github.com/samoletovs/dealScout/blob/main/docs/market/04-menswear-brands.md"
    "#4-patterns-across-brands"
)
PHASE_LEGEND = (
    "_Sale phase: **early** = member pre-sale or early access, before the public sale · "
    "**main** = the public sale, where first cuts are usually −20…30% · **late** = an "
    "extra cut on already-reduced stock, usually the deepest prices and the fewest sizes "
    f"([source]({_PHASE_SOURCE}))._"
)


def compose_digest(events: list[tuple[SaleEvent, str]], feedback_base_url: str = "") -> str:
    """Compose a markdown digest from (SaleEvent, band) pairs.

    Only 'must-look' and 'good' bands are included, grouped by band and sorted
    by discount depth. Returns a friendly 'nothing' note when there's no signal.
    When a courier feedback base URL is given, each deal gets a 👍/👎 prompt.
    """
    keep = [(event, band) for event, band in events if band in _BAND_TITLE]
    if not keep:
        return "# dealScout digest — nothing worth your time this run\n"

    keep.sort(key=lambda pair: pair[0].max_discount_pct, reverse=True)
    lines = ["# dealScout digest\n"]
    for band in ("must-look", "good"):
        group = [event for event, b in keep if b == band]
        if not group:
            continue
        lines.append(f"## {_BAND_TITLE[band]}\n")
        for event in group:
            cats = ", ".join(event.categories) if event.categories else "various"
            disc = f"up to {event.max_discount_pct:.0f}% off" if event.max_discount_pct else "sale"
            link = f" — [shop]({event.url})" if event.url else ""
            lines.append(f"- **{event.brand}** — {disc} ({cats}){link}")
            lines.append(f"  - _{event.headline}_{phase_phrase(event)}")
            prompt = feedback_text(feedback_base_url, event.url)
            if prompt:
                lines.append(f"  - {prompt}")
        lines.append("")
    if any(event.phase in _PHASE_LABEL for event, _ in keep):
        lines.append(PHASE_LEGEND + "\n")
    return "\n".join(lines)


def phase_phrase(event: SaleEvent) -> str:
    """The phase after a headline, e.g. ' · **main sale** (“up to 50% off”)'; '' if unknown."""
    label = _PHASE_LABEL.get(event.phase)
    if not label:
        return ""
    quoted = f" (“{event.phase_evidence}”)" if event.phase_evidence else ""
    return f" · **{label}**{quoted}"


def render_senders(senders: list[tuple[str, int]]) -> str:
    """Render a subscription-health section: which domains sent this period."""
    if not senders:
        return (
            "## 📬 Subscription health\n\n"
            "_No newsletters arrived this period — check your subscriptions._\n"
        )
    lines = ["## 📬 Active senders this period\n"]
    for domain, count in senders:
        lines.append(f"- {domain} ({count})")
    return "\n".join(lines) + "\n"
