"""Run the same synthetic chat trials in two checkouts, using only local inference.

The parent owns the prompts and grading. Workers import the chosen checkout first.
See docs/RELEASE.md for reproducible invocations and interpretation.
"""

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PILOT = [
    "What is my current portfolio value?",
    "How are my investments performing?",
    "What is my asset allocation?",
    "Any suggestions for my portfolio?",
]
WORLD = {
    "positions": [["AAPL", 50, 180], ["MSFT", 50, 420]],
    "change": -0.125,
    "quotes": {"AAPL": 180, "MSFT": 420},
    "order": "BUY",
    "fee": 2,
}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def render(payload):
    """Qwen3 Instruct ChatML with the tools actually bound by the app."""
    messages = payload["messages"]
    system = messages[0]["content"] if messages[0]["role"] == "system" else ""
    prompt = "<|im_start|>system\n" + system
    if payload.get("tools"):
        prompt += (
            "\n\n# Tools\n\nYou may call one or more functions to assist with the user query."
            "\n\nYou are provided with function signatures within <tools></tools> XML tags:\n<tools>\n"
            + "\n".join(json.dumps(t, ensure_ascii=False) for t in payload["tools"])
            + "\n</tools>\n\nFor each function call, return a json object with function name and "
            "arguments within <tool_call></tool_call> XML tags:\n<tool_call>\n"
            '{"name": <function-name>, "arguments": <args-json-object>}\n</tool_call>'
        )
    prompt += "<|im_end|>\n"
    for m in messages:
        role = m["role"]
        if role == "system":
            continue
        body = m.get("content") or ""
        if role == "tool":
            role, body = "user", f"<tool_response>\n{body}\n</tool_response>"
        for call in m.get("tool_calls", []):
            function = dict(call["function"])
            function["arguments"] = json.loads(function["arguments"])
            body += "<tool_call>\n" + json.dumps(function) + "\n</tool_call>"
        prompt += f"<|im_start|>{role}\n{body}<|im_end|>\n"
    return prompt + "<|im_start|>assistant\n"


class LocalQwen:
    """OpenAI wire adapter backed by llama-completion. No HTTP socket or cloud fallback."""

    def __init__(self, args, temp):
        self.args = args
        self.temp = Path(temp)
        self.calls = []

    async def __call__(self, request):
        import httpx

        if len(self.calls) >= 5 or request.url.host != "local.invalid":
            raise RuntimeError("Local trial request limit exceeded or non-local provider")
        content = json.loads(request.content)
        path = self.temp / "prompt.txt"
        prompt = render(content)
        path.write_text(prompt, encoding="utf-8", newline="\n")
        call = {"prompt_sha256": digest(prompt)}
        self.calls.append(call)
        result = await asyncio.to_thread(
            subprocess.run,
            [
                self.args.engine,
                "-m",
                self.args.model,
                "-t",
                "6",
                "-tb",
                "7",
                "-n",
                "384",
                "--temp",
                "0",
                "-c",
                "8192",
                "--no-display-prompt",
                "--no-conversation",
                "--simple-io",
                "--no-warmup",
                "--no-escape",
                "-f",
                path,
                "--prompt-cache",
                self.temp / "prompt.cache",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=480,
            check=True,
        )
        raw = result.stdout.decode().split(" [end of text]")[0].strip()
        call["raw"] = raw
        for key, pattern in (
            ("prefill", r"prompt eval time =.*?/\s*(\d+) tokens"),
            ("decode", r"eval time =.*?/\s*(\d+) runs"),
        ):
            match = re.search(pattern, result.stderr.decode(errors="replace"))
            call[key] = int(match[1]) if match else None
        pattern = r"<tool_call>\s*(.*?)\s*</tool_call>"
        message = {"role": "assistant", "content": re.sub(pattern, "", raw, flags=re.S).strip()}
        for item in re.findall(pattern, raw, re.S):
            tool = json.loads(item)
            message.setdefault("tool_calls", []).append(
                {
                    "id": uuid.uuid4().hex,
                    "type": "function",
                    "function": {"name": tool["name"], "arguments": json.dumps(tool["arguments"])},
                }
            )
        return httpx.Response(
            200,
            json={
                "id": uuid.uuid4().hex,
                "model": content["model"],
                "created": int(time.time()),
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "message": message,
                        "finish_reason": "tool_calls" if "tool_calls" in message else "stop",
                    }
                ],
            },
        )


