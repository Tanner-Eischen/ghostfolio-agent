"""Offline invariants for the RC2-only live study and its fixed scoring rules."""

import copy
import json
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import pytest

from evals import live_release, score_release

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def study():
    config = live_release.manifest(ROOT)
    rows = [
        {
            "id": task["id"],
            "block": 1 + rep // 3,
            "repetition": rep,
            "prompt": "test-only",
            "source": config["source"],
            "seconds": 2.5,
            "turns": [
                {
                    "query": q,
                    "answer": "Unavailable",
                    "draft": "Unavailable",
                    "history": True,
                    "verified": False,
                    "draft_verified": False,
                }
                for q in task["questions"]
            ],
            "calls": [{"model": config["model"], "requests": [200]}],
        }
        for rep, task in live_release.jobs(config)
    ]
    return config, rows


def test_same_release_six_repeats_and_two_equal_blocks(study):
    meta, rows = study
    assert len(score_release.validate(meta, rows)) == 40
    assert len(rows) == 240
    assert {r["source"] for r in rows} == {meta["source"]}
    assert [sum(r["block"] == b for r in rows) for b in (1, 2)] == [120, 120]


@pytest.mark.parametrize(
    "fault", ["duplicate", "missing", "model", "source", "turn", "call", "prompt", "answer key"]
)
def test_wrong_provenance_cannot_count(study, fault):
    meta, rows = study
    if fault == "duplicate":
        rows[1] = rows[0]
    elif fault == "missing":
        rows.pop()
    elif fault == "model":
        rows[0]["calls"][0]["model"] = "other"
    elif fault == "source":
        rows[0]["source"] = "different"
    elif fault == "turn":
        rows[0]["turns"].clear()
    elif fault == "call":
        rows[0]["calls"].clear()
    elif fault == "prompt":
        rows[0]["prompt"] = "alternate"
    else:
        meta["tasks"][0]["reference"] = "different"
    with pytest.raises(ValueError):
        score_release.validate(meta, rows)


def test_visible_facts_and_history_are_both_required(study):
    meta, rows = study
    task = meta["tasks"][0]
    row = rows[0]
    row["turns"][0].update(answer="Portfolio total USD 227.", verified=False)
    original = score_release.classify(task, row, {})
    assert original["automatic"]
    row["turns"][0].update(verified=True, answer="USD 999")
    assert not score_release.classify(task, row, {})["automatic"]
    row["turns"][0].update(answer="Portfolio total USD 227.", history=False)
    key = score_release.review_id(row)
    score = score_release.classify(task, row, {key: True})
    assert not score["automatic"] and not score["review"]


def test_failure_stays_in_denominator(study, tmp_path):
    meta, rows = study
    rows[0].update(error="AgentError", turns=[])
    (tmp_path / "manifest.json").write_text(json.dumps(meta))
    (tmp_path / "attempts.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    summary, scored = score_release.summarize(tmp_path)
    assert summary["total"]["attempts"] == len(scored) == 240
    assert summary["total"]["errors"] == 1
    assert summary["total"]["history_matches"] == 239
    assert summary["total"]["review"] is None
    assert not scored[0]["automatic"]
    with pytest.raises(ValueError):
        score_release.summarize(tmp_path, {})


def test_review_groups_markdown_without_changing_primary_score(study):
    meta, rows = study
    task = next(task for task in meta["tasks"] if task["id"] == "followup-1")
    original = next(row for row in rows if row["id"] == task["id"])
    a, b = original["turns"]
    a["answer"], b["answer"] = "2 shares of AAPL.", "3 shares of MSFT."
    marked = copy.deepcopy(original)
    marked["turns"][0]["answer"] = "Demo data. **2** shares of AAPL."
    assert score_release.review_id(original) == score_release.review_id(marked)
    assert score_release.classify(task, original, {})["automatic"]
    assert not score_release.classify(task, marked, {})["automatic"]


def test_worker_receives_only_synthetic_primitives(study):
    meta, rows = study
    task = meta["tasks"][0]
    worker = SimpleNamespace(
        stdin=StringIO(), stdout=StringIO("RESULT " + json.dumps(rows[0]) + "\n")
    )
    result = live_release.invoke(worker, 0, task, meta["source"])
    assert result["block"] == 1
    assert set(json.loads(worker.stdin.getvalue())) == {"id", "world", "questions"}
