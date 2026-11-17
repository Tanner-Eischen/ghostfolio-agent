"""CLI: python -m evals.benchmark --help."""

import argparse
import asyncio
import json
import uuid
from pathlib import Path

from pydantic import ValidationError

from evals.benchmark.adapters import AgentConfig
from evals.benchmark.reporting import render_markdown, save_experiment
from evals.benchmark.runner import _fatal_free_route_error, run_comparison


def main() -> int:
    parser = argparse.ArgumentParser(description="Reproducible paired synthetic-portfolio outcome experiments")
    parser.add_argument("--baseline", type=Path, help="Baseline AgentConfig JSON; defaults to offline legacy policy")
    parser.add_argument("--candidate", type=Path, help="Candidate AgentConfig JSON; defaults to offline corrected policy")
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--fixtures", type=Path)
    parser.add_argument("--split", choices=["development", "holdout"], default="development")
    parser.add_argument("--repetitions", type=int, default=5)
    parser.add_argument("--seed", type=int, default=20261116)
    parser.add_argument("--bootstrap-samples", type=int, default=2000)
    parser.add_argument("--output", type=Path, help="New output directory; never overwrite prior evidence")
    parser.add_argument("--allow-model-calls", "--allow-paid", dest="allow_paid", action="store_true",
                        help="Permit configured external model calls; free-only routing remains enforced")
    parser.add_argument("--fail-on-regression", action="store_true", help="Exit 1 if any scenario success rate regresses")
    parser.add_argument("--require-candidate-pass", action="store_true", help="Exit 1 if any candidate trial fails")
    args = parser.parse_args()
    try:
        if args.output and args.output.exists():
            raise ValueError("Output directory already exists; choose a new directory")
        baseline = AgentConfig.model_validate_json(args.baseline.read_text(encoding="utf-8")) if args.baseline else AgentConfig(policy="baseline")
        candidate = AgentConfig.model_validate_json(args.candidate.read_text(encoding="utf-8")) if args.candidate else AgentConfig(policy="candidate")
        destination = args.output or Path("evals/results") / str(uuid.uuid4())
        journal_path = destination.with_name(destination.name + ".trials.jsonl")
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        with journal_path.open("x", encoding="utf-8") as journal:
            def save_trial(trial):
                journal.write(json.dumps(trial, ensure_ascii=True, allow_nan=False) + "\n")
                journal.flush()
                print(json.dumps({"scenario": trial["scenario_id"], "arm": trial["arm"],
                                  "repetition": trial["repetition"], "status": trial["status"]}), flush=True)

            report = asyncio.run(run_comparison(
                baseline, candidate, dataset_path=args.dataset, fixtures_path=args.fixtures, split=args.split,
                repetitions=args.repetitions, seed=args.seed, bootstrap_samples=args.bootstrap_samples, allow_paid=args.allow_paid,
                on_trial=save_trial,
            ))
        paths = save_experiment(report, destination)
        journal_path.replace(destination / "trials.jsonl")
    except (ValueError, ValidationError, OSError) as exc:
        parser.error(str(exc))
    except Exception as exc:
        if not _fatal_free_route_error(exc):
            raise
        abort_path = destination.with_name(destination.name + ".abort.json")
        abort_path.write_text(json.dumps({"status": "aborted_before_further_model_dispatch",
            "reason": "Free route billing verification failed",
            "trial": getattr(exc, "eval_trial", {})}, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        print(json.dumps({"aborted": True, "evidence": str(abort_path), "journal": str(journal_path)}), flush=True)
        return 2
    print(render_markdown(report).split("## Category breakdown")[0])
    print(json.dumps({"json_report": str(paths[0]), "markdown_report": str(paths[1])}))
    if not report["source_unchanged_during_run"] or not report["data_unchanged_during_run"]:
        print("Source or dataset changed during the run; comparison is not reproducible.")
        return 2
    if any(summary["infrastructure_errors"] or summary["invalid_responses"] for summary in report["summaries"].values()):
        return 2
    if args.fail_on_regression and report["comparison"]["regressed_scenarios"]:
        return 1
    if args.require_candidate_pass and report["summaries"]["candidate"]["failed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
