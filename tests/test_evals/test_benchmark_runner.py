"""Paired experiments exercise isolation, provenance, errors, and report math."""

import asyncio
import hashlib
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from evals.benchmark.adapters import AgentConfig, create_agent
from evals.benchmark.dataset import load_dataset, load_fixtures
from evals.benchmark.provenance import source_manifest
from evals.benchmark.reporting import render_markdown, save_experiment
from evals.benchmark.runner import run_comparison, run_trial
from evals.benchmark.schema import Usage
from evals.benchmark.statistics import paired_comparison, summarize


def trial(scenario, passed, repetition=0, family=None, arm="baseline", cost=None):
    return {"scenario_id": scenario, "family": family or scenario, "category": "correctness", "arm": arm,
            "passed": passed, "status": "passed" if passed else "failed", "repetition": repetition,
            "duration_ms": 10.0, "cost_usd": cost, "input_tokens": None, "output_tokens": None}


def first_scenario():
    scenario = load_dataset().scenarios[0]
    fixture = load_fixtures().fixtures[scenario.fixture_id].model_dump(mode="json")
    return scenario, fixture


def test_repetitions_do_not_inflate_paired_bootstrap_units():
    left = [trial("one", False, repeat) for repeat in range(5)] + [trial("two", True, repeat) for repeat in range(5)]
    right = [trial("one", True, repeat, arm="candidate") for repeat in range(5)] + [trial("two", True, repeat, arm="candidate") for repeat in range(5)]
    comparison = paired_comparison(left, right, seed=7)
    assert comparison["independent_families"] == 2
    assert comparison["task_success_delta"] == .5
    assert comparison["improved_scenarios"] == ["one"]
    assert comparison["regressed_scenarios"] == []
    assert comparison == paired_comparison(left, right, seed=7)
    # One family with variants remains one resampling unit.
    for row in left + right:
        row["family"] = "same-family"
    assert paired_comparison(left, right, seed=7)["independent_families"] == 1


def test_statistics_report_all_trial_reliability_and_unknown_cost():
    rows = [trial("one", True), trial("one", False, 1), trial("two", True), trial("two", True, 1)]
    summary = summarize(rows)
    assert summary["task_success_rate"] == .75
    assert summary["first_attempt_success_rate"] == 1
    assert summary["all_trials_success_rate"] == .5
    assert summary["cost_usd"] is None
    rows[0]["cost_usd"] = 1
    assert summarize(rows)["cost_usd"] is None  # Partial billing cannot masquerade as total cost.
    with pytest.raises(ValueError, match="matching unique"):
        paired_comparison(rows, [trial("different", True)], seed=1)
    with pytest.raises(ValueError, match="matching unique"):
        paired_comparison([trial("one", True), trial("one", True)], [trial("one", True)], seed=1)
    with pytest.raises(ValueError, match="metadata"):
        paired_comparison([trial("one", True, family="original")], [trial("one", True, family="different")], seed=1)


def test_source_hash_identifies_dirty_source_and_excludes_runtime_data(tmp_path):
    (tmp_path / "src").mkdir()
    source = tmp_path / "src" / "code.py"
    source.write_text("x=1\n", encoding="utf-8")
    (tmp_path / "evals" / "results").mkdir(parents=True)
    secret = tmp_path / ".env"
    secret.write_text("API_ACCESS_TOKEN=do-not-record", encoding="utf-8")
    first = source_manifest(tmp_path)
    assert "do-not-record" not in json.dumps(first)
    (tmp_path / "evals" / "results" / "old.json").write_text("{}", encoding="utf-8")
    assert source_manifest(tmp_path)["source_sha256"] == first["source_sha256"]
    source.write_text("x=2\n", encoding="utf-8")
    assert source_manifest(tmp_path)["source_sha256"] != first["source_sha256"]


