"""Run a balanced comparison on fixed fictional cases. This process has no portfolio secrets."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx

if __package__:
    from . import cloud_compare as cloud
else:
    import cloud_compare as cloud

ROOT = Path(__file__).resolve().parents[1]
MODELS = ("koboldcpp/Qwen4-35B-A3B", "koboldcpp/Llama-3.2-3B-Instruct", "koboldcpp/Qwen3-8B")
PANELS = ("controls", "heldout", "recheck")
FOLDER = ROOT / "evals/panels"


def read_cases(panel):
    if panel == "recheck":
        return [c for c in read_cases("controls") if c["id"] in {"scope", "total", "shares"}]
    records = json.loads((FOLDER / (panel + ".json")).read_bytes())
    if len({c["id"] for c in records}) != len(records) or any(
        len(c["questions"]) != 1 for c in records
    ):
        raise ValueError("The ablation uses distinct single-turn cases")
    return records


def dispatch(tasks, repeats):
    # Rotate which model receives a case first. No model replaces another.
    for rep in range(repeats):
        for i, case in enumerate(tasks):
            for j in range(len(MODELS)):
                yield (rep, MODELS[(i + j + rep) % len(MODELS)], case)


class PublicEvaluation(cloud.FreeChat):
    """Capture final messages and usage, never provider reasoning or credentials."""

    def __init__(self, client, model):
        if model not in MODELS:
            raise ValueError("Unknown free model")
        super().__init__(client)
        self.model = model
        self.last_message = {}

    async def __call__(self, request):
        # The public gateway advertises tools but not forced tool_choice. Keep the
        # RC4 request format and record what actually crossed that boundary.
        payload = json.loads(request.content)
        offered = [tool["function"]["name"] for tool in payload.get("tools", [])]
        response = await super().__call__(request)
        self.calls[-1]["offered_tools"] = offered
        self.calls[-1]["forced_tool_choice"] = False
        choice = response.json()["choices"][0]
        self.last_message = choice["message"]
        return response

    async def alone(self, query):
        self.calls = []
        start = time.monotonic()
        response = await self(
            httpx.Request(
                "POST",
                "http://local.invalid/v1/chat/completions",
                json={
                    "messages": [
                        {
                            "role": "system",
                            "content": "You are a portfolio assistant. Answer concisely. Do not invent unavailable data.",
                        },
                        {"role": "user", "content": query},
                    ]
                },
            )
        )
        return {
            "answer": response.json()["choices"][0]["message"].get("content") or "",
            "calls": self.calls,
            "seconds": round(time.monotonic() - start, 3),
        }


async def run_worker(model):
    import local_compare

    with tempfile.TemporaryDirectory() as temp:
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(315, connect=15),
                trust_env=False,
                follow_redirects=False,
                limits=httpx.Limits(max_keepalive_connections=0),
            ) as client:
                engine = PublicEvaluation(client, model)
                await local_compare.worker(SimpleNamespace(repo=ROOT), temp, adapter=engine)
        finally:
            os.chdir(ROOT)


def invoke(worker, rep, model, case):
    # Only provider primitives and the exact question cross the worker boundary.
    payload = {k: case[k] for k in ("id", "questions", "world")}
    start = datetime.now(UTC).isoformat()
    worker.stdin.write(json.dumps(payload) + "\n")
    worker.stdin.flush()
    for line in worker.stdout:
        if line.startswith("RESULT "):
            data = json.loads(line[7:])
            if data["id"] != case["id"]:
                raise RuntimeError("Mismatched response")
            return dict(data, started=start, model=model, repeat=rep)
    raise RuntimeError("Worker ended unexpectedly")


def manifest(panel, tasks, repeats):
    return {
        "panel": panel,
        "tasks": tasks,
        "models": list(MODELS),
        "repeats": repeats,
        "source": cloud.source(ROOT),
        "max_tokens": cloud.LIMIT,
        "temperature": 0,
        "provider": "Anonymous AI Horde",
        "provider_charges_usd": 0,
        "files": {
            p.name: cloud.fingerprint(p)
            for p in [
                Path(__file__),
                ROOT / "evals/local_compare.py",
                ROOT / "evals/cloud_compare.py",
                ROOT / "evals/application/fixtures.py",
                ROOT / "evals/score_models.py",
                FOLDER / (("controls" if panel == "recheck" else panel) + ".json"),
            ]
        },
    }


def run(directory, panel, repeats):
    tasks = read_cases(panel)
    info = manifest(panel, tasks, repeats)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = directory / "manifest.json"
    if stamp.exists() and json.loads(stamp.read_bytes()) != info:
        raise ValueError("Study definition changed")
    if not stamp.exists():
        stamp.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    path = directory / "attempts.jsonl"
    seen = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            seen.add((row["repeat"], row["model"], row["id"]))
    workers = {}
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "HOME",
            "USERPROFILE",
            "LOCALAPPDATA",
            "TEMP",
            "TMP",
        }
    }
    env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    try:
        for model in MODELS:
            workers[model] = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "--worker", model],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                encoding="utf-8",
                text=True,
                env=env,
            )
        todo = [
            job for job in dispatch(tasks, repeats) if (job[0], job[1], job[2]["id"]) not in seen
        ]
        with path.open("a", encoding="utf-8") as out, ThreadPoolExecutor(max_workers=2) as pool:
            width = 1 if panel == "recheck" else 2
            pending = {}
            while todo or pending:
                while todo and len(pending) < width:
                    index = next(
                        (i for i, job in enumerate(todo) if job[1] not in pending.values()), None
                    )
                    if index is None:
                        break
                    rep, model, case = todo.pop(index)
                    pending[pool.submit(invoke, workers[model], rep, model, case)] = model
                for job in wait(pending, return_when=FIRST_COMPLETED).done:
                    del pending[job]
                    row = job.result()
                    if row["source"] != info["source"]:
                        raise RuntimeError("Code changed mid-study")
                    calls = row["calls"] + row.get("alone", {}).get("calls", [])
                    if any(c.get("model") != row["model"] for c in calls):
                        row["error"] = "ProviderError"
                    out.write(json.dumps(row, allow_nan=False) + "\n")
                    out.flush()
                    seen.add((row["repeat"], row["model"], row["id"]))
                    print(
                        len(seen),
                        row["id"],
                        row["model"],
                        row["seconds"],
                        row.get("error", "ok"),
                        flush=True,
                    )
    finally:
        for worker in workers.values():
            worker.stdin.close()
            worker.wait()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--worker", choices=MODELS, help=argparse.SUPPRESS)
    cli.add_argument("--panel", choices=PANELS)
    cli.add_argument("--repeats", type=int, choices=range(1, 7), default=1)
    cli.add_argument("--output", type=Path)
    cli.add_argument("--allow-public-synthetic", action="store_true")
    args = cli.parse_args()
    if args.worker:
        asyncio.run(run_worker(args.worker))
    elif args.panel and args.output and args.allow_public_synthetic:
        run(args.output, args.panel, args.repeats)
    else:
        cli.error("Specify --panel, --output and --allow-public-synthetic")
