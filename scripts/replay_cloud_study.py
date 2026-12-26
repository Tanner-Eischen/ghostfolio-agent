"""Replay recorded candidate tool calls and drafts in a fresh synthetic app process.

Run only on a trusted, synthetic cloud-comparison directory. This cannot measure
how a model would respond to changed dialogue or data. It never calls a model.
"""

import argparse
import asyncio
import hashlib
import json
import logging
import os
import sys
import tempfile
import uuid
from pathlib import Path
from unittest.mock import patch


async def replay(directory, repo, work):
    sys.path.insert(0, str(repo))
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    owner = uuid.uuid4().hex
    os.environ.update(
        API_ACCESS_TOKEN=owner,
        GHOSTFOLIO_ACCESS_TOKEN="",
        USE_MOCK_DATA="true",
        LANGSMITH_API_KEY="",
        OPENAI_API_KEY="",
        LANGSMITH_TRACING="false",
        LANGCHAIN_TRACING_V2="false",
        DATA_DIR=work,
        RATE_LIMIT_PER_MINUTE="9000",
        EXPENSIVE_REQUEST_LIMIT_PER_MINUTE="9000",
    )
    from src.utils import config

    config._ENV_FILE = Path(work) / "unused"
    config.Settings.model_config["env_file"] = None
    config.get_settings.cache_clear()
    import httpx
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from langsmith import tracing_context

    from evals.application.fixtures import providers
    from evals import frozen_v2, legacy_score, local_score
    from src.agent import core
    from src.api import routes
    from src.tools import CORE_TOOLS
    from src.utils import session_store

    class Playback(FakeMessagesListChatModel):
        model_name: str = "recording"

        def bind_tools(self, tools, **kwargs):
            return self

    assert Path(core.__file__).resolve().is_relative_to(repo)
    manifest = json.loads((directory / "manifest.json").read_bytes())
    grader = {1: legacy_score, 2: frozen_v2, 3: local_score}[manifest.get("grader_version", 1)]
    meets_reference = grader.meets_reference
    tasks = {t["id"]: t for t in manifest["tasks"]}
    rows = []
    logging.disable(logging.CRITICAL)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=routes.app),
        base_url="http://test",
        headers={"Authorization": "Bearer " + owner},
    ) as client:
        for line in (directory / "attempts.jsonl").read_text(encoding="utf-8").splitlines():
            trial = json.loads(line)
            if trial["revision"] != "after":
                continue
            task = tasks[trial["id"]]
            messages = []
            for turn in trial["turns"]:
                if turn["tools"]:
                    messages.append(
                        AIMessage(
                            content="",
                            tool_calls=[{**call, "id": uuid.uuid4().hex} for call in turn["tools"]],
                        )
                    )
                messages.append(AIMessage(content=turn["draft"] or ""))
            if len(trial["turns"]) != len(task["questions"]) or trial.get("error"):
                rows.append({"id": trial["id"], "repeat": trial["repetition"], "unavailable": True})
                continue
            with (
                tracing_context(enabled=False),
                patch.object(core, "get_all_tools", return_value=CORE_TOOLS),
                patch.object(core, "log_usage"),
                patch.object(session_store, "SESSIONS_DIR", Path(work)),
                patch.object(core, "ChatOpenAI", return_value=Playback(responses=messages)),
                providers(task["world"]),
            ):
                agent = core.GhostfolioAgent(enable_tracing=False, verification_config={})
                session = uuid.uuid4().hex
                answers, verdicts = [], []
                with patch.object(routes, "get_agent", return_value=agent):
                    for query in task["questions"]:
                        response = await client.post(
                            "/chat", json={"message": query, "session_id": session}
                        )
                        data = response.raise_for_status().json()
                        answers.append(data["response"])
                        verdicts.append(data["verification_passed"])
                    history = (await client.get(f"/sessions/{session}")).raise_for_status().json()
                    restored = [
                        msg["content"] for msg in history["messages"] if msg["role"] == "assistant"
                    ]
                original = [t["answer"] for t in trial["turns"]]
                rows.append(
                    {
                        "id": trial["id"],
                        "repeat": trial["repetition"],
                        "original_match": bool(meets_reference(task, original)),
                        "replay_match": bool(meets_reference(task, answers))
                        and restored == answers,
                        "history_matches": restored == answers,
                        "same_reply": original == answers,
                        "verdicts": verdicts,
                        "changed_answers": answers if original != answers else [],
                    }
                )
    sources = hashlib.sha256(
        "".join(
            p.relative_to(repo).as_posix()
            + hashlib.sha256(p.read_text("utf-8").encode()).hexdigest()
            for p in sorted((repo / "src").rglob("*.py"))
        ).encode()
    ).hexdigest()
    return {"source": sources, "model_calls": 0, "trials": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        report = asyncio.run(replay(args.directory, args.repo.resolve(), temp))
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    records = report["trials"]
    print(
        len(records),
        "attempts,",
        sum(bool(r.get("same_reply")) for r in records),
        "unchanged,",
        sum(bool(r.get("replay_match")) for r in records),
        "matched the key,",
        sum(bool(r.get("history_matches")) for r in records),
        "histories matched",
    )
