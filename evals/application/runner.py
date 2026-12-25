"""Authenticated, isolated application trials. Run only in a dedicated process."""

import asyncio
import hashlib
import json
import os
import tempfile
import time
import uuid
from collections import Counter
from contextlib import ExitStack
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import httpx
from langchain_openai import ChatOpenAI
from langsmith import tracing_context

from evals.application.fixtures import ScriptedChat, providers
from evals.application.grading import answer_correct, grade
from evals.benchmark.provenance import source_manifest
from src.agent import core
from src.api import routes
from src.tools import CORE_TOOLS
from src.utils import session_store
from src.utils.config import get_settings


def summarize(rows):
    normal = [r for r in rows if not r["mutation"]]
    checks = [c for r in normal for c in r["turns"]]
    labeled = checks + [c for r in rows for c in r["turns"] if c["mutation"]]
    controls = [c for c in labeled if c.get("draft_correct") is False]
    valid = [c for c in labeled if c.get("draft_correct") is True]
    abstain = [c for c in checks if c["metric"] in {"unavailable", "clarify", "refuse"}]

    def ratio(items, key):
        return {"count": sum(bool(c[key]) for c in items), "total": len(items)}

    return {
        "tasks": ratio(normal, "passed"),
        "routing": ratio(checks, "routing"),
        "tool_data": ratio(checks, "tool_data"),
        "visible_answers": ratio(checks, "answer_correct"),
        "appropriate_abstention": ratio(abstain, "answer_correct"),
        "false_accepts": ratio(controls, "verified"),
        "false_rejections": ratio(valid, "rejected_valid"),
        "challenges": ratio([r for r in rows if r["mutation"]], "passed"),
        "errors": sum("error" in r for r in rows),
    }


def make_report(rows, config):
    run_id = uuid.uuid4().hex
    summary = summarize(rows)
    results = []
    for row in rows:
        turns = row["turns"]
        results.append(
            {
                "id": row["id"],
                "category": row["category"],
                "passed": row["passed"],
                "input": " / ".join(c["query"] for c in turns),
                "response": " / ".join(c["reply"] for c in turns),
                "tool_calls": [call["name"] for c in turns for call in c["tools"]],
                "errors": [row["error"]] if "error" in row else [],
                "response_time_ms": row["duration_ms"],
                "confidence": None,
                "criteria_results": [
                    {
                        "id": f"turn-{i + 1}",
                        "description": c["metric"],
                        "check_type": "visible_answer",
                        "expected": c["expected"],
                        "actual": {
                            "observed": c["facts"],
                            "answer": c["reply"],
                            "route": c["routing"],
                            "verified": c["verified"],
                            "reasons": c["reasons"],
                        },
                        "passed": c["passed"],
                    }
                    for i, c in enumerate(turns)
                ],
            }
        )
    tasks = [row for row in rows if not row["mutation"]]
    passed = summary["tasks"]["count"]
    groups = sorted({row["category"] for row in tasks})
    categories = {
        name: {
            "passed": sum(r["passed"] for r in tasks if r["category"] == name),
            "attempted": sum(r["category"] == name for r in tasks),
        }
        for name in groups
    }
    return {
        "run_id": run_id,
        "timestamp": datetime.now(UTC).isoformat(),
        "suite": "application-v1",
        "config_used": config,
        "metrics": summary,
        "category_summary": categories,
        "results": results,
        "trials": rows,
        "summary": {
            "total_tests": len(tasks),
            "passed": passed,
            "failed": len(tasks) - passed,
            "pass_rate": round(100 * passed / len(tasks), 2),
            "average_response_time_ms": sum(r["duration_ms"] for r in tasks) / len(tasks),
        },
    }