@pytest.mark.asyncio
async def test_real_offline_comparison_has_unique_isolated_trials_and_reproducible_scores():
    seen = []

    def factory(config, fixture):
        assert "reference" not in json.dumps(fixture)
        seen.append(fixture)
        return create_agent(config, fixture)

    report = await run_comparison(AgentConfig(policy="baseline"), AgentConfig(policy="candidate"),
                                  repetitions=2, seed=17, bootstrap_samples=100, agent_factory=factory)
    assert report["offline_demo"]
    assert report["summaries"]["candidate"]["infrastructure_errors"] == 0
    assert report["summaries"]["candidate"]["invalid_responses"] == 0
    assert len(report["trials"]) == len(seen)
    assert len({row["trial_id"] for row in report["trials"]}) == len(seen)
    assert len({row["session_id"] for row in report["trials"]}) == len(seen)
    assert len({id(fixture) for fixture in seen}) == len(seen)
    assert report["dataset"]["sha256"]
    assert report["provenance"]["source_sha256"]
    assert report["grader_version"]
    repeated = await run_comparison(AgentConfig(policy="baseline"), AgentConfig(policy="candidate"),
                                   repetitions=2, seed=17, bootstrap_samples=100)
    assert report["experiment_id"] != repeated["experiment_id"]
    assert report["comparison"] == repeated["comparison"]
    assert report["summaries"]["baseline"]["by_scenario"] == repeated["summaries"]["baseline"]["by_scenario"]
    assert report["summaries"]["candidate"]["by_scenario"] == repeated["summaries"]["candidate"]["by_scenario"]
    assert "not an LLM performance benchmark" in render_markdown(report)
    assert "unavailable" in render_markdown(report)


@pytest.mark.asyncio
async def test_trial_errors_and_timeouts_fail_and_always_close():
    scenario, fixture = first_scenario()
    closed = []

    class Broken:
        metadata = {}

        async def turn(self, message, session):
            raise OSError("provider unavailable")

        async def aclose(self):
            closed.append(True)

    row = await run_trial(scenario, fixture, AgentConfig(), experiment_id="exp", repetition=0,
                          arm="candidate", agent_factory=lambda *args: Broken())
    assert not row["passed"]
    assert row["status"] == "infrastructure_error"
    assert row["cost_usd"] is None
    assert closed == [True]

    class Slow(Broken):
        async def turn(self, message, session):
            await asyncio.sleep(1)

    row = await run_trial(scenario, fixture, AgentConfig(timeout_seconds=.001), experiment_id="exp", repetition=0,
                          arm="candidate", agent_factory=lambda *args: Slow())
    assert row["status"] == "infrastructure_error"
    assert closed == [True, True]


@pytest.mark.asyncio
async def test_malformed_output_does_not_count_as_success():
    scenario, fixture = first_scenario()

    class Malformed:
        metadata = {}

        async def turn(self, message, session):
            return {"message": "Everything is good", "outcome": {"status": "ok", "total_value": float("nan")}}

        async def aclose(self):
            pass

    row = await run_trial(scenario, fixture, AgentConfig(), experiment_id="exp", repetition=0,
                          arm="candidate", agent_factory=lambda *args: Malformed())
    assert not row["passed"]
    assert row["status"] == "invalid_response"


@pytest.mark.asyncio
async def test_live_calls_require_explicit_opt_in_before_factory_runs():
    with pytest.raises(ValueError, match="allow_paid"):
        await run_comparison(AgentConfig(kind="openai", model="explicit-model-snapshot"), AgentConfig())
    with pytest.raises(ValueError, match="Repetitions"):
        await run_comparison(AgentConfig(), AgentConfig(), repetitions=0)


@pytest.mark.asyncio
async def test_missing_model_credentials_fail_before_any_trial(monkeypatch):
    monkeypatch.setattr("src.utils.config.get_settings", lambda: SimpleNamespace(openai_api_key=""))
    factory = Mock(side_effect=AssertionError("A model trial must not start"))
    with pytest.raises(ValueError, match="no model trials were started"):
        await run_comparison(AgentConfig(kind="openai", model="explicit-model"), AgentConfig(),
                             allow_paid=True, agent_factory=factory)
    factory.assert_not_called()


