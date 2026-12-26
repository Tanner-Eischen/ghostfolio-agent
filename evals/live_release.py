"""Run 240 live synthetic trials on one release using the original AI Horde workers."""

import argparse
import importlib.metadata
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

if __package__:
    from . import cloud_compare as cloud
else:
    import cloud_compare as cloud


def manifest(repo):
    tasks = json.loads(cloud.STUDY.read_bytes())
    if len(tasks) != 40 or len({t["id"] for t in tasks}) != 40:
        raise ValueError("Expected the 40 distinct release tasks")
    files = [
        Path(__file__),
        cloud.ROOT / "evals/cloud_compare.py",
        cloud.ROOT / "evals/local_compare.py",
        cloud.ROOT / "evals/local_score.py",
        cloud.ROOT / "evals/frozen_v2.py",
        cloud.ROOT / "evals/application/fixtures.py",
    ]
    return {
        "tasks": tasks,
        "grader_version": 3,
        "source": cloud.source(repo),
        "study_sha256": cloud.fingerprint(cloud.STUDY),
        "checksums": {p.name: cloud.fingerprint(p) for p in files},
        "packages": {
            k: importlib.metadata.version(k)
            for k in ("langchain", "langchain-openai", "langgraph", "fastapi", "httpx", "pydantic")
        },
        "model": cloud.MODEL,
        "temperature": 0,
        "max_tokens": cloud.LIMIT,
        "provider": "AI Horde anonymous",
        "endpoint": cloud.ENDPOINT,
        "context_fit": "grow",
        "reasoning_effort": "none",
        "repeats": 6,
        "blocks": 2,
        "workers": 2,
        "external_cost_usd": 0,
    }


def jobs(meta):
    for rep in range(meta["repeats"]):
        for task in meta["tasks"]:
            yield rep, task


def invoke(worker, rep, task, source):
    public = {k: task[k] for k in ("id", "questions", "world")}
    started = datetime.now(UTC).isoformat()
    worker.stdin.write(json.dumps(public) + "\n")
    worker.stdin.flush()
    for line in worker.stdout:
        if line.startswith("RESULT "):
            row = json.loads(line[7:])
            break
    else:
        raise RuntimeError("Worker stopped before returning its attempt")
    if row["source"] != source or row["id"] != task["id"]:
        raise RuntimeError("Worker identity mismatch")
    row.update(repetition=rep, block=1 + rep // 3, started=started)
    if any(c.get("model") != cloud.MODEL for c in row["calls"]):
        row["error"] = "ProviderError"
    return row


def run(repo, directory):
    repo = repo.resolve()
    meta = manifest(repo)
    directory.mkdir(exist_ok=True, parents=True)
    plan = directory / "manifest.json"
    if plan.exists():
        if json.loads(plan.read_bytes()) != meta:
            raise ValueError("Study, software or settings changed. Use a new output directory.")
    else:
        plan.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    results = directory / "attempts.jsonl"
    seen = set()
    if results.exists():
        for line in results.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            key = (row["repetition"], row["id"])
            if key in seen or row["source"] != meta["source"]:
                raise ValueError("Repeated or incorrectly attributed attempt")
            seen.add(key)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {"PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "WINDIR", "LOCALAPPDATA", "USERPROFILE"}
    }
    env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    todo = [(rep, t) for rep, t in jobs(meta) if (rep, t["id"]) not in seen]
    workers = []
    try:
        for _ in range(meta["workers"]):
            workers.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        str(cloud.ROOT / "evals/cloud_compare.py"),
                        "--worker",
                        str(repo),
                    ],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    env=env,
                )
            )
        with (
            results.open("a", encoding="utf-8") as stream,
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            for i in range(0, len(todo), 2):
                pending = []
                for worker, (rep, task) in zip(workers, todo[i : i + 2], strict=False):
                    if pending:
                        time.sleep(0.4)
                    pending.append(pool.submit(invoke, worker, rep, task, meta["source"]))
                failed = False
                for job in pending:
                    row = job.result()
                    stream.write(json.dumps(row) + "\n")
                    stream.flush()
                    seen.add((row["repetition"], row["id"]))
                    print(
                        len(seen),
                        row["repetition"],
                        row["id"],
                        len(row["calls"]),
                        row["seconds"],
                        row.get("error", "ok"),
                        flush=True,
                    )
                    failed |= row.get("error") == "ProviderError"
                if failed:
                    raise SystemExit(
                        "Provider failure. Inspect the recorded attempt before resuming."
                    )
    finally:
        for worker in workers:
            worker.stdin.close()
            worker.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-public-synthetic", action="store_true", required=True)
    args = parser.parse_args()
    run(args.release, args.output)
