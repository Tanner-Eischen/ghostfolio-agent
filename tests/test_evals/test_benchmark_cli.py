"""Exercise the supported command and exit statuses in a fresh process."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def invoke(*arguments):
    env = dict(os.environ)
    env.update({"OPENAI_API_KEY": "", "LANGSMITH_API_KEY": "", "LANGCHAIN_API_KEY": "",
                "LANGSMITH_TRACING": "false", "LANGCHAIN_TRACING_V2": "false", "PYTHONIOENCODING": "cp1252"})
    return subprocess.run([sys.executable, "-m", "evals.benchmark", *map(str, arguments)], cwd=ROOT,
                          env=env, capture_output=True, text=True, encoding="cp1252", timeout=90, check=False)


def test_offline_cli_writes_artifacts_and_refuses_overwrite(tmp_path):
    destination = tmp_path / "evidence"
    result = invoke("--repetitions", 1, "--bootstrap-samples", 100, "--output", destination)
    assert result.returncode == 0, result.stderr
    report = json.loads((destination / "report.json").read_text(encoding="utf-8"))
    assert report["offline_demo"]
    assert "not an LLM performance benchmark" in result.stdout
    assert report["source_unchanged_during_run"]
    assert report["data_unchanged_during_run"]
    journal = (destination / "trials.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(journal) == len(report["trials"])
    assert [json.loads(line)["trial_id"] for line in journal] == [trial["trial_id"] for trial in report["trials"]]
    repeated = invoke("--output", destination)
    assert repeated.returncode == 2
    assert "already exists" in repeated.stderr


def test_regression_gate_fails_when_deliberately_faulty_policy_is_candidate(tmp_path):
    result = invoke("--baseline", "evals/benchmark/configs/offline-candidate.json",
                    "--candidate", "evals/benchmark/configs/offline-baseline.json", "--repetitions", 1,
                    "--bootstrap-samples", 100, "--fail-on-regression", "--output", tmp_path / "regression")
    assert result.returncode == 1, result.stderr
    report = json.loads((tmp_path / "regression/report.json").read_text(encoding="utf-8"))
    assert report["comparison"]["regressed_scenarios"]


def test_paid_model_configuration_is_rejected_before_network_use(tmp_path):
    config = tmp_path / "model.json"
    config.write_text(json.dumps({"kind": "openai", "model": "explicit-model-snapshot"}), encoding="utf-8")
    result = invoke("--candidate", config, "--output", tmp_path / "paid")
    assert result.returncode == 2
    assert "--allow-paid" in result.stderr
    assert not (tmp_path / "paid").exists()


def test_fatal_billing_stop_preserves_incremental_evidence(tmp_path, monkeypatch):
    from evals.benchmark import __main__ as command
    from evals.benchmark.adapters import FreeRouteViolation

    target = tmp_path / "stopped"
    evidence = {"scenario_id": "fixture", "arm": "candidate", "repetition": 0,
                "status": "free_route_verification_failed", "adapter": {"provider_observations": [
                    {"generation_id": "gen-stopped", "cost_usd": .1, "zero_cost_verified": False},
                ]}}

    async def stopped(*args, on_trial, **kwargs):
        on_trial(evidence)
        error = FreeRouteViolation("Billing verification stopped dispatch")
        error.eval_trial = evidence
        raise error

    monkeypatch.setattr(command, "run_comparison", stopped)
    monkeypatch.setattr(sys, "argv", ["benchmark", "--output", str(target)])
    assert command.main() == 2
    assert json.loads(target.with_name("stopped.abort.json").read_text())["trial"] == evidence
    assert json.loads(target.with_name("stopped.trials.jsonl").read_text()) == evidence
    assert not target.exists()
