"""Setup shared by every test in this directory."""

from __future__ import annotations

from pathlib import Path

import pytest

# Runs an inner test session, so test_job_summary.py can check the fixture below against
# a real job-summary file.
pytest_plugins = ["pytester"]


@pytest.fixture(autouse=True)
def isolated_step_summary(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> Path:
    """Point GITHUB_STEP_SUMMARY at a throwaway file for the duration of each test.

    GitHub Actions sets it for every step, including the one that runs pytest, and the
    entrypoints append their status to it. Tests drive those entrypoints with staged
    outcomes, so without this a green CI run appended statuses like "Failed: SerpApi
    HTTP 429" and test-sized eval scorecards to its own job summary. The file sits in
    its own directory so it never appears in a test's ``tmp_path``. A test that checks
    what was written can request this fixture by name.
    """
    summary = tmp_path_factory.mktemp("step-summary") / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    return summary
