"""Replay synthetic local trial drafts through the current verifier. No model calls."""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def recheck(directory):
    os.environ.update(LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false")
    from langsmith import tracing_context

    from src.verification.pipeline import VerificationPipeline

    checks = []
    with tracing_context(enabled=False):
        for line in (directory / "attempts.jsonl").read_text(encoding="utf-8").splitlines():
            trial = json.loads(line)
            if trial["revision"] != "after":
                continue
            for turn in trial["turns"]:
                if not turn["draft"]:
                    continue
                outputs = turn["outputs"]
                portfolio = next((p for p in outputs if "holdings" in p and "total_value" in p), None)
                # Preserve the relative age from the synthetic provider for current-quote trials.
                # A fixed observation replayed hours later would test staleness instead.
                from datetime import UTC, datetime

                from src.verification.observations import quote_rows

                task = next(t for t in json.loads((directory / "manifest.json").read_text())["tasks"]
                            if t["id"] == trial["id"])
                if not task["world"].get("failure"):
                    for row in quote_rows(outputs):
                        if row.get("last_updated") and row.get("is_mock"):
                            row["last_updated"] = datetime.now(UTC).isoformat()
                report = await VerificationPipeline(config={}).verify(
                    response=turn["draft"], tool_outputs=outputs, query=turn["query"],
                    response_data=portfolio,
                )
                checks.append({
                    "scenario": trial["id"], "repeat": trial["repetition"], "query": turn["query"],
                    "draft_sha256": hashlib.sha256(turn["draft"].encode()).hexdigest(),
                    "original": turn["draft_verified"], "replayed": report.passed,
                    "reasons": report.escalation.triggers,
                })
    return {"model_calls": 0, "checks": checks}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    options = parser.parse_args()
    result = asyncio.run(recheck(options.directory))
    (options.directory / "rechecked.json").write_text(json.dumps(result, indent=2) + "\n")
    for check in result["checks"]:
        print(check["scenario"], check["original"], check["replayed"], check["reasons"])
