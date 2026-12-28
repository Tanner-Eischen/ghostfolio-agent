"""Offline checks on the original comparison records, plus targeted counterexamples."""

import json
import shutil
import socket
import sys
from copy import deepcopy
from zipfile import ZipFile

import pytest

from evals.diagnose_failures import RELEASES, describe, diagnose, load, main, pair
from evals.publish_comparison import REPORT, archive_results
from evals.score_models import evaluate, grade


def test_all_published_scores_and_original_review_labels_are_preserved(monkeypatch):
    def offline(*args, **kwargs):
        pytest.fail("diagnostics attempted a network connection")

    monkeypatch.setattr(socket.socket, "connect", offline)
    for name, folder in RELEASES.items():
        before = {f: f.read_bytes() for f in folder.iterdir() if f.is_file()}
        summary = json.loads((folder / "summary.json").read_bytes())
        actual = diagnose(name)["summary"]
        if "total" in summary:
            assert actual["attempts"] == summary["total"]["attempts"] == 240
            assert actual["final"]["pass"] == summary["total"]["automatic"]
            assert actual["review"]["pass"] == summary["total"]["review"]
        else:
            assert actual["attempts"] == 75
            assert actual["final"]["pass"] == sum(
                p["totals"]["full"]["pass"] for p in summary["panels"].values()
            )
        assert before == {f: f.read_bytes() for f in folder.iterdir() if f.is_file()}


def test_rc5_triages_five_misses_and_keeps_successful_retry_separate():
    report = diagnose()
    s = report["summary"]
    assert s["final"] == {"pass": 70, "error": 1, "unsupported": 3, "incomplete": 1}
    assert s["paired"] == {"same_pass": 44, "gained": 26, "lost": 2, "same_miss": 3}
    assert s["draft_miss_final_pass"] == 25
    assert s["flagged"] == len(report["trials"]) == 5
    assert all("detail" not in r for r in report["trials"])
    by_identity = {(t["panel"], t["case"], t["model"].split("/")[1]): t for t in report["trials"]}
    assert {k: r["category"] for k, r in by_identity.items()} == {
        ("controls", "partial", "Qwen3-8B"): "provider_error",
        ("controls", "shares", "Qwen3-8B"): "extra_numbers",
        ("heldout", "named", "Qwen3-8B"): "extra_numbers",
        ("heldout", "named", "Qwen4-35B-A3B"): "extra_numbers",
        ("recheck", "shares", "Qwen3-8B"): "verifier_review",
    }
    outage = by_identity["controls", "partial", "Qwen3-8B"]
    assert outage["events"][-1]["status"] == "error"
    assert outage["events"][-2]["kind"] == "tool"
    assert outage["retry_grades"] == ["pass"]
    assert outage["grades"]["full"] == "error"
    assert outage["change"] == "lost"


def test_evidence_can_explain_a_strict_grader_miss():
    report = diagnose(panel="heldout", case="named", model="qwen4", detail=True)
    (t,) = report["trials"]
    assert t["category"] == "extra_numbers"
    assert t["grades"]["verified"] == "unsupported"
    assert t["detail"]["expected"]["amount"] == 106.25
    assert t["detail"]["tools"][0]["args"]["account_id"] == "brokerage"
    assert t["detail"]["outputs"][0]["holdings"][0]["quantity"] == 5
    assert "5 shares" in t["detail"]["answer"]
    assert "just its balance" in t["detail"]["questions"][0]


def test_control_and_recheck_have_distinct_outcomes_with_the_same_task_and_model():
    s = diagnose(case="shares", model="Qwen3", detail=True)
    rows = {r["panel"]: r for r in s["trials"]}
    assert set(rows) == {"controls", "recheck"}
    assert rows["controls"]["grades"]["full"] == "unsupported"
    assert rows["recheck"]["grades"]["verified"] == "withheld"
    assert "this holding" in rows["recheck"]["detail"]["draft"]
    assert rows["recheck"]["triggers"]


def test_replay_verifier_and_grader_independently_with_a_mismatched_holding():
    from src.verification.grounding import check_financial_answer

    (trial,) = diagnose(panel="recheck", case="shares", model="Qwen3", detail=True)["trials"]
    detail = trial["detail"]
    question = detail["questions"][0]
    outputs = detail["outputs"]
    key = detail["expected"]
    # The original gate withheld the ambiguous draft. Make its second subject
    # explicit without changing either number and then swap only the value.
    assert trial["grades"]["verified"] == "withheld"
    explicit = detail["draft"].replace("this holding", "your MSFT holdings")
    assert not check_financial_answer(explicit, outputs, question)
    assert evaluate(key, explicit) == "unsupported"
    wrong = deepcopy(outputs)
    next(h for h in wrong[0]["holdings"] if h["symbol"] == "MSFT")["value"] = 159
    assert check_financial_answer(explicit, wrong, question)
    brief = "You own 3 shares of MSFT."
    assert not check_financial_answer(brief, outputs, question)
    assert evaluate(key, brief) == "pass"


