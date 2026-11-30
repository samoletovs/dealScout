"""Market-journal entrypoint: price log → rollups, weekly events, monthly lesson → email.

Run by ``.github/workflows/journal.yml`` against a **full-history** checkout of the
``price-history`` branch. The steps:

1. Harvest every observation the branch has ever held. That is its git history plus the
   working tree, so observations pruned by the log's per-boot cap are recovered.
2. Write the monthly rollups (``journal/rollups``). They are never replaced with less
   data.
3. Write each closed ISO week once (``journal/weeks``).
4. Write the lesson of each closed month once (``journal/lessons``).
5. Email the newest closed month's lesson, if it has not been sent.

The data step and the send step fail separately. If the email cannot be sent, the
journal is still written, the lesson is not marked as sent, and the run exits 1. The next
run then tries again, rather than a green tick hiding a lesson nobody received. The
household bot will carry the lesson once it exists; until then email is the channel.

Usage::

    python -m dealscout.run_journal [--data price-history] [--today YYYY-MM-DD]
                                    [--no-email] [--rebuild] [--no-history]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from . import catalogue as catalogue_module
from .journal import (
    JOURNAL_GITIGNORE,
    JOURNAL_README,
    load_weeks,
    month_bounds,
    prior_from_rollups,
    render_lesson,
    seen_generations,
    weeks,
    write_weeks,
)
from .marketlog import (
    HistoryUnavailable,
    coverage,
    daily_minima,
    harvest,
    load_rollups,
    rollups,
    write_atomic,
    write_rollups,
)
from .notify import send_email

logger = logging.getLogger(__name__)

DEFAULT_DATA_DIR = Path("price-history")
CATEGORY = "football_boots"


class LessonNotDelivered(RuntimeError):
    """A lesson was due and could not be handed to the courier."""

    def __init__(self, month: str) -> None:
        super().__init__(
            f"the {month} market lesson was written but not delivered; it will be retried on the "
            "next run (check COURIER_URL, COURIER_KEY and DEALSCOUT_EMAIL_TO)"
        )
        self.month = month


class NoRecord(RuntimeError):
    """The data directory holds no observations, so there is nothing to journal."""


@dataclass
class Outcome:
    """What one run wrote and sent, for the log and for tests."""

    rollup_months: list[str] = field(default_factory=list)
    kept_months: list[str] = field(default_factory=list)
    weeks: list[str] = field(default_factory=list)
    lessons: list[str] = field(default_factory=list)
    sent: str = ""


def closed_months(first_day: date, today: date) -> list[str]:
    """Every month from ``first_day``'s to the last one that ended before ``today``."""
    months = []
    cursor = first_day.replace(day=1)
    while month_bounds(cursor.strftime("%Y-%m"))[1] < today:
        months.append(cursor.strftime("%Y-%m"))
        cursor = (cursor + timedelta(days=32)).replace(day=1)
    return months


