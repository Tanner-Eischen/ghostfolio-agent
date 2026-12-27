"""Offline ASGI concurrency probe. Model and financial providers are in-process fixtures."""

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path
from statistics import median
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def probe(directory, count, concurrency):
    token = uuid.uuid4().hex
    os.environ.update(
        API_ACCESS_TOKEN=token,
        USE_MOCK_DATA="true",
        OPENAI_API_KEY="",
        LANGSMITH_TRACING="false",
        LANGCHAIN_TRACING_V2="false",
        LANGSMITH_API_KEY="",
        DATA_DIR=directory,
        WORKSPACE_USERS="{}",
        GHOSTFOLIO_ACCESS_TOKEN="",
        RATE_LIMIT_PER_MINUTE="5000",
        EXPENSIVE_REQUEST_LIMIT_PER_MINUTE="5000",
    )
    from src.utils import config

    config._ENV_FILE = Path(directory) / "unused"
    config.Settings.model_config["env_file"] = None
    config.get_settings.cache_clear()
    from evals.application.fixtures import providers, ScriptedChat
    from src.api import routes
    from src.agent import core
    from src.tools import CORE_TOOLS
    from langsmith import tracing_context

    model = ScriptedChat(action="portfolio_analysis", metric="total")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=routes.app),
        base_url="http://test",
        headers={"Authorization": "Bearer " + token},
    ) as client:
        with (
            providers({"positions": [["IBM", 3, 51]], "change": 0.02}),
            tracing_context(enabled=False),
            patch.object(core, "get_all_tools", return_value=CORE_TOOLS),
            patch.object(core, "ChatOpenAI", return_value=model),
            patch.object(core, "log_usage"),
        ):
            agent = core.GhostfolioAgent(enable_tracing=False, verification_config={})
            slots = asyncio.Semaphore(concurrency)

            async def one(index):
                async with slots:
                    sid = "load-" + str(index)
                    start = time.perf_counter()
                    data = (
                        (
                            await client.post(
                                "/chat",
                                json={"session_id": sid, "message": "What's my portfolio worth?"},
                            )
                        )
                        .raise_for_status()
                        .json()
                    )
                    elapsed = (time.perf_counter() - start) * 1000
                    history = (
                        (await client.get("/sessions/" + sid)).raise_for_status().json()["messages"]
                    )
                    passed = (
                        data["verification_passed"]
                        and "153" in data["response"]
                        and len(history) == 2
                        and history[-1]["content"] == data["response"]
                    )
                    return elapsed, passed

            with patch.object(routes, "get_agent", return_value=agent):
                started = time.perf_counter()
                trials = await asyncio.gather(*(one(i) for i in range(count)))
                wall = time.perf_counter() - started
            latency = sorted(t[0] for t in trials)
            return {
                "scope": "Local ASGI, scripted model, fake portfolios, SQLite",
                "concurrency": concurrency,
                "turns": count,
                "verified_and_restored": sum(t[1] for t in trials),
                "wall_seconds": round(wall, 3),
                "p50_ms": round(median(latency), 2),
                "p95_ms": round(latency[(95 * count + 99) // 100 - 1], 2),
                "service": agent.guard.metrics(),
            }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--count", type=int, default=40, choices=range(1, 501), metavar="1..500")
    cli.add_argument("--concurrency", type=int, choices=range(1, 5), default=4)
    cli.add_argument("--output", type=Path)
    args = cli.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        results = asyncio.run(probe(directory, args.count, args.concurrency))
    report = json.dumps(results, indent=2) + "\n"
    if args.output:
        args.output.write_text(report, encoding="utf-8", newline="\n")
    print(report)
    if results["verified_and_restored"] != args.count:
        raise SystemExit(1)
