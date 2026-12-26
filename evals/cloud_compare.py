"""Anonymous AI Horde evaluation of the fixed synthetic study. No owner credentials."""

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import itertools
import os
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / "evals/application/local_study.json"
ENDPOINT = "https://oai.aihorde.net/v1/chat/completions"
MODEL = "koboldcpp/Qwen4-35B-A3B"
LIMIT = 512


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class FreeChat:
    """Only send synthetic tool messages to a single public endpoint. No fallback."""

    model = MODEL
    limit = LIMIT

    def __init__(self, client):
        self.client = client
        self.calls = []

    async def __call__(self, request):
        if request.url != "http://local.invalid/v1/chat/completions" or request.method != "POST":
            raise ValueError("Only chat completion requests are supported")
        if len(self.calls) >= 5:
            raise ValueError("Tool loop exceeded the trial limit")
        data = json.loads(request.content)
        body = {
            "model": self.model,
            "messages": data["messages"],
            "tools": data.get("tools", []),
            "temperature": 0,
            "max_tokens": self.limit,
            "reasoning_effort": "none",
            "horde": {"include_reasoning": False, "context_fit": "grow"},
        }
        call = {
            "prompt_sha256": hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest(),
            "requests": [],
        }
        self.calls.append(call)
        start = time.monotonic()
        for attempt in range(5):
            try:
                response = await self.client.post(
                    ENDPOINT, json=body, headers={"X-Title": "Ghostfolio Agent verification"}
                )
            except httpx.HTTPError as exc:
                call["requests"].append(type(exc).__name__)
                if isinstance(exc, (httpx.RemoteProtocolError, httpx.ConnectError)) and attempt < 2:
                    await asyncio.sleep(5 * (attempt + 1))
                    continue
                raise
            call["requests"].append(response.status_code)
            if response.status_code == 200:
                break
            try:
                error = response.json().get("error") or {}
                call["provider_error"] = str(error.get("code") or error.get("type"))[:80]
            except (ValueError, AttributeError):
                pass
            if (
                response.status_code not in (429, 503)
                or attempt == 4
                or response.headers.get("x-should-retry") == "false"
            ):
                response.raise_for_status()
            delay = response.headers.get("Retry-After", "")
            await asyncio.sleep(max(5 * 2**attempt, int(delay) if delay.isdecimal() else 0))
        result = response.json()
        if result.get("model") != self.model or not result.get("choices"):
            raise ValueError("Unexpected response model or empty generation")
        choice = result["choices"][0]
        call.update(
            seconds=round(time.monotonic() - start, 3),
            model=result["model"],
            usage={
                k: (result.get("usage") or {}).get(k)
                for k in ("prompt_tokens", "completion_tokens", "total_tokens")
            },
            finish=choice.get("finish_reason"),
            context_adjustments=(result.get("x_horde") or {}).get("context_adjustments"),
        )
        # Feed only the standard API fields into the test graph.
        choice["message"].pop("reasoning_content", None)
        return httpx.Response(
            200,
            json={
                k: result[k]
                for k in ("model", "id", "created", "choices", "object", "usage")
                if k in result
            },
        )


def plan(tasks, repeats):
    for repeat in range(repeats):
        for i, task in enumerate(tasks):
            order = ("before", "after") if (i + repeat) % 2 == 0 else ("after", "before")
            for label in order:
                yield repeat, label, task


def source(repo):
    return hashlib.sha256(
        "".join(
            p.relative_to(repo).as_posix()
            + hashlib.sha256(p.read_text("utf-8").encode()).hexdigest()
            for p in sorted((repo / "src").rglob("*.py"))
        ).encode()
    ).hexdigest()