def load_sent(path: Path) -> dict[str, str]:
    """Which lessons were emailed. An unreadable state means "none" and is logged."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("journal state unreadable (%s); treating every lesson as unsent", exc)
        return {}
    sent = data.get("lessons_sent") if isinstance(data, dict) else None
    return {str(k): str(v) for k, v in sent.items()} if isinstance(sent, dict) else {}


def save_state(path: Path, record: dict, sent: dict[str, str]) -> None:
    write_atomic(
        path,
        json.dumps(
            {"record": record, "lessons_sent": dict(sorted(sent.items()))}, indent=1, sort_keys=True
        )
        + "\n",
    )


async def run(
    data_dir: Path,
    *,
    today: date,
    send: bool = True,
    rebuild: bool = False,
    use_history: bool = True,
) -> Outcome:
    """Bring the journal up to date with the log, and send the lesson that is due."""
    if not data_dir.is_dir():
        raise NoRecord(f"{data_dir} does not exist; check out the price-history branch there")
    harvested = harvest(data_dir, use_history=use_history)
    record = coverage(harvested)
    if record.first_day is None:
        raise NoRecord(f"no direct observations under {data_dir / 'prices'}")
    daily = daily_minima(harvested.observations)
    catalogue = catalogue_module.load(CATEGORY)

    journal_dir = data_dir / "journal"
    outcome = Outcome()
    written = write_rollups(journal_dir / "rollups", rollups(daily), rebuild=rebuild)
    outcome.rollup_months, outcome.kept_months = list(written.written), list(written.kept)
    stored = load_rollups(journal_dir / "rollups")
    prior = prior_from_rollups(stored, record.first_day)
    seen = seen_generations(stored, record.first_day)

    closed = weeks(
        daily, catalogue, through=today - timedelta(days=1), prior=prior, seen_before=seen
    )
    outcome.weeks = write_weeks(journal_dir / "weeks", closed, catalogue, rebuild=rebuild)
    stored_weeks = load_weeks(journal_dir / "weeks")

    months = closed_months(record.first_day, today)
    for month in months:
        path = journal_dir / "lessons" / f"{month}.md"
        if path.exists() and not rebuild:
            continue
        text = render_lesson(
            month,
            daily,
            stored,
            catalogue,
            coverage=record,
            stored_weeks=stored_weeks,
            prior=prior,
            seen_before=seen,
        )
        if write_atomic(path, text):
            outcome.lessons.append(month)
    write_atomic(journal_dir / "README.md", JOURNAL_README)
    write_atomic(journal_dir / ".gitignore", JOURNAL_GITIGNORE)

    state_path = journal_dir / "state.json"
    sent = load_sent(state_path)
    snapshot = {
        **{k: v for k, v in asdict(record).items() if k not in {"first_day", "last_day", "shops"}},
        "first_day": record.first_day.isoformat(),
        "last_day": record.last_day.isoformat() if record.last_day else None,
        "shops": list(record.shops),
        "commits": harvested.commits,
    }
    try:
        due = months[-1] if months and months[-1] not in sent else ""
        if due:
            body = (journal_dir / "lessons" / f"{due}.md").read_text(encoding="utf-8")
            out = Path("out") / f"market-lesson-{due}.md"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(body, encoding="utf-8")
            if not send:
                logger.info("lesson %s written to %s — not sending, as asked", due, out)
            else:
                title = f"{month_bounds(due)[0]:%B %Y}"
                if not await send_email(f"dealScout: what the market did — {title}", body):
                    raise LessonNotDelivered(due)
                sent[due] = datetime.now(UTC).isoformat(timespec="seconds")
                outcome.sent = due
    finally:
        save_state(state_path, snapshot, sent)

    logger.info(
        "journal: rollups %s%s, %d week(s), %d lesson(s) written%s",
        ", ".join(outcome.rollup_months) or "unchanged",
        f" (kept {', '.join(outcome.kept_months)})" if outcome.kept_months else "",
        len(outcome.weeks),
        len(outcome.lessons),
        f"; sent the {outcome.sent} lesson" if outcome.sent else "",
    )
    return outcome


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m dealscout.run_journal",
        description="Fold the price log into the market journal and send the monthly lesson.",
    )
    parser.add_argument(
        "--data",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="checkout of the price-history branch, with full history (default: price-history)",
    )
    parser.add_argument(
        "--today",
        type=date.fromisoformat,
        default=None,
        help="treat this UTC date as today (YYYY-MM-DD); weeks and months before it are closed",
    )
    parser.add_argument(
        "--no-email",
        action="store_true",
        help="write the journal and the lesson, but do not send, and do not fail for not sending",
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="rewrite closed weeks, lessons and rollups even where the stored ones hold more data",
    )
    parser.add_argument(
        "--no-history",
        action="store_true",
        help="read only the current (pruned) log, e.g. to reproduce an analysis of one snapshot",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    opts = parse_args(sys.argv[1:] if argv is None else argv)
    today = opts.today or datetime.now(UTC).date()
    try:
        asyncio.run(
            run(
                opts.data,
                today=today,
                send=not opts.no_email,
                rebuild=opts.rebuild,
                use_history=not opts.no_history,
            )
        )
    except LessonNotDelivered as undelivered:
        logger.error("%s", undelivered)
        return 1
    except (HistoryUnavailable, NoRecord) as problem:
        logger.error("%s", problem)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
