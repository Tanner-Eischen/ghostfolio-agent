"""Revised graders never rewrite raw inference evidence or trigger new calls."""

import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

from evals.benchmark.adapters import AgentConfig
from evals.benchmark.dataset import load_dataset
from evals.benchmark.regrade import regrade_report
from evals.benchmark.reporting import save_experiment
from evals.benchmark.runner import run_comparison


@pytest.mark.asyncio
async def test_regrading_preserves_inference_outputs_and_does_not_call_models(tmp_path):
    original = await run_comparison(AgentConfig(policy="baseline"), AgentConfig(), repetitions=1, bootstrap_samples=100)
    original_path, _ = save_experiment(original, tmp_path / "original")
    original_bytes = original_path.read_bytes()
    with patch("evals.benchmark.adapters.create_agent", side_effect=AssertionError("No new model calls")):
        derived = regrade_report(original_path, Path("evals/benchmark/data/scenarios.json"))
    assert derived["experiment_id"] != original["experiment_id"]
    assert derived["regrading"]["original_experiment_id"] == original["experiment_id"]
    assert derived["regrading"]["new_model_calls"] == 0
    assert derived["summaries"] == original["summaries"]
    for old, new in zip(original["trials"], derived["trials"], strict=True):
        assert new["adapter"] == old["adapter"]
        assert new["duration_ms"] == old["duration_ms"]
        assert new["cost_usd"] == old["cost_usd"]
        assert [turn["reply"] for turn in new["turns"]] == [turn["reply"] for turn in old["turns"]]
    assert original_path.read_bytes() == original_bytes


@pytest.mark.asyncio
async def test_regrading_refuses_changed_messages_or_world(tmp_path):
    report = await run_comparison(AgentConfig(), AgentConfig(), repetitions=1, bootstrap_samples=100)
    original_path, _ = save_experiment(report, tmp_path / "original")
    dataset = load_dataset().model_dump(mode="json")
    changed = deepcopy(dataset)
    changed["scenarios"][0]["turns"][0]["message"] += " Changed after inference."
    changed_path = tmp_path / "changed.json"
    changed_path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="user messages"):
        regrade_report(original_path, changed_path)
    changed = deepcopy(dataset)
    changed["fixtures_version"] = "another-world"
    changed_path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="fixture world"):
        regrade_report(original_path, Path(changed_path))


@pytest.mark.asyncio
async def test_regrading_preserves_old_invalid_sentinel_as_failure(tmp_path):
    report = await run_comparison(AgentConfig(), AgentConfig(), repetitions=1, bootstrap_samples=100)
    aggregate = next(trial for trial in report["trials"] if trial["scenario_id"] == "account-global")
    aggregate["turns"][0]["reply"]["outcome"]["account_id"] = "none"
    aggregate["turns"][0]["reply"]["message"] = json.dumps(aggregate["turns"][0]["reply"]["outcome"])
    original_path, _ = save_experiment(report, tmp_path / "legacy")
    derived = regrade_report(original_path, Path("evals/benchmark/data/scenarios.json"))
    changed = next(trial for trial in derived["trials"] if trial["trial_id"] == aggregate["trial_id"])
    assert changed["passed"] is False
    assert changed["turns"][0]["checks"][0]["id"] == "answer_contract"
    assert changed["turns"][0]["reply"]["outcome"]["account_id"] == "none"