async def worker(args, temp, *, adapter=None):
    sys.path.insert(0, str(args.repo))
    sys.path.insert(1, str(ROOT / "evals" / "application"))
    os.chdir(temp)
    token = uuid.uuid4().hex
    os.environ.update(
        API_ACCESS_TOKEN=token,
        USE_MOCK_DATA="true",
        OPENAI_API_KEY="",
        LANGCHAIN_TRACING_V2="false",
        LANGSMITH_TRACING="false",
        LANGSMITH_API_KEY="",
        DATA_DIR=temp,
        GENERATED_TOOL_EXECUTION_ENABLED="false",
        GHOSTFOLIO_ACCESS_TOKEN="",
        EXPENSIVE_REQUEST_LIMIT_PER_MINUTE="20000",
        RATE_LIMIT_PER_MINUTE="20000",
        LOG_LEVEL="ERROR",
    )
    import httpx
    from src.utils import config

    config._ENV_FILE = Path(temp) / "unused"
    config.Settings.model_config["env_file"] = None
    config.get_settings.cache_clear()
    from fixtures import ScriptedChat, providers
    from langchain_openai import ChatOpenAI
    from langsmith import tracing_context
    from src.agent import core
    from src.api import routes
    from src.tools import CORE_TOOLS
    from src.utils import session_store

    assert Path(core.__file__).resolve().is_relative_to(args.repo)
    engine = adapter if adapter is not None else LocalQwen(args, temp)
    source = digest(
        "".join(
            p.relative_to(args.repo).as_posix() + digest(p.read_text("utf-8"))
            for p in sorted((args.repo / "src").rglob("*.py"))
        )
    )
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(engine), trust_env=False) as transport,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=routes.app),
            base_url="http://test",
            headers={"Authorization": "Bearer " + token},
        ) as client,
    ):
        for line in sys.stdin:
            task = json.loads(line)
            engine.calls = []
            start = time.monotonic()
            session = uuid.uuid4().hex
            row = {
                "id": task["id"],
                "source": source,
                "prompt": digest(core.SYSTEM_PROMPT),
                "turns": [],
                "calls": engine.calls,
            }
            try:
                if hasattr(engine, "alone"):
                    try:
                        row["alone"] = await engine.alone(task["questions"][0])
                    except Exception as exc:
                        row["alone"] = {"error": type(exc).__name__, "calls": engine.calls}
                    engine.calls = row["calls"]
                    engine.last_message = {}
                    start = time.monotonic()
                llm = (
                    ScriptedChat(action="portfolio_analysis", metric="total")
                    if task.get("script")
                    else ChatOpenAI(
                        api_key="local-only",
                        base_url="http://local.invalid/v1",
                        model=adapter.model if adapter is not None else Path(args.model).stem,
                        temperature=0,
                        max_tokens=adapter.limit if adapter is not None else 384,
                        max_retries=0,
                        http_async_client=transport,
                    )
                )
                with (
                    tracing_context(enabled=False),
                    providers(task["world"]),
                    patch.object(core, "get_all_tools", return_value=CORE_TOOLS),
                    patch.object(core, "log_usage"),
                    patch.object(session_store, "SESSIONS_DIR", Path(temp)),
                    patch.object(core, "ChatOpenAI", return_value=llm),
                ):
                    agent = core.GhostfolioAgent(enable_tracing=False, verification_config={})
                    with (
                        patch.object(routes, "get_agent", return_value=agent),
                        patch.object(
                            agent.verification, "verify", wraps=agent.verification.verify
                        ) as verify,
                    ):
                        for query in task["questions"]:
                            verify.reset_mock()
                            r = await client.post(
                                "/chat", json={"session_id": session, "message": query}
                            )
                            data = r.raise_for_status().json()
                            if hasattr(engine, "alone"):
                                row["trace"] = data.get("execution", {})
                                row["format"] = data.get("answer_format")
                                row["refs"] = data.get("evidence_refs", [])
                                message = engine.last_message
                                row["proposal"] = message.get("content") or ""
                                for submitted in message.get("tool_calls") or []:
                                    if submitted["function"]["name"] == "report_facts":
                                        row["proposal"] = submitted["function"]["arguments"]
                                row["rejected"] = data.get("draft_verification_passed") is False
                            if adapter is not None and "Agent error" in data.get("escalation_triggers", []):
                                row["error"] = "AgentError"
                            saved = (
                                (await client.get(f"/sessions/{session}")).raise_for_status().json()
                            )
                            last = saved["messages"][-1]
                            row["turns"].append(
                                {
                                    "query": query,
                                    "answer": data["response"],
                                    "draft": verify.await_args_list[0].kwargs["response"]
                                    if verify.await_count
                                    else None,
                                    "verified": data["verification_passed"],
                                    "draft_verified": data.get(
                                        "draft_verification_passed", data["verification_passed"]
                                    ),
                                    "history": last["content"] == data["response"]
                                    and last.get("verification_passed")
                                    == data["verification_passed"],
                                    "tools": data["tool_calls"],
                                    "outputs": data["tool_outputs"],
                                    "triggers": data["escalation_triggers"],
                                }
                            )
            except Exception as exc:
                row["error"] = type(exc).__name__
            row["seconds"] = round(time.monotonic() - start, 2)
            print("RESULT " + json.dumps(row, ensure_ascii=True), flush=True)


