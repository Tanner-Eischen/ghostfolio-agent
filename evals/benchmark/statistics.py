"""Descriptive paired statistics; repetitions are not independent scenarios."""

import math
import random
from collections import defaultdict
from statistics import mean
from typing import Any


def percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def summarize(trials: list[dict[str, Any]]) -> dict[str, Any]:
    scenarios: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for trial in trials:
        scenarios[trial["scenario_id"]].append(trial)
    scenario_rates = {key: mean(row["passed"] for row in rows) for key, rows in scenarios.items()}
    all_costs_known = bool(trials) and all(trial["cost_usd"] is not None for trial in trials)
    total_cost = sum(trial["cost_usd"] for trial in trials) if all_costs_known else None
    successes = sum(trial["passed"] for trial in trials)
    categories: dict[str, list[float]] = defaultdict(list)
    for key, rows in scenarios.items():
        categories[rows[0]["category"]].append(scenario_rates[key])
    latency = [trial["duration_ms"] for trial in trials]
    minimality = [check["passed"] for trial in trials for turn in trial.get("turns", [])
                  for check in turn["checks"] if check["id"] == "minimality.additional_fields"]
    return {
        "trials": len(trials),
        "scenarios": len(scenarios),
        "passed": successes,
        "failed": len(trials) - successes,
        "infrastructure_errors": sum(trial["status"] == "infrastructure_error" for trial in trials),
        "invalid_responses": sum(trial["status"] == "invalid_response" for trial in trials),
        "task_success_rate": mean(scenario_rates.values()) if scenario_rates else None,
        "minimal_output_adherence_rate": mean(minimality) if minimality else None,
        "first_attempt_success_rate": mean(
            next(row["passed"] for row in rows if row["repetition"] == 0) for rows in scenarios.values()
        ) if scenarios else None,
        "all_trials_success_rate": mean(all(row["passed"] for row in rows) for rows in scenarios.values()) if scenarios else None,
        "by_scenario": scenario_rates,
        "by_category": {key: mean(rates) for key, rates in sorted(categories.items())},
        "latency_ms": {"median": percentile(latency, .5), "p95": percentile(latency, .95)},
        "cost_usd": total_cost,
        "cost_per_successful_task_usd": total_cost / successes if total_cost is not None and successes else None,
        "usage_coverage": sum(trial["input_tokens"] is not None and trial["output_tokens"] is not None for trial in trials) / len(trials) if trials else None,
    }


def paired_comparison(
    baseline: list[dict[str, Any]], candidate: list[dict[str, Any]], *, seed: int,
    bootstrap_samples: int = 2000,
) -> dict[str, Any]:
    """Resample scenario families, preserving both policies and all trial repeats."""
    left_pairs = [(row["scenario_id"], row["repetition"]) for row in baseline]
    right_pairs = [(row["scenario_id"], row["repetition"]) for row in candidate]
    if (len(set(left_pairs)) != len(left_pairs) or len(set(right_pairs)) != len(right_pairs)
            or set(left_pairs) != set(right_pairs)):
        raise ValueError("A paired comparison requires matching unique scenario/repetition pairs")
    right_metadata = {(row["scenario_id"], row["repetition"]): row for row in candidate}
    for row in baseline:
        paired = right_metadata[(row["scenario_id"], row["repetition"])]
        if any(row.get(key) != paired.get(key) for key in ("family", "category", "fixture_id", "split")):
            raise ValueError("Paired trials must use matching family/category/fixture/split metadata")
    left = summarize(baseline)["by_scenario"]
    right = summarize(candidate)["by_scenario"]
    if not left or left.keys() != right.keys():
        raise ValueError("A paired comparison requires the same nonempty scenario set")
    if bootstrap_samples < 100:
        raise ValueError("Use at least 100 bootstrap samples")
    families: dict[str, list[str]] = defaultdict(list)
    metadata = {row["scenario_id"]: row for row in baseline}
    for scenario in left:
        families[metadata[scenario]["family"]].append(scenario)
    groups = sorted(families)
    rng = random.Random(seed)
    estimates = []
    for _ in range(bootstrap_samples):
        sampled = rng.choices(groups, k=len(groups))
        differences = [right[scenario] - left[scenario] for group in sampled for scenario in families[group]]
        estimates.append(mean(differences))
    return {
        "task_success_delta": mean(right[key] - left[key] for key in left),
        "delta_interval_95": [percentile(estimates, .025), percentile(estimates, .975)],
        "method": "paired percentile bootstrap over scenario families; repeated trials kept together",
        "bootstrap_samples": bootstrap_samples,
        "seed": seed,
        "independent_families": len(groups),
        "improved_scenarios": [key for key in sorted(left) if right[key] > left[key]],
        "regressed_scenarios": [key for key in sorted(left) if right[key] < left[key]],
        "unchanged_scenarios": [key for key in sorted(left) if right[key] == left[key]],
        "limitations": "Describes this curated synthetic suite; small or unrepresentative families limit inference to real traffic. Offline policy repeats do not estimate model variability.",
    }
