"""No test may write to the job summary of the CI run that executes it."""

from __future__ import annotations

from pathlib import Path

CONFTEST = Path(__file__).resolve().parent / "conftest.py"


def test_a_test_that_writes_the_job_summary_leaves_the_runners_file_untouched(
    pytester, monkeypatch
):
    # Stands in for the file Actions names in GITHUB_STEP_SUMMARY while pytest runs.
    runner_summary = pytester.path / "runner-step-summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(runner_summary))
    pytester.makeconftest(CONFTEST.read_text(encoding="utf-8"))
    pytester.makepyfile(
        test_writer="""
        import os

        def test_stages_a_failed_status():
            # The append the entrypoints use to publish their status.
            if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
                with open(summary, "a", encoding="utf-8") as handle:
                    handle.write("Failed: SerpApi HTTP 429\\n")
        """
    )

    result = pytester.runpytest()

    result.assert_outcomes(passed=1)
    assert not runner_summary.exists()
