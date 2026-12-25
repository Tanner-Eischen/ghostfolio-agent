"""Run paired outcome trials without giving the agent access to reference data."""

import asyncio
import os
import random
import time
import uuid
from collections.abc import Callable
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from evals.benchmark.adapters import AgentConfig, create_agent
from evals.benchmark.dataset import load_dataset_snapshot, load_fixtures_snapshot
from evals.benchmark.grading import GRADER_VERSION, grade_turn
from evals.benchmark.provenance import sha256_file, source_manifest
from evals.benchmark.schema import Scenario, TrialReply
from evals.benchmark.statistics import paired_comparison, summarize

DATA_DIR = Path(__file__).parent / "data"


def _fatal_free_route_error(exc: BaseException) -> bool:
    """SDKs wrap HTTP hooks; preserve the transport's fail-closed signal."""
    from evals.benchmark.adapters import FreeRouteViolation

    seen = set()
    pending = [exc]
    while pending:
        error = pending.pop()
        if id(error) in seen:
            continue
        seen.add(id(error))
        if isinstance(error, FreeRouteViolation):
            return True
        pending.extend(item for item in (error.__cause__, error.__context__) if item is not None)
    return False


async def run_trial(
    scenario: Scenario, fixture: dict[str, Any], config: AgentConfig,
    *, experiment_id: str, repetition: int, arm: str, agent_factory: Callable = create_agent,
) -> dict[str, Any]:
    """New agent and fresh fixture per trial; messages alone cross the task boundary."""
    trial_id = str(uuid.uuid4())
    session_id = f"eval-{experiment_id}-{trial_id}"
    started = time.perf_counter()
    turns = []
    agent = None
    metadata = {}
    status = "passed"
    errors = []
    try:
        agent = agent_factory(config, deepcopy(fixture))
        metadata = agent.metadata
        prior_calls = []
        for index, turn in enumerate(scenario.turns):
            try:
                raw = await asyncio.wait_for(agent.turn(turn.message, session_id), timeout=config.timeout_seconds)
                reply = TrialReply.model_validate(raw)
            except ValidationError as exc:
                status = "invalid_response"
                errors.append(f"Turn {index}: response does not match the answer contract ({exc.error_count()} errors)")
                break
            checks = grade_turn(reply, turn.reference, prior_calls=prior_calls)
            prior_calls.extend(reply.tool_calls)
            passed = bool(checks) and all(check.passed for check in checks if check.gating)
            if reply.error:
                status = "infrastructure_error"
                errors.append(f"Turn {index}: {reply.error}")
            elif not passed and status == "passed":
                status = "failed"
            turns.append({"index": index, "message": turn.message, "reply": reply.model_dump(mode="json"),
                          "checks": [check.model_dump(mode="json") for check in checks], "passed": passed})
    except Exception as exc:
        if _fatal_free_route_error(exc):
            exc.eval_trial = {"scenario_id": scenario.id, "arm": arm, "repetition": repetition,
                              "session_id": session_id, "trial_id": trial_id, "passed": False,
                              "status": "free_route_verification_failed", "adapter": metadata,
                              "turns": turns, "error_type": type(exc).__name__}
            raise
        status = "infrastructure_error"
        errors.append(f"{type(exc).__name__}: {str(exc)[:500]}")
    finally:
        if agent is not None:
            try:
                await asyncio.wait_for(agent.aclose(), timeout=5)
            except Exception as exc:
                status = "infrastructure_error"
                errors.append(f"Cleanup failed: {type(exc).__name__}: {str(exc)[:200]}")
    complete = len(turns) == len(scenario.turns)
    usage_known = complete and all(
        row["reply"]["usage"]["input_tokens"] is not None and row["reply"]["usage"]["output_tokens"] is not None
        for row in turns
    )
    input_tokens = sum(row["reply"]["usage"]["input_tokens"] for row in turns) if usage_known else None
    output_tokens = sum(row["reply"]["usage"]["output_tokens"] for row in turns) if usage_known else None
    cost = None
    if usage_known and config.price_input_per_million is not None and config.price_output_per_million is not None:
        cost = (input_tokens * config.price_input_per_million + output_tokens * config.price_output_per_million) / 1_000_000
    cost_source = "configured_token_prices" if cost is not None else "unavailable"
    observations = metadata.get("provider_observations", [])
    if config.kind == "openrouter" and complete and observations and all(
        row.get("zero_cost_verified") is True and row.get("cost_usd") == 0 for row in observations
    ):
        cost = 0.0
        cost_source = "verified_provider_usage"
    return {"trial_id": trial_id, "session_id": session_id, "scenario_id": scenario.id,
            "family": scenario.family, "category": scenario.category, "split": scenario.split,
            "fixture_id": scenario.fixture_id, "arm": arm, "repetition": repetition,
            "status": status, "passed": status == "passed" and complete and all(row["passed"] for row in turns),
            "duration_ms": (time.perf_counter() - started) * 1000,
            "input_tokens": input_tokens, "output_tokens": output_tokens, "cost_usd": cost,
            "cost_source": cost_source,
            "adapter": metadata, "turns": turns, "errors": errors}


