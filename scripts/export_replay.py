"""Export the four reviewed synthetic decisions from a checkout, without a model."""

import argparse
import asyncio
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path


async def export(repo):
    os.environ.update(LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false")
    sys.path.insert(0, str(repo))
    # Use the very same inputs even on a checkout that predates the example route.
    path = Path(__file__).resolve().parents[1] / "src/verification/demo.py"
    spec = importlib.util.spec_from_file_location("public_demo", path)
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    from src.verification import pipeline

    assert Path(pipeline.__file__).resolve().is_relative_to(repo)
    checker = hashlib.sha256()
    for source in sorted((repo / "src/verification").glob("*.py")):
        checker.update(source.name.encode())
        checker.update(source.read_text(encoding="utf-8").encode())
    return {
        "kind": "scripted synthetic checker replay",
        "checker_sha256": checker.hexdigest(),
        "fixture_sha256": hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest(),
        "model_calls": 0,
        "cases": [await demo.demo_case(key) for key in demo.CASES],
    }


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--repo", type=Path, default=Path.cwd())
    args.add_argument("--output", type=Path, required=True)
    options = args.parse_args()
    report = asyncio.run(export(options.repo.resolve()))
    options.output.parent.mkdir(exist_ok=True, parents=True)
    options.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
