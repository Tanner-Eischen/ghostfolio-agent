"""Portable experiment evidence suitable for review without a hosted dashboard."""

import json
from pathlib import Path
from typing import Any


def _percent(value: float | None) -> str:
    return "unavailable" if value is None else f"{value * 100:.1f}%"


def render_markdown(report: dict[str, Any]) -> str:
    comparison = report["comparison"]
    lower, upper = comparison["delta_interval_95"]
    lines = [
        "# Paired agent outcome comparison", "",
        "**Offline harness demonstration — not an LLM performance benchmark.**" if report["offline_demo"]
        else "**Controlled model experiment using synthetic fixture tools.**",
        "", f"Experiment: `{report['experiment_id']}`", f"Created: {report['created_at']}",
        f"Dataset: `{report['dataset']['version']}` / `{report['dataset']['split']}`",
        f"Dataset SHA-256: `{report['dataset']['sha256']}`",
        f"Fixture SHA-256: `{report['dataset']['fixtures_sha256']}`",
        f"Source SHA-256: `{report['provenance']['source_sha256']}`",
        f"Git: `{report['provenance']['git_commit']}`; dirty checkout: `{report['provenance']['git_dirty']}`",
        f"Repetitions per scenario per arm: {report['settings']['repetitions']}", "",
        "| Measure | Baseline | Candidate |", "| --- | ---: | ---: |",
    ]
    left, right = report["summaries"]["baseline"], report["summaries"]["candidate"]
    for label, key in [("Task success", "task_success_rate"), ("First attempt success", "first_attempt_success_rate"),
                       ("All repeated trials succeed", "all_trials_success_rate"),
                       ("Minimal output adherence (diagnostic)", "minimal_output_adherence_rate")]:
        lines.append(f"| {label} | {_percent(left[key])} | {_percent(right[key])} |")
    for label, key in [("Trials", "trials"), ("Infrastructure errors", "infrastructure_errors"), ("Invalid responses", "invalid_responses")]:
        lines.append(f"| {label} | {left[key]} | {right[key]} |")
    for label, key in [("Median latency (ms)", "median"), ("p95 latency (ms)", "p95")]:
        lines.append(f"| {label} | {left['latency_ms'][key]:.2f} | {right['latency_ms'][key]:.2f} |")
    for label, key in [("Total cost (USD)", "cost_usd"), ("Cost per successful task (USD)", "cost_per_successful_task_usd")]:
        def cost(value: float | None) -> str:
            return "unavailable" if value is None else f"{value:.6f}"
        lines.append(f"| {label} | {cost(left[key])} | {cost(right[key])} |")
    lines += ["", f"Candidate - baseline task success: **{comparison['task_success_delta'] * 100:+.1f} percentage points**.",
              f"95% paired family-bootstrap interval: [{lower * 100:+.1f}, {upper * 100:+.1f}] percentage points.",
              f"Resampling units: {comparison['independent_families']} scenario families; seed {comparison['seed']}.",
              "", "## Category breakdown", "", "| Category | Baseline | Candidate |", "| --- | ---: | ---: |"]
    for category in sorted(left["by_category"]):
        lines.append(f"| {category} | {_percent(left['by_category'][category])} | {_percent(right['by_category'][category])} |")
    lines += ["", "## Scenario breakdown", "", "| Scenario | Baseline | Candidate |", "| --- | ---: | ---: |"]
    for scenario in sorted(left["by_scenario"]):
        lines.append(f"| {scenario} | {_percent(left['by_scenario'][scenario])} | {_percent(right['by_scenario'][scenario])} |")
    lines += ["", "## Representative failures", ""]
    failures = [trial for trial in report["trials"] if not trial["passed"]]
    seen = set()
    for trial in failures:
        key = (trial["arm"], trial["scenario_id"])
        if key in seen:
            continue
        seen.add(key)
        lines += [f"### {trial['arm']} / {trial['scenario_id']} / repetition {trial['repetition']}",
                  "", f"Status: `{trial['status']}`; trial `{trial['trial_id']}`."]
        for turn in trial["turns"]:
            bad = [check for check in turn["checks"] if not check["passed"] and check.get("gating", True)]
            if not bad:
                continue
            lines += ["", f"User: {turn['message']}", "", "Failed assertions:"]
            for check in bad:
                lines.append(f"- `{check['id']}`: expected `{json.dumps(check['expected'], ensure_ascii=True)}`; actual `{json.dumps(check['actual'], ensure_ascii=True)}`")
        lines.extend(f"- {error}" for error in trial["errors"])
        lines.append("")
        if len(seen) >= 3:
            break
    if not failures:
        lines.append("No failures observed in this experiment.")
    lines += ["", "## Interpretation limits", "", comparison["limitations"], ""]
    if report.get("regrading"):
        lines += ["**Regraded recorded answers; no new model calls.**",
                  f"Original experiment: `{report['regrading']['original_experiment_id']}`.",
                  "Inference provenance, latency, usage, and generation IDs are retained from that original run.", ""]
    lines.extend(f"- {limitation}" for limitation in report["limitations"])
    lines += ["", "Full JSON includes configuration, package versions, file hashes, every trial, tool trace, and grader evidence.", ""]
    return "\n".join(lines)


def save_experiment(report: dict[str, Any], output_dir: Path) -> tuple[Path, Path]:
    """Write a new directory, preventing accidental overwrite of prior evidence."""
    output_dir.mkdir(parents=True, exist_ok=False)
    json_path, markdown_path = output_dir / "report.json", output_dir / "REPORT.md"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=True, allow_nan=False) + "\n", encoding="utf-8")
    markdown_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, markdown_path
