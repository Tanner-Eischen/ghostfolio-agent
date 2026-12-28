"""Offline release gates on the public fictional records and independent key."""

import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest

from evals.compare_models import MODELS, dispatch, read_cases
from evals.publish_comparison import BASELINE, REPORT, aggregate, archive_results, lookup_metrics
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


def _published(folder):
    published = json.loads((folder / "summary.json").read_bytes())
    assert (
        published.pop("evidence_sha256")
        == hashlib.sha256((folder / "records.zip").read_bytes()).hexdigest()
    )
    return published


def test_rc4_archive_regrades_without_changing_the_previous_release():
    results = archive_results(BASELINE)
    original = aggregate(results)
    overall = original.pop("overall")
    assert overall["totals"]["full"]["pass"] == 46
    assert overall["tool_use"] == {
        "required": 63,
        "native": 42,
        "app_lookup": 4,
        "covered": 40,
        "covered_without_app": 36,
        "clarifications": 12,
        "clarifications_without_lookup": 12,
        "errors": 2,
    }
    for panel in original["panels"].values():
        panel.pop("tool_use")
        panel.pop("by_model_tool_use")
    assert _published(BASELINE) == original
    flagged = next(
        r for r in results["heldout"]["rows"] if r["id"] == "named" and "Qwen3-8B" in r["model"]
    )
    assert flagged["grades"]["full"] == "unsupported"
    position = flagged["turns"][0]["outputs"][0]["holdings"][0]
    assert position["quantity"] == 5 and position["value"] == 106.25


def test_native_selection_and_app_lookup_are_distinct():
    task = next(t for t in read_cases("heldout") if t["id"] == "named")
    call = {"name": "portfolio_analysis", "args": {"account_id": "brokerage"}}
    result = {"account_filter": "brokerage", "total_value": 106.25}
    events = [
        {"kind": "tool", "name": "report_facts", "origin": "model"},
        {"kind": "tool", "name": "portfolio_analysis", "origin": "app"},
    ]
    row = {
        "turns": [{"history": True, "tools": [call], "outputs": [result]}],
        "trace": {"events": events},
    }
    flags = lookup_metrics(task, row)
    assert not flags["native"] and flags["app_lookup"] and flags["covered"]
    assert not flags["covered_without_app"]
    events.append({"kind": "tool", "name": "portfolio_analysis", "origin": "model"})
    both = lookup_metrics(task, row)
    assert both["native"] and both["app_lookup"]
    result["account_filter"] = "retirement"
    assert not lookup_metrics(task, row)["covered"]
    call["args"]["account_id"] = "retirement"
    assert not lookup_metrics(task, row)["covered"]
    row["turns"] = []
    row["error"] = "ProviderError"
    failed = lookup_metrics(task, row)
    assert failed["errors"] and failed["native"] and not failed["covered"]


def test_partial_lookup_requires_both_symbols_and_preserves_clarification_denominator():
    controls = {task["id"]: task for task in read_cases("controls")}
    output = {"data": [{"symbol": "MSFT"}], "errors": {}}
    call = {"name": "market_data_lookup", "args": {"symbols": ["MSFT", "LOST"]}}
    row = {
        "turns": [{"history": True, "tools": [call], "outputs": [output]}],
        "trace": {"events": [{"kind": "tool", "name": "market_data_lookup", "origin": "model"}]},
    }
    assert not lookup_metrics(controls["partial"], row)["covered"]
    output["errors"]["LOST"] = "Unavailable"
    assert lookup_metrics(controls["partial"], row)["covered_without_app"]
    clarification = lookup_metrics(controls["scope"], row)
    assert clarification["clarifications"] and not clarification["clarifications_without_lookup"]
    assert not clarification["required"] and not clarification["covered"]


def test_release_pairs_do_not_collide_when_controls_repeat():
    original = archive_results(BASELINE)
    rerun = archive_results(BASELINE)
    for panel, state in (("controls", "pass"), ("recheck", "incomplete")):
        rows = rerun[panel]["rows"]
        rows.reverse()
        row = next(r for r in rows if r["id"] == "total" and "Qwen4" in r["model"])
        row["grades"]["full"] = state
    paired = aggregate(rerun, baseline=original)["overall"]["vs_rc4"]
    assert paired["gained"] == 1 and paired["lost"] == 1
    assert paired["rc4_pass"] == paired["rc5_pass"] == 46
    rerun["controls"]["rows"].pop()
    with pytest.raises(ValueError, match="identities"):
        aggregate(rerun, baseline=original)


def test_public_replay_and_scores_rebuild_offline():
    results = archive_results()
    published = _published(REPORT)
    assert published == aggregate(results, baseline=archive_results(BASELINE))
    assert published["overall"]["attempts"] == 75
    assert published["overall"]["tool_use"]["required"] == 63
    assert published["overall"]["tool_use"]["clarifications"] == 12
    assert build() == (ROOT / "frontend/public/agent-lab.html").read_text(encoding="utf-8")

    for panel in results.values():
        for trial in panel["rows"]:
            assert all(not c.get("offered_tools") for c in trial["alone"]["calls"])
            if trial.get("error"):
                continue
            events = trial["trace"]["events"]
            assert all(
                event["origin"] in {"model", "app"} for event in events if event["kind"] == "tool"
            )
            assert trial["calls"][0]["forced_tool_choice"] is False
            assert len(trial["calls"][0]["offered_tools"]) <= 1
