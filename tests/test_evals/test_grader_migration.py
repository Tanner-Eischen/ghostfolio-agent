"""A change of grader must not silently rewrite the published RC2 study."""

from pathlib import Path

from evals.regrade_releases import comparison, read_archive


def test_rc2_historical_score_and_regrade_are_separate():
    archive = Path(__file__).resolve().parents[2] / "docs/evaluations/rc2-live/records.zip"
    result = comparison(*read_archive(archive))
    assert result["totals"] == {
        "attempts": 240,
        "v1": 226,
        "v2": 239,
        "post_study": 239,
        "review": 239,
        "newly_credited": 14,
        "newly_rejected": 1,
        "disagreements_v1": 15,
        "disagreements_v2": 0,
    }
    assert len(result["changed_attempts"]) == 15
    assert result["account_clarification"] == {
        "attempts": 12,
        "passed": 11,
        "without_lookup": 11,
        "with_matching_history": 12,
    }
    assert [row for row in result["changed_attempts"] if not row["v2"]] == [
        {"id": "ambiguity-4", "repeat": 4, "v1": True, "v2": False, "review": False}
    ]