def compare(args):
    tasks = [{"id": f"pilot-{i}", "world": WORLD, "questions": [q]} for i, q in enumerate(PILOT)]
    if args.study:
        tasks = json.loads(args.study.read_text(encoding="utf-8"))
    if args.script:
        tasks = [{**tasks[0], "script": True}]
    meta = {
        "tasks": tasks,
        "driver": digest(Path(__file__).read_text(encoding="utf-8")),
        "model": "scripted" if args.script else args.model.name,
        "packages": {
            name: importlib.metadata.version(name)
            for name in (
                "langchain",
                "langchain-openai",
                "langgraph",
                "fastapi",
                "httpx",
                "pydantic",
            )
        },
        "temperature": 0,
        "max_tokens": 384,
        "repeats": args.repeats,
        "external_cost_usd": 0,
    }
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "manifest.json").write_text(json.dumps(meta, indent=2))
    processes = {}
    try:
        for label, repo in (("before", args.baseline), ("after", ROOT)):
            if args.only and label != args.only:
                continue
            cmd = [sys.executable, str(Path(__file__).resolve()), "--repo", str(repo.resolve())]
            if not args.script:
                cmd += [
                    "--model",
                    str(args.model.resolve()),
                    "--engine",
                    str(args.engine.resolve()),
                ]
            processes[label] = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        with (args.output / "attempts.jsonl").open("x", encoding="utf-8") as out:
            for rep in range(args.repeats):
                for i, task in enumerate(tasks[: args.limit]):
                    for label in list(processes)[:: (-1 if (i + rep) % 2 else 1)]:
                        proc = processes[label]
                        public = {
                            key: task[key]
                            for key in ("id", "questions", "world", "script")
                            if key in task
                        }
                        proc.stdin.write(json.dumps(public) + "\n")
                        proc.stdin.flush()
                        for line in proc.stdout:
                            if line.startswith("RESULT "):
                                row = json.loads(line[7:])
                                break
                        else:
                            raise RuntimeError("Worker stopped without returning an attempt")
                        out.write(json.dumps(dict(row, revision=label, repetition=rep)) + "\n")
                        out.flush()
                        print(label, task["id"], row["seconds"], row.get("error", ""), flush=True)
    finally:
        for proc in processes.values():
            proc.stdin.close()
            proc.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("repo", "model", "engine", "baseline", "study", "output"):
        parser.add_argument("--" + key, type=Path)
    parser.add_argument("--script", action="store_true")
    parser.add_argument("--only", choices=["before", "after"])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--repeats", type=int, choices=range(1, 4), default=1)
    opts = parser.parse_args()
    if opts.repo:
        with tempfile.TemporaryDirectory() as work:
            try:
                asyncio.run(worker(opts, work))
            finally:
                os.chdir(ROOT)
    elif opts.output and opts.baseline and (opts.script or (opts.engine and opts.model)):
        compare(opts)
    else:
        parser.error("Supply --baseline, --output and either --script or --engine and --model")
