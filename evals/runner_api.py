"""API-friendly wrapper for the evals runner.

Provides simplified functions for the REST API to interact with
the evals framework without dealing with async complexity.

Functions:
- list_eval_cases(): Get all eval cases
- run_evals_async(): Start an eval run (returns run_id)
- get_latest_results(): Get the most recent eval results
"""

import json
import re
import uuid
from datetime import UTC, datetime
import os
from pathlib import Path
from typing import Any

from src.utils.logging import get_logger

logger = get_logger(__name__)

# Path to eval cases
EVAL_CASES_DIR = Path(__file__).parent / "eval_cases"
EVAL_RESULTS_DIR = (
    Path(os.environ["DATA_DIR"]) / "evals" if os.getenv("DATA_DIR")
    else Path(__file__).parent / "results"
)

# Ensure results directory exists
EVAL_RESULTS_DIR.mkdir(parents=True, exist_ok=True)


def list_eval_cases() -> list[dict[str, Any]]:
    """List all available eval cases.

    Returns:
        List of eval case dictionaries with id, name, description, category
    """
    cases = []

    # Load MVP evals
    mvp_path = EVAL_CASES_DIR / "mvp_evals.json"
    if mvp_path.exists():
        try:
            with open(mvp_path) as f:
                data = json.load(f)
            for case in data:
                cases.append(
                    {
                        "id": case.get("id", "unknown"),
                        "name": case.get("id", "unknown"),  # Use ID as name
                        "description": case.get("description", ""),
                        "category": case.get("category", "unknown"),
                        "input": case.get("input", ""),
                        "criteria_count": len(case.get("criteria", [])),
                    }
                )
        except Exception as e:
            logger.error(f"Failed to load MVP evals: {e}")

    return cases


def get_eval_case(case_id: str) -> dict[str, Any] | None:
    """Get a specific eval case by ID.

    Args:
        case_id: The eval case ID

    Returns:
        Eval case dictionary or None if not found
    """
    cases = list_eval_cases()
    for case in cases:
        if case["id"] == case_id:
            return case
    return None


def publish_run(report: dict[str, Any]) -> str:
    """Commit the report before making it discoverable. Samples are never runtime runs."""
    run_id = report["run_id"]
    if not re.fullmatch("[0-9a-f]{32}", run_id):
        raise ValueError("Invalid run ID")
    directory = EVAL_RESULTS_DIR / "runs"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{run_id}.json"
    with path.open("x", encoding="utf-8") as target:
        json.dump(report, target, ensure_ascii=True, allow_nan=False)
    header = {
        "run_id": run_id,
        "timestamp": report["timestamp"],
        "suite": report["suite"],
        "model": report["config_used"].get("model"),
        "total": report["summary"]["total_tests"],
    }
    tmp = directory / f"{run_id}.tmp"
    tmp.write_text(json.dumps(header), encoding="utf-8")
    tmp.replace(directory / f"{run_id}.header")
    return run_id


def list_runs() -> list[dict[str, Any]]:
    headers = []
    for path in (EVAL_RESULTS_DIR / "runs").glob("*.header"):
        try:
            header = json.loads(path.read_bytes())
            if (
                header["run_id"] == path.stem
                and isinstance(header.get("timestamp"), str)
                and path.with_suffix(".json").is_file()
            ):
                headers.append(header)
        except (ValueError, OSError, KeyError, TypeError):
            logger.warning("Could not read evaluation header %s", path.name)
    return sorted(headers, key=lambda row: row["timestamp"], reverse=True)


def get_latest_results(run_id: str | None = None) -> dict[str, Any] | None:
    if run_id is None:
        runs = list_runs()
        if not runs:
            return None
        run_id = runs[0]["run_id"]
    if not re.fullmatch("[0-9a-f]{32}", run_id):
        return None
    directory = EVAL_RESULTS_DIR / "runs"
    if not (directory / f"{run_id}.header").is_file():
        return None
    report = json.loads((directory / f"{run_id}.json").read_bytes())
    return report if report.get("run_id") == run_id else None


def format_results_for_api(results: dict[str, Any]) -> dict[str, Any]:
    """Format eval results for the API response.

    Args:
        results: Raw results from the eval runner

    Returns:
        Formatted results matching the API response model with full details
    """
    if not results:
        return {
            "summary": {
                "total_cases": 0,
                "passed": 0,
                "failed": 0,
                "pass_rate": 0.0,
                "avg_latency_ms": 0,
                "hallucination_rate": None,
            },
            "results": [],
        }

    summary = results.get("summary", {})
    raw_results = results.get("results", [])

    # Format individual results with full detail
    formatted_results = []
    for r in raw_results:
        # Format criteria results with full details
        criteria_results = []
        for c in r.get("criteria_results", []):
            criteria_results.append(
                {
                    "id": c.get("id", "unknown"),
                    "description": c.get("description", ""),
                    "check_type": c.get("check_type", ""),
                    "expected": c.get("expected"),
                    "actual": c.get("actual"),
                    "passed": c.get("passed", False),
                    "error": c.get("error", ""),
                }
            )

        formatted_results.append(
            {
                "case_id": r.get("id", "unknown"),
                "category": r.get("category", "unknown"),
                "passed": r.get("passed", False),
                "score": 1.0 if r.get("passed", False) else 0.0,
                "duration_ms": int(r.get("response_time_ms", 0)),
                "error": None
                if r.get("passed", False)
                else ", ".join(r.get("errors", [])) or "Test failed",
                # Full details for expandable UI
                "input": r.get("input", ""),
                "response": r.get("response", ""),
                "tool_calls": r.get("tool_calls", []),
                "tool_call_details": r.get("tool_call_details", []),
                "tool_outputs": r.get("tool_outputs", []),
                "confidence": r.get("confidence", 0.0),
                "criteria_results": criteria_results,
            }
        )

    return {
        "summary": {
            "total_cases": summary.get("total_tests", 0),
            "passed": summary.get("passed", 0),
            "failed": summary.get("failed", 0),
            "pass_rate": summary.get("pass_rate", 0.0),
            "avg_latency_ms": int(summary.get("average_response_time_ms", 0)),
            "hallucination_rate": None,  # Unmeasured, never imply a perfect result.
        },
        "results": formatted_results,
    }


async def run_evals_async(config: dict[str, Any] | None = None) -> str:
    """Run scripted synthetic trials in a child process, never on the owner's agent."""
    import asyncio
    import subprocess
    import sys
    import tempfile

    with tempfile.TemporaryDirectory() as work:
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "WINDIR", "LOCALAPPDATA",
        }}
        env.update(DATA_DIR=work, USE_MOCK_DATA="true", LANGSMITH_TRACING="false",
                   LANGCHAIN_TRACING_V2="false", OPENAI_API_KEY="", GHOSTFOLIO_ACCESS_TOKEN="")
        await asyncio.to_thread(
            subprocess.run, [sys.executable, "-m", "evals.application.worker"],
            cwd=Path(__file__).resolve().parents[1], env=env, input=json.dumps(config).encode(),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=480,
        )
        payload = json.loads((Path(work) / "report.json").read_bytes())
        return publish_run(payload)


__all__ = [
    "list_runs",
    "publish_run",
    "list_eval_cases",
    "get_eval_case",
    "get_latest_results",
    "format_results_for_api",
    "run_evals_async",
]