async def run_comparison(
    baseline: AgentConfig, candidate: AgentConfig, *, dataset_path: Path | None = None,
    fixtures_path: Path | None = None, split: str = "development", repetitions: int = 5,
    seed: int = 20261116, bootstrap_samples: int = 2000, allow_paid: bool = False,
    agent_factory: Callable = create_agent,
    on_trial: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    if not 1 <= repetitions <= 20:
        raise ValueError("Repetitions must be between 1 and 20")
    if split not in {"development", "holdout"}:
        raise ValueError("Select development or holdout explicitly")
    if bootstrap_samples < 100:
        raise ValueError("Use at least 100 bootstrap samples")
    if any(config.kind != "offline" for config in (baseline, candidate)) and not allow_paid:
        raise ValueError("Model calls require explicit allow_paid / --allow-paid")
    if any(config.kind == "openai" for config in (baseline, candidate)):
        from src.utils.config import get_settings

        if not get_settings().openai_api_key.strip():
            raise ValueError("OPENAI_API_KEY is not configured; no model trials were started")
    if any(config.kind == "openrouter" for config in (baseline, candidate)) and not os.environ.get("OPENROUTER_API_KEY", "").strip():
        raise ValueError("OPENROUTER_API_KEY is not configured; no model trials were started")
    dataset_path = dataset_path or DATA_DIR / "scenarios.json"
    fixtures_path = fixtures_path or DATA_DIR / "fixtures.json"
    dataset, dataset_hash = load_dataset_snapshot(dataset_path)
    fixtures, fixtures_hash = load_fixtures_snapshot(fixtures_path)
    if dataset.fixtures_version != fixtures.version:
        raise ValueError("Dataset and fixture versions do not match")
    scenarios = [scenario for scenario in dataset.scenarios if scenario.split == split]
    if not scenarios:
        raise ValueError(f"No scenarios in split {split}")
    if len(scenarios) * repetitions * 2 > 2000:
        raise ValueError("Comparison exceeds 2000 trials; select a smaller suite")
    for scenario in scenarios:
        if scenario.fixture_id not in fixtures.fixtures:
            raise ValueError(f"Unknown fixture {scenario.fixture_id} for {scenario.id}")
    provenance = source_manifest()
    experiment_id = str(uuid.uuid4())
    report: dict[str, Any] = {
        "schema_version": "1.0", "experiment_id": experiment_id,
        "grader_version": GRADER_VERSION,
        "created_at": datetime.now(UTC).isoformat(),
        "evaluation_target": "controlled agent policy using deterministic synthetic fixture tools",
        "offline_demo": baseline.kind == candidate.kind == "offline",
        "dataset": {"version": dataset.version, "sha256": dataset_hash,
                    "fixtures_version": fixtures.version, "fixtures_sha256": fixtures_hash, "split": split},
        "provenance": provenance, "settings": {"repetitions": repetitions, "seed": seed, "bootstrap_samples": bootstrap_samples},
        "configurations": {"baseline": baseline.model_dump(mode="json"), "candidate": candidate.model_dump(mode="json")},
        "trials": [],
        "limitations": ["Curated synthetic fixtures are not evidence of live financial accuracy.",
                        "The offline policies are a harness demonstration, not a measured improvement between LLMs.",
                        "Structured answers and observable tool traces are graded; no hidden reasoning is collected.",
                        "Model identifiers and sampling settings are recorded, but model outputs need not be deterministic."],
    }
    rng = random.Random(seed)
    schedule = [(scenario, repeat) for scenario in scenarios for repeat in range(repetitions)]
    rng.shuffle(schedule)
    for scenario, repeat in schedule:
        arms = [("baseline", baseline), ("candidate", candidate)]
        rng.shuffle(arms)
        fixture = fixtures.fixtures[scenario.fixture_id].model_dump(mode="json")
        for arm, config in arms:
            try:
                trial = await run_trial(scenario, fixture, config, experiment_id=experiment_id,
                                        repetition=repeat, arm=arm, agent_factory=agent_factory)
            except Exception as exc:
                if on_trial is not None and _fatal_free_route_error(exc):
                    on_trial(exc.eval_trial)
                raise
            report["trials"].append(trial)
            if on_trial is not None:
                on_trial(trial)
    left = [row for row in report["trials"] if row["arm"] == "baseline"]
    right = [row for row in report["trials"] if row["arm"] == "candidate"]
    report["summaries"] = {"baseline": summarize(left), "candidate": summarize(right)}
    report["comparison"] = paired_comparison(left, right, seed=seed, bootstrap_samples=bootstrap_samples)
    report["source_unchanged_during_run"] = provenance["source_sha256"] == source_manifest()["source_sha256"]
    report["data_unchanged_during_run"] = (
        report["dataset"]["sha256"] == sha256_file(dataset_path)
        and report["dataset"]["fixtures_sha256"] == sha256_file(fixtures_path)
    )
    return report
