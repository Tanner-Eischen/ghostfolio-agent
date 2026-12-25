"""Apply revised criteria to immutable recorded answers without model calls."""

import argparse
import json
import uuid
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from evals.benchmark.dataset import load_dataset_snapshot
from evals.benchmark.grading import GRADER_VERSION, grade_turn
from evals.benchmark.provenance import sha256_file, source_manifest
from evals.benchmark.reporting import save_experiment
from evals.benchmark.schema import TrialReply
from evals.benchmark.statistics import paired_comparison, summarize


def regrade_report(original_path: Path, dataset_path: Path) -> dict:
    original = json.loads(original_path.read_text(encoding="utf-8"))
    dataset, dataset_hash = load_dataset_snapshot(dataset_path)
    if dataset.fixtures_version != original["dataset"]["fixtures_version"]:
        raise ValueError("Regrading cannot change the fixture world")
    scenarios = {scenario.id: scenario for scenario in dataset.scenarios}
    report = deepcopy(original)
    report["experiment_id"] = str(uuid.uuid4())
    report["created_at"] = datetime.now(UTC).isoformat()
    report["grader_version"] = GRADER_VERSION
    report["dataset"]["version"] = dataset.version
    report["dataset"]["sha256"] = dataset_hash
    report["regrading"] = {
        "original_experiment_id": original["experiment_id"],
        "original_report_sha256": sha256_file(original_path),
        "original_dataset_version": original["dataset"]["version"],
        "original_grader_version": original["grader_version"],
        "grading_provenance": source_manifest(),
        "new_model_calls": 0,
        "reason": "Correct overly restrictive criteria while preserving original inputs, answers, and inference evidence",
    }
    for trial in report["trials"]:
        scenario = scenarios.get(trial["scenario_id"])
        if scenario is None or any(trial[key] != getattr(scenario, key) for key in ("family", "category", "split", "fixture_id")):
            raise ValueError("Regrading requires matching scenario identities and fixture assignments")
        if len(trial["turns"]) > len(scenario.turns):
            raise ValueError("Recorded conversation exceeds the revised scenario")
        prior_calls = []
        for recorded, expected in zip(trial["turns"], scenario.turns, strict=False):
            if recorded["message"] != expected.message:
                raise ValueError("Regrading cannot change the user messages sent to the model")
            try:
                reply = TrialReply.model_validate(recorded["reply"])
                checks = grade_turn(reply, expected.reference, prior_calls=prior_calls)
                prior_calls.extend(reply.tool_calls)
                recorded["checks"] = [check.model_dump(mode="json") for check in checks]
                recorded["passed"] = bool(checks) and all(check.passed for check in checks if check.gating)
            except ValidationError:
                recorded["checks"] = [{"id": "answer_contract", "gating": True, "passed": False,
                                       "expected": "Valid current Answer contract", "actual": recorded["reply"]["outcome"],
                                       "error": "Recorded answer violates the current answer contract"}]
                recorded["passed"] = False
        complete = len(trial["turns"]) == len(scenario.turns)
        trial["passed"] = complete and not trial["errors"] and all(turn["passed"] for turn in trial["turns"])
        if trial["status"] in {"passed", "failed"}:
            trial["status"] = "passed" if trial["passed"] else "failed"
        else:
            trial["passed"] = False
    left = [trial for trial in report["trials"] if trial["arm"] == "baseline"]
    right = [trial for trial in report["trials"] if trial["arm"] == "candidate"]
    report["summaries"] = {"baseline": summarize(left), "candidate": summarize(right)}
    report["comparison"] = paired_comparison(left, right, seed=report["settings"]["seed"],
                                               bootstrap_samples=report["settings"]["bootstrap_samples"])
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--dataset", type=Path, default=Path("evals/benchmark/data/scenarios.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = regrade_report(args.report, args.dataset)
    paths = save_experiment(report, args.output)
    print(json.dumps({"new_model_calls": 0, "json_report": str(paths[0]), "markdown_report": str(paths[1])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