def run(args):
    if __package__:
        from . import local_compare
    else:
        import local_compare

    tasks = json.loads(STUDY.read_bytes())
    if len(tasks) != 40 or len({task["id"] for task in tasks}) != 40:
        raise ValueError("Expected the 40-question release study")
    if args.pilot:
        tasks = [
            dict(id=f"pilot-{i}", questions=[q], world=local_compare.WORLD)
            for i, q in enumerate(local_compare.PILOT)
        ]
    repos = {"before": args.baseline.resolve(), "after": args.candidate.resolve()}
    meta = {
        "tasks": tasks,
        "grader_version": 3,
        "study_sha256": fingerprint(STUDY),
        "checksums": {
            p.name: fingerprint(p)
            for p in (
                Path(__file__),
                ROOT / "evals/local_compare.py",
                ROOT / "evals/local_score.py",
                ROOT / "evals/frozen_v2.py",
                ROOT / "evals/application/fixtures.py",
            )
        },
        "source": {label: source(repo) for label, repo in repos.items()},
        "packages": {
            k: importlib.metadata.version(k)
            for k in ("langchain", "langchain-openai", "langgraph", "fastapi", "httpx", "pydantic")
        },
        "model": MODEL,
        "temperature": 0,
        "max_tokens": LIMIT,
        "provider": "AI Horde anonymous",
        "endpoint": ENDPOINT,
        "reasoning_effort": "none",
        "outstanding_per_revision": 1,
        "context_fit": "grow",
        "repeats": 1 if args.pilot else 3,
        "external_cost_usd": 0,
    }
    if meta["source"]["before"] == meta["source"]["after"]:
        raise ValueError("Two different application versions are required")
    directory = args.output
    directory.mkdir(exist_ok=True, parents=True)
    manifest = directory / "manifest.json"
    if manifest.exists():
        if json.loads(manifest.read_bytes()) != meta:
            raise ValueError("The test set, source, dependency versions, or driver changed")
    else:
        manifest.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    path = directory / "attempts.jsonl"
    done = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            done.add((row["repetition"], row["revision"], row["id"]))
    workers = {}
    environment = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "TEMP",
            "TMP",
            "HOME",
            "WINDIR",
            "LOCALAPPDATA",
            "USERPROFILE",
        }
    }
    environment.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    failures = 0
    try:
        for label, repo in repos.items():
            workers[label] = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "--worker", str(repo)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                env=environment,
            )
        with path.open("a", encoding="utf-8") as out:
            jobs = plan(tasks, meta["repeats"])
            for _, group in itertools.groupby(jobs, key=lambda job: (job[0], job[2]["id"])):
                pending = []
                for rep, label, task in group:
                    if (rep, label, task["id"]) in done:
                        continue
                    # At most one outstanding request per revision. Alternate the
                    # leading version so a busy public queue affects both sides.
                    if pending:
                        time.sleep(0.4)
                    proc = workers[label]
                    public = {k: task[k] for k in ("id", "questions", "world")}
                    started = datetime.now(UTC).isoformat()
                    proc.stdin.write(json.dumps(public) + "\n")
                    proc.stdin.flush()
                    pending.append((rep, label, task, started, proc))
                for rep, label, task, started, proc in pending:
                    for line in proc.stdout:
                        if line.startswith("RESULT "):
                            row = json.loads(line[7:])
                            break
                    else:
                        raise RuntimeError("Evaluation worker stopped")
                    if row["source"] != meta["source"][label] or row["id"] != task["id"]:
                        raise RuntimeError("Trial identity mismatch")
                    row.update(revision=label, repetition=rep, started=started)
                    errors = [c.get("requests") for c in row["calls"] if "model" not in c]
                    if errors:
                        row["error"] = "ProviderError"
                    out.write(json.dumps(row) + "\n")
                    out.flush()
                    done.add((rep, label, task["id"]))
                    print(
                        len(done),
                        rep,
                        label,
                        task["id"],
                        row["seconds"],
                        len(row["calls"]),
                        row.get("error", "ok"),
                        errors,
                        flush=True,
                    )
                    failures = failures + 1 if row.get("error") else 0
                if failures >= 2:
                    raise SystemExit(
                        "Paused after consecutive errors. Inspect attempts before resuming."
                    )
    finally:
        for p in workers.values():
            p.stdin.close()
            p.wait()


async def worker(repo, temp):
    import local_compare

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(315, connect=15),
        trust_env=False,
        follow_redirects=False,
        limits=httpx.Limits(max_keepalive_connections=0),
    ) as client:
        await local_compare.worker(SimpleNamespace(repo=repo), temp, adapter=FreeChat(client))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--candidate", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument("--allow-public-synthetic", action="store_true")
    options = parser.parse_args()
    if options.worker:
        with tempfile.TemporaryDirectory() as tmp:
            try:
                asyncio.run(worker(options.worker, tmp))
            finally:
                os.chdir(ROOT)
    elif options.baseline and options.output and options.allow_public_synthetic:
        run(options)
    else:
        parser.error("Specify --baseline, --output and --allow-public-synthetic")
