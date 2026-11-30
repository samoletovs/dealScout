"""Tests for the market-journal entrypoint, its workflow and how its output is saved."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from dealscout import run_journal
from dealscout.journal import JOURNAL_GITIGNORE
from dealscout.pricehistory import Observation, rewrite_dir
from dealscout.run_journal import LessonNotDelivered, closed_months, main, run

ROOT = Path(__file__).resolve().parent.parent
KEY = "nike/mercurial superfly/10/adult-flagship/fg/adult/unknown/unknown/unknown"


def _git(repo: Path, *args: str) -> str:
    # Hermetic: no identity, signing or hooks from the machine running the tests.
    return subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _observations(first: date, days: int, *, size: str = "") -> list[Observation]:
    rows = []
    for d in range(days):
        at = datetime.combine(
            first + timedelta(days=d), datetime.min.time(), tzinfo=UTC
        ) + timedelta(hours=6)
        for i in range(3):
            rows.append(
                Observation(
                    url=f"https://www.prodirectsport.ie/products/superfly-10-elite-{i}",
                    price=150.0 - d % 7,
                    at=at,
                    source="prodirectsport.ie",
                    in_stock=(d + i) % 5 != 0,
                    boot_key=KEY,
                    size=size,
                    size_priced=bool(size) and i == 0,
                )
            )
    return rows


@pytest.fixture
def data_branch(tmp_path: Path) -> Path:
    """Oct–Nov 2026 committed run by run; the last commit pruned October away."""
    repo = tmp_path / "price-history"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "price-history")
    seen: list[Observation] = []
    for chunk in range(6):
        seen += _observations(date(2026, 10, 1) + timedelta(days=chunk * 10), 10, size="44.5")
        kept = [o for o in seen if chunk < 5 or o.at.month == 11]
        rewrite_dir({o.url: [p for p in kept if p.url == o.url] for o in kept}, repo / "prices")
        _git(repo, "add", "-A", "prices")
        _git(repo, "commit", "-q", "-m", f"run {chunk}")
    return repo


class Courier:
    """A stand-in for the courier: records what was sent, accepts or refuses it."""

    def __init__(self, accept: bool = True) -> None:
        self.accept = accept
        self.sent: list[tuple[str, str]] = []

    async def __call__(self, subject: str, body: str) -> bool:
        self.sent.append((subject, body))
        return self.accept


@pytest.fixture
def courier(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Courier:
    fake = Courier()
    monkeypatch.setattr(run_journal, "send_email", fake)
    monkeypatch.chdir(tmp_path)
    return fake


def _run(data: Path, today: date = date(2026, 12, 2), **kwargs) -> run_journal.Outcome:
    import asyncio

    return asyncio.run(run(data, today=today, **kwargs))


def test_a_run_should_write_the_journal_from_the_full_history_and_send_only_the_newest_lesson(
    data_branch: Path, courier: Courier
) -> None:
    outcome = _run(data_branch)

    journal = data_branch / "journal"
    assert outcome.rollup_months == ["2026-10", "2026-11"]  # October recovered from history
    assert sorted(p.name for p in (journal / "lessons").iterdir()) == ["2026-10.md", "2026-11.md"]
    assert (journal / "weeks" / "2026-W48.json").exists()
    assert (journal / ".gitignore").read_text() == JOURNAL_GITIGNORE
    assert [subject for subject, _ in courier.sent] == [
        "dealScout: what the market did — November 2026"
    ]
    assert "2026-11" in json.loads((journal / "state.json").read_text())["lessons_sent"]


def test_a_second_run_should_not_send_the_same_lesson_again(
    data_branch: Path, courier: Courier
) -> None:
    _run(data_branch)

    again = _run(data_branch, today=date(2026, 12, 9))

    assert len(courier.sent) == 1 and again.sent == "" and again.lessons == []


def test_an_undelivered_lesson_should_fail_the_run_keep_the_journal_and_be_retried(
    data_branch: Path, courier: Courier
) -> None:
    courier.accept = False

    with pytest.raises(LessonNotDelivered):
        _run(data_branch)
    state = json.loads((data_branch / "journal" / "state.json").read_text())
    courier.accept = True
    retried = _run(data_branch, today=date(2026, 12, 9))

    assert (data_branch / "journal" / "lessons" / "2026-11.md").exists()
    assert state["lessons_sent"] == {}
    assert retried.sent == "2026-11"


def test_main_should_exit_non_zero_when_the_lesson_was_not_delivered(
    data_branch: Path, courier: Courier
) -> None:
    courier.accept = False

    assert main(["--data", str(data_branch), "--today", "2026-12-02"]) == 1


def test_no_email_should_write_the_lesson_without_sending_or_failing(
    data_branch: Path, courier: Courier
) -> None:
    code = main(["--data", str(data_branch), "--today", "2026-12-02", "--no-email"])

    assert code == 0 and courier.sent == []
    assert Path("out/market-lesson-2026-11.md").exists()


def test_main_should_refuse_a_missing_or_shallow_checkout(
    data_branch: Path, courier: Courier, tmp_path: Path
) -> None:
    shallow = tmp_path / "shallow"
    subprocess.run(
        [
            "git",
            "clone",
            "-q",
            "--depth",
            "1",
            "--branch",
            "price-history",
            data_branch.as_uri(),
            str(shallow),
        ],
        check=True,
        capture_output=True,
    )

    assert main(["--data", str(tmp_path / "missing"), "--no-email"]) == 2
    assert main(["--data", str(shallow), "--no-email"]) == 2


def test_the_journal_should_never_publish_the_sizes_a_hunt_asked_for(
    data_branch: Path, courier: Courier
) -> None:
    _run(data_branch, send=False)

    written = [
        p.read_text(encoding="utf-8") for p in (data_branch / "journal").rglob("*") if p.is_file()
    ]

    assert written and not any("44.5" in text or '"size":' in text for text in written)
    assert any('"basis": "size"' in text for text in written)  # own-size prices were journalled


def test_closed_months_should_end_with_the_last_month_that_has_ended() -> None:
    assert closed_months(date(2026, 8, 26), date(2026, 12, 1)) == [
        "2026-08",
        "2026-09",
        "2026-10",
        "2026-11",
    ]
    assert closed_months(date(2026, 8, 26), date(2026, 8, 31)) == []


# --------------------------------------------------------------- workflow and saving


def _workflow() -> dict:
    return yaml.safe_load(
        (ROOT / ".github" / "workflows" / "journal.yml").read_text(encoding="utf-8")
    )


def test_the_workflow_should_journal_a_full_history_checkout_and_save_it_even_after_a_failure() -> (
    None
):
    workflow = _workflow()
    steps = [step for job in workflow["jobs"].values() for step in job["steps"]]
    checkout = next(s for s in steps if (s.get("with") or {}).get("ref") == "price-history")
    journal = next(s for s in steps if "dealscout.run_journal" in str(s.get("run", "")))
    save = next(s for s in steps if "commit-price-history.sh" in str(s.get("run", "")))
    args = shlex.split(journal["run"].replace("\\\n", " "))

    assert checkout["with"]["fetch-depth"] == 0
    assert (
        args[args.index("--data") + 1]
        == checkout["with"]["path"]
        == save["env"]["PRICE_HISTORY_DIR"]
    )
    assert steps.index(save) > steps.index(journal) and save["if"] == "always()"
    assert workflow["concurrency"]["group"] == "dealscout-data"


def test_the_save_script_should_commit_the_journal_to_the_data_branch(tmp_path: Path) -> None:
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "price-history", str(origin)], check=True)
    data = tmp_path / "price-history"
    data.mkdir()
    _git(data, "init", "-q", "-b", "price-history")
    (data / "prices").mkdir()
    (data / "prices" / "2026-11.jsonl").write_text("{}\n", encoding="utf-8")
    _git(data, "add", "prices")
    _git(data, "commit", "-q", "-m", "seed")
    _git(data, "remote", "add", "origin", str(origin))
    _git(data, "push", "-q", "origin", "price-history")
    (data / "journal" / "lessons").mkdir(parents=True)
    (data / "journal" / "lessons" / "2026-11.md").write_text("# lesson\n", encoding="utf-8")
    (data / "journal" / ".gitignore").write_text(JOURNAL_GITIGNORE, encoding="utf-8")
    # What a run cancelled in the middle of `write_atomic` leaves behind.
    (data / "journal" / "lessons" / ".2026-12.md.k3j9.tmp").write_text("# half", encoding="utf-8")
    # The script sets a global git identity, so give it a throwaway global config.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        HOME=str(tmp_path),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=str(tmp_path / "gitconfig"),
        PRICE_HISTORY_DIR=str(data),
        GITHUB_WORKFLOW="journal",
    )

    subprocess.run(
        ["bash", str(ROOT / ".github" / "scripts" / "commit-price-history.sh")],
        check=True,
        capture_output=True,
        env=env,
        cwd=tmp_path,
    )

    pushed = subprocess.run(
        ["git", "--git-dir", str(origin), "ls-tree", "-r", "--name-only", "price-history"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    assert "journal/lessons/2026-11.md" in pushed
    assert not any(path.endswith(".tmp") for path in pushed)
