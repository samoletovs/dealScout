"""Shared rules for the market knowledge files in ``data/market/``.

Every entry in those files is a claim about the world: a sale date, a delivery fee, a
customs threshold. Every one of them rots. So each entry carries three things, and this
module is where they are checked:

* ``source``: an http(s) URL where the claim can be checked, or a list of them when an
  entry draws on several. Where the market research kept a primary link, it is that link.
  Otherwise it is the section of the market playbook (``docs/market/``) or of
  ``SOURCES.md`` that records the claim and its evidence. The first URL is the one shown.
* ``evidence``: how solid the claim is, in the playbook's own tags. ``V`` verified in a
  dated excerpt, ``T`` full text read, ``P`` official page excerpt, ``S`` secondary,
  ``L`` leak, ``I`` inference, ``B`` background knowledge, ``E`` rule of thumb, ``calc``
  arithmetic on cited figures, ``Own`` dealScout's own measurements. Tags combine with a
  slash, strongest first (``V/S``).
* ``last_verified``: the day the claim was last checked against its source. It is not the
  day the file was edited, because re-typing a fact is not re-checking it.

An entry missing any of them is rejected outright. An entry checked too long ago is
*stale*: the test suite fails on it, and the email says so beside it rather than passing
an old date off as a current one.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "market"

UNKNOWN = "unknown"

# The playbook's evidence tags and the word a reader sees for each. The word is what an
# email link says instead of "source", so an inference never looks like a verified fact.
EVIDENCE: dict[str, str] = {
    "T": "source",
    "V": "source",
    "P": "source",
    "S": "secondary source",
    "Own": "our data",
    "calc": "calculation",
    "E": "rule of thumb",
    "B": "background, unchecked",
    "L": "leak",
    "I": "inference",
}


@dataclass(frozen=True)
class Provenance:
    """Where a market claim comes from, how solid it is, and when it was last checked."""

    source: str  # the URL a reader is shown
    evidence: str
    last_verified: date
    also: tuple[str, ...] = ()  # further sources the entry draws on

    def age_days(self, today: date) -> int:
        return (today - self.last_verified).days

    def is_stale(self, today: date, max_age_days: int) -> bool:
        return self.age_days(today) > max_age_days

    @property
    def evidence_word(self) -> str:
        """The reader-facing word for the leading (strongest) tag."""
        return EVIDENCE.get(self.evidence.split("/")[0], "source")


def parse_day(value: object) -> date | None:
    """A full ISO day (``2026-11-29``), or None. A month alone cannot age by days."""
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def provenance_problems(entry: dict, where: str, today: date | None = None) -> list[str]:
    """Everything wrong with an entry's source, evidence tag and verification date.

    ``today``, when given, also rejects a ``last_verified`` in the future: a date that has
    not happened yet is a typo, and it would keep the entry looking fresh for years.
    """
    problems: list[str] = []
    urls = _sources(entry.get("source"))
    if not urls:
        problems.append(f"{where}: no source")
    for url in urls:
        if not url.startswith(("https://", "http://")):
            problems.append(f"{where}: source must be an http(s) URL, got {url!r}")

    evidence = str(entry.get("evidence") or "").strip()
    if not evidence:
        problems.append(f"{where}: no evidence tag")
    else:
        unknown = [tag for tag in evidence.split("/") if tag not in EVIDENCE]
        if unknown:
            problems.append(f"{where}: unknown evidence tag(s) {unknown}; use {sorted(EVIDENCE)}")

    raw = entry.get("last_verified")
    if raw in (None, ""):
        problems.append(f"{where}: no last_verified")
    else:
        checked = parse_day(raw)
        if checked is None:
            problems.append(f"{where}: last_verified must be a full date (YYYY-MM-DD), got {raw!r}")
        elif today is not None and checked > today:
            problems.append(f"{where}: last_verified {checked} is in the future")
    return problems


def _sources(value: object) -> list[str]:
    """A ``source`` field as a list of URLs, whether it was written as one or several."""
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v or "").strip()]
    text = str(value or "").strip()
    return [text] if text else []


def provenance(entry: dict) -> Provenance:
    """The entry's provenance. Call only after :func:`provenance_problems` came back empty."""
    checked = parse_day(entry.get("last_verified"))
    urls = _sources(entry.get("source"))
    if checked is None or not urls:  # pragma: no cover - guarded by provenance_problems
        raise ValueError("entry has no usable source or last_verified")
    return Provenance(
        source=urls[0],
        evidence=str(entry["evidence"]).strip(),
        last_verified=checked,
        also=tuple(urls[1:]),
    )


def load_yaml(name: str, data_dir: Path | None = None) -> dict:
    """Read one ``data/market/`` file as a mapping."""
    path = (data_dir or DATA_DIR) / name
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping at the top level")
    return data


def amount(value: object) -> float | None:
    """A money amount or rate as a float, with ``unknown`` (or nothing) as None."""
    if value is None or str(value).strip().lower() == UNKNOWN:
        return None
    if isinstance(value, bool):
        raise ValueError(f"expected a number or 'unknown', got {value!r}")
    return float(value)  # type: ignore[arg-type]


def is_amount(value: object) -> bool:
    """True for a non-negative number or the literal ``unknown``. Absence is not allowed."""
    if isinstance(value, str) and value.strip().lower() == UNKNOWN:
        return True
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return value >= 0