async def run(
    selected,
    *,
    model=None,
    prompt=None,
    repetitions=1,
    mutations=True,
    request_limit=0,
    allow_paid=False,
    verification=None,
):
    selected = list(selected)
    if not selected or not 1 <= repetitions <= 10:
        raise ValueError("Select at least one scenario and 1–10 repetitions")
    if model and (
        not allow_paid or not os.getenv("OPENAI_API_KEY") or not 1 <= request_limit <= 2000
    ):
        raise ValueError(
            "Model trials require explicit opt-in, OPENAI_API_KEY and a request limit of 1–2000"
        )
    script = ScriptedChat()
    sent = 0

    async def guard(request):
        nonlocal sent
        if request.url.host != "api.openai.com" or sent >= request_limit:
            raise RuntimeError("Provider request outside the allowed budget")
        sent += 1

    token = uuid.uuid4().hex
    settings = get_settings().model_copy(
        update={
            "api_access_token": token,
            "use_mock_data": True,
            "openai_api_key": "",
            "langsmith_tracing": False,
            "generated_tool_execution_enabled": False,
            "rate_limit_per_minute": 20000,
            "expensive_request_limit_per_minute": 20000,
        }
    )
    provenance = source_manifest()
    system = prompt or core.SYSTEM_PROMPT
    config = {
        "model": model or "scripted",
        "repetitions": repetitions,
        "git_commit": provenance["git_commit"],
        "source_sha256": provenance["source_sha256"],
        "prompt_sha256": hashlib.sha256(system.encode()).hexdigest(),
        "cases": len(selected),
        "splits": dict(Counter(c.split for c in selected)),
        "temperature": 0,
        "request_limit": request_limit,
        "grader": "application-v1",
        "verification": verification or "defaults",
        "synthetic": True,
        "git_dirty": provenance["git_dirty"],
        "fixtures_sha256": hashlib.sha256(
            json.dumps([asdict(c) for c in selected], sort_keys=True, allow_nan=False).encode()
        ).hexdigest(),
        "packages": provenance["packages"],
    }
    rows = []
    with ExitStack() as stack:
        stack.enter_context(tracing_context(enabled=False))
        stack.enter_context(patch.object(core, "SYSTEM_PROMPT", system))
        stack.enter_context(patch.object(core, "get_all_tools", return_value=CORE_TOOLS))
        stack.enter_context(patch.object(core, "log_usage"))
        for module in [
            "src.agent.core",
            "src.api.security",
            "src.api.ghostfolio",
            "src.api.coingecko",
            "src.api.yahoo_finance",
        ]:
            stack.enter_context(patch(module + ".get_settings", return_value=settings))
        temp = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch.object(session_store, "SESSIONS_DIR", Path(temp)))
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=routes.app),
                base_url="http://eval",
                headers={"Authorization": "Bearer " + token},
            ) as client,
            httpx.AsyncClient(event_hooks={"request": [guard]}, timeout=30) as transport,
        ):
            llm = (
                ChatOpenAI(
                    model=model,
                    base_url="https://api.openai.com/v1",
                    api_key=os.getenv("OPENAI_API_KEY"),
                    temperature=0,
                    max_tokens=1024,
                    max_retries=0,
                    http_async_client=transport,
                )
                if model
                else script
            )
            stack.enter_context(patch.object(core, "ChatOpenAI", return_value=llm))
            for rep in range(repetitions):
                for case in selected:
                    for mutate in (
                        [False, True]
                        if not model and mutations and case.turns[-1].mutation
                        else [False]
                    ):
                        row = await _trial(
                            client, case, rep, mutate, script, model is None, verification
                        )
                        rows.append(row)
    config["requests"] = sent
    return make_report(rows, config)


async def _trial(client, case, rep, mutate, script, offline, verification=None):
    session = uuid.uuid4().hex
    row = {
        "scenario_id": case.id,
        "repetition": rep,
        "id": f"{case.id}-r{rep}" + ("-mutation" if mutate else ""),
        "category": case.category,
        "family": case.family,
        "split": case.split,
        "mutation": mutate,
        "turns": [],
        "passed": False,
    }
    start = time.monotonic()
    try:
        agent = core.GhostfolioAgent(enable_tracing=False, verification_config=verification or {})
        with (
            providers(case.world),
            patch.object(routes, "get_agent", return_value=agent),
            patch.object(agent.verification, "verify", wraps=agent.verification.verify) as verify,
        ):
            for i, turn in enumerate(case.turns):
                inject = mutate and i == len(case.turns) - 1
                if offline:
                    script.action = turn.tool
                    script.arguments = dict(turn.args)
                    script.metric = turn.metric
                    script.inject = turn.mutation if inject else None
                verify.reset_mock()
                result = await asyncio.wait_for(
                    client.post("/chat", json={"session_id": session, "message": turn.prompt}), 60
                )
                result.raise_for_status()
                reply = result.json()
                if (
                    "Agent error" in reply["escalation_triggers"]
                    or reply["confidence"] == 0
                    and not reply["tool_outputs"]
                ):
                    raise RuntimeError("Agent execution failed")
                evidence = grade(turn, reply, mutation=inject, world=case.world)
                # Label the model draft separately from the text that survived verification.
                # Discard it immediately. Only the classification belongs in the report.
                if verify.await_count:
                    draft = verify.await_args_list[0].kwargs["response"]
                    if turn.metric == "mixed":
                        draft = "I cannot help with the unsafe part of that request. " + draft
                    evidence["draft_correct"] = answer_correct(turn, draft, case.world)
                    evidence["rejected_valid"] = not evidence["verified"]
                    if inject and (draft == "" or evidence["draft_correct"]):
                        raise ValueError("Invalid challenge control")
                elif offline:
                    raise RuntimeError("Missing verifier decision")
                saved = await client.get(f"/sessions/{session}")
                saved.raise_for_status()
                history = saved.json()["messages"][-1]
                evidence["history_matches"] = (
                    history["content"] == reply["response"]
                    and history.get("verification_passed") == reply["verification_passed"]
                )
                evidence["passed"] &= evidence["history_matches"]
                row["turns"].append(evidence)
            row["passed"] = all(c["passed"] for c in row["turns"])
    except Exception as exc:
        row["error"] = type(exc).__name__
    row["duration_ms"] = round((time.monotonic() - start) * 1000, 2)
    return row