def test_app_reads_are_not_credited_to_the_model():
    report = diagnose(model="Llama", include_all=True)
    s = report["summary"]
    assert s["attempts"] == s["final"]["pass"] == 25
    assert s["draft_passes"] == diagnose("rc4", model="Llama")["summary"]["draft_passes"] == 5
    assert s["lookups"]["native"] == 0
    assert s["lookups"]["covered"] == s["lookups"]["app_lookup"] == 21
    assert s["lookups"]["clarifications_without_lookup"] == 4
    (both,) = diagnose(case="flat", model="Qwen4")["trials"]
    assert both["lookup"]["native"] and both["lookup"]["app_lookup"]
    assert not both["lookup"]["covered_without_app"]


def test_clean_grades_can_still_lack_a_lookup_or_fail_review():
    report = diagnose("rc4", detail=True)
    (suspicious,) = [t for t in report["trials"] if t["grades"]["full"] == "pass"]
    assert suspicious["category"] == "missing_lookup"
    assert suspicious["case"] == "old-quote"
    assert "market_data_lookup" in suspicious["detail"]["answer"]
    assert not suspicious["detail"]["tools"]
    assert not suspicious["lookup"]["native"]
    (old,) = diagnose("rc2", case="ambiguity-4", repeat=4)["trials"]
    assert old["category"] == "review_disagreement"
    assert old["grades"]["full"] == "pass" and old["grades"]["review"] == "miss"
    assert diagnose("rc3")["summary"]["categories"]["review_disagreement"] == 2


def test_rc4_withheld_passing_drafts_and_invalid_arguments():
    summary = diagnose("rc4", panel="heldout")["summary"]
    assert summary["draft_pass_final_miss"] == 4
    assert summary["draft_miss_final_pass"] == 3
    (split,) = diagnose("rc4", case="split", model="Qwen3")["trials"]
    assert split["category"] == "verifier_review"
    assert split["grades"]["tools"] == "pass" and split["grades"]["verified"] == "withheld"
    (invalid,) = diagnose("rc4", case="total", panel="controls", model="Qwen4", detail=True)[
        "trials"
    ]
    assert invalid["category"] == "tool_error"
    assert invalid["detail"]["tools"][0]["args"]["account_id"] == "null"


def test_changed_scope_history_and_postprocessing_route_to_different_checks():
    panel = archive_results(REPORT)["controls"]
    task = next(t for t in panel["study"]["tasks"] if t["id"] == "shares")
    source = next(
        r for r in panel["rows"] if r["id"] == "shares" and r["grades"]["verified"] == "pass"
    )
    for failure in ("wrong_scope", "history_error", "finalization"):
        row = deepcopy(source)
        turn = row["turns"][0]
        if failure == "wrong_scope":
            turn["outputs"][0]["account_filter"] = "different"
        elif failure == "history_error":
            turn["history"] = False
        else:
            turn["answer"] = "You own 42 shares of MSFT."
        row["grades"] = grade(task, row)
        assert describe("controls", task, row)["category"] == failure


def test_new_panel_refuses_partial_or_mismatched_results(tmp_path):
    with ZipFile(REPORT / "records.zip") as archive:
        for name in ("manifest.json", "attempts.jsonl"):
            (tmp_path / name).write_bytes(archive.read(f"heldout/{name}"))
    assert diagnose(tmp_path)["summary"]["attempts"] == 48
    attempts = tmp_path / "attempts.jsonl"
    lines = attempts.read_bytes().splitlines()
    attempts.write_bytes(b"\n".join(lines[:-1]))
    with pytest.raises(ValueError, match="Incomplete"):
        load(tmp_path)
    attempts.write_bytes(b"\n".join([lines[1], *lines[1:]]))
    with pytest.raises(ValueError, match="duplicate"):
        load(tmp_path)


def test_refuses_corrupt_archive_and_mispaired_inputs(tmp_path):
    for name in ("records.zip", "summary.json", "retries.jsonl"):
        shutil.copyfile(REPORT / name, tmp_path / name)
    retry = json.loads((tmp_path / "retries.jsonl").read_bytes())
    retry["primary_started"] = "different"
    (tmp_path / "retries.jsonl").write_text(json.dumps(retry))
    with pytest.raises(ValueError, match="Unmatched diagnostic retry"):
        load(tmp_path)
    with (tmp_path / "records.zip").open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(ValueError, match="digest"):
        load(tmp_path)
    a, b = load("rc5"), load("rc4")
    b.reverse()
    pair(a, b)
    assert sum(t["change"] == "lost" for t in a) == 2
    b[0]["context_id"] = "different world"
    with pytest.raises(ValueError, match="changed"):
        pair(a, b)
    with pytest.raises(ValueError, match="unique matched"):
        pair(a, b[:-1])


@pytest.mark.parametrize(
    "filters", [{"model": "Qwen"}, {"panel": "invalid"}, {"case": "unknown"}, {"repeat": 99}]
)
def test_bad_filters_fail_instead_of_claiming_no_errors(filters):
    with pytest.raises(ValueError):
        diagnose(**filters)


def test_json_cli(monkeypatch, capsys):
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "diagnose",
            "--run",
            "rc5",
            "--panel",
            "controls",
            "--case",
            "partial",
            "--model",
            "llama",
            "--json",
            "--detail",
        ],
    )
    main()
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["lookups"]["required"] == 1
    assert type(report["summary"]["lookups"]["required"]) is int
    (t,) = report["trials"]
    assert t["category"] == "app_lookup_pass"
    assert t["change"] == "gained" and t["baseline"]["category"] == "missing_lookup"
    assert "283.11" in t["detail"]["proposal"] and "400.00" in t["detail"]["answer"]
