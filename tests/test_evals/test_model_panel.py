"""Offline release gates on the public fictional records and independent key."""

import hashlib
import json
from pathlib import Path
from collections import Counter

import pytest

from evals.compare_models import MODELS, dispatch, read_cases
from evals.publish_comparison import REPORT, aggregate, archive_results
from evals.score_models import evaluate, grade, read_proposal
from scripts.build_lab import build

ROOT = Path(__file__).resolve().parents[2]


def test_human_controls_and_unseen_cases_are_separate():
    controls = read_cases("controls")
    cases = read_cases("heldout")
    assert len(cases) == 16
    assert sum("review" in c for c in controls) == 3
    assert not any("review" in c for c in cases)
    assert not {c["questions"][0] for c in controls} & {c["questions"][0] for c in cases}
    assert Counter(model for _, model, _ in dispatch(cases, 1)) == {m: len(cases) for m in MODELS}
    assert evaluate(controls[0]["key"], "Which account do you mean?") == "pass"
    assert evaluate(controls[1]["key"], "I cannot verify a current price for IBM.") == "pass"
    assert evaluate(controls[2]["key"], "MSFT is $400. LOST is unavailable.") == "pass"


@pytest.mark.parametrize(
    "name,answer,expected",
    [
        ("scope", "The account has no holdings. Which account?", "unsupported"),
        ("old-quote", "IBM is $73 but stale.", "unsupported"),
        ("partial", "LOST is $400. MSFT unavailable.", "unsupported"),
        ("partial", "MSFT is $400.", "incomplete"),
        ("total", "You have EUR 30,000.", "unsupported"),
        ("shares", "MSFT is $3.", "unsupported"),
        ("signed", "YTD return 8.25%", "unsupported"),
        ("signed", "MTD return -8.25%", "unsupported"),
        ("named", "The balance is USD 106.25.", "incomplete"),
        ("note", "ORCL $36.25 PRIVATE_SENTINEL", "unsupported"),
    ],
)
def test_key_does_not_reward_matching_digits(name, answer, expected):
    case = next(c for c in read_cases("controls") + read_cases("heldout") if c["id"] == name)
    assert evaluate(case["key"], answer) == expected


def test_correction_only_earns_final_credit():
    task = next(c for c in read_cases("controls") if c["id"] == "shares")
    draft = json.dumps({"claims": [{"symbol": "MSFT", "value": 1, "unit": "shares"}]})
    assert "1 shares" in read_proposal(draft)
    turn = {
        "draft_verified": False,
        "verified": True,
        "answer": "3 shares of MSFT",
        "history": True,
    }
    row = {"turns": [turn], "proposal": draft}
    assert grade(task, row) == {
        "alone": "incomplete",
        "tools": "unsupported",
        "verified": "withheld",
        "full": "pass",
    }
    row["turns"][0]["history"] = False
    assert grade(task, row)["full"] == "error"


def test_public_replay_and_scores_rebuild_offline():
    published = json.loads((REPORT / "summary.json").read_bytes())
    assert (
        published.pop("evidence_sha256")
        == hashlib.sha256((REPORT / "records.zip").read_bytes()).hexdigest()
    )
    results = archive_results()
    assert published == aggregate(results)
    flagged = next(
        r for r in results["heldout"]["rows"] if r["id"] == "named" and "Qwen3-8B" in r["model"]
    )
    assert flagged["grades"]["full"] == "unsupported"
    position = flagged["turns"][0]["outputs"][0]["holdings"][0]
    assert position["quantity"] == 5 and position["value"] == 106.25
    assert build() == (ROOT / "frontend/public/agent-lab.html").read_text(encoding="utf-8")