@pytest.mark.asyncio
async def test_dataset_hash_identifies_bytes_actually_parsed_during_concurrent_edit(tmp_path, monkeypatch):
    data = load_dataset().model_dump(mode="json")
    data["scenarios"] = [data["scenarios"][0]]
    target = tmp_path / "scenarios.json"
    raw = json.dumps(data).encode()
    target.write_bytes(raw)
    original_read = Path.read_bytes
    mutated = False

    def concurrent_edit(path):
        nonlocal mutated
        content = original_read(path)
        if path == target and not mutated:
            mutated = True
            changed = json.loads(content)
            changed["scenarios"][0]["turns"][0]["message"] = "Changed after the bytes were read"
            target.write_text(json.dumps(changed), encoding="utf-8")
        return content

    monkeypatch.setattr(Path, "read_bytes", concurrent_edit)
    report = await run_comparison(AgentConfig(), AgentConfig(), dataset_path=target,
                                  repetitions=1, bootstrap_samples=100)
    assert report["dataset"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert not report["data_unchanged_during_run"]
    assert report["trials"][0]["turns"][0]["message"] == data["scenarios"][0]["turns"][0]["message"]


@pytest.mark.asyncio
async def test_known_usage_costs_and_report_roundtrip(tmp_path):
    scenario, fixture = first_scenario()
    actual_agent = create_agent(AgentConfig(), deepcopy(fixture))

    class Measured:
        metadata = actual_agent.metadata

        async def turn(self, message, session):
            reply = await actual_agent.turn(message, session)
            return reply.model_copy(update={"usage": Usage(input_tokens=100, output_tokens=50)}).model_dump()

        async def aclose(self):
            await actual_agent.aclose()

    row = await run_trial(scenario, fixture, AgentConfig(price_input_per_million=2, price_output_per_million=4),
                          experiment_id="exp", repetition=0, arm="candidate", agent_factory=lambda *args: Measured())
    assert row["cost_usd"] == pytest.approx(len(scenario.turns) * .0004)
    report = await run_comparison(AgentConfig(), AgentConfig(), repetitions=1, bootstrap_samples=100)
    json_path, markdown_path = save_experiment(report, tmp_path / "experiment")
    assert json.loads(json_path.read_text(encoding="utf-8"))["comparison"] == report["comparison"]
    assert markdown_path.read_text(encoding="utf-8").startswith("# Paired")
    with pytest.raises(FileExistsError):
        save_experiment(report, tmp_path / "experiment")


def test_reporting_does_not_convert_unknown_usage_to_zero():
    assert summarize([trial("one", True)])["usage_coverage"] == 0


@pytest.mark.asyncio
async def test_wrapped_free_route_failure_saves_evidence_and_stops_dispatch(monkeypatch):
    from evals.benchmark.adapters import FreeRouteViolation

    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-router-secret")
    closed, saved, created = [], [], []

    class Violation:
        metadata = {"provider_observations": [{"generation_id": "gen-guard", "cost_usd": .1, "zero_cost_verified": False}]}

        async def turn(self, message, session_id):
            try:
                raise FreeRouteViolation("Billing was not zero")
            except FreeRouteViolation as exc:
                raise RuntimeError("Wrapped transport error") from exc

        async def aclose(self):
            closed.append(True)

    def factory(*args):
        created.append(True)
        return Violation()

    config = AgentConfig(kind="openrouter", model="vendor/model:free", provider_slug="vendor")
    with pytest.raises(RuntimeError, match="Wrapped"):
        await run_comparison(config, config, allow_paid=True, repetitions=1, bootstrap_samples=100,
                             agent_factory=factory, on_trial=saved.append)
    assert created == [True]
    assert closed == [True]
    assert len(saved) == 1
    assert saved[0]["status"] == "free_route_verification_failed"
    assert saved[0]["adapter"]["provider_observations"][0]["generation_id"] == "gen-guard"


@pytest.mark.asyncio
async def test_verified_provider_zero_cost_is_known_without_configured_prices():
    scenario, fixture = first_scenario()
    local = create_agent(AgentConfig(), fixture)

    class Verified:
        metadata = {"provider_observations": [{"generation_id": "gen-zero", "cost_usd": 0, "zero_cost_verified": True}]}

        async def turn(self, message, session_id):
            return await local.turn(message, session_id)

        async def aclose(self):
            await local.aclose()

    config = AgentConfig(kind="openrouter", model="vendor/model:free", provider_slug="vendor")
    row = await run_trial(scenario, fixture, config, experiment_id="zero", repetition=0,
                          arm="candidate", agent_factory=lambda *args: Verified())
    assert row["cost_usd"] == 0
    assert row["cost_source"] == "verified_provider_usage"
