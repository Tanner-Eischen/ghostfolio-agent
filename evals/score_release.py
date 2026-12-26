"""Validate and score a complete six-repeat study without making any model calls."""

import argparse
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

if __package__:
    from . import cloud_compare as cloud
    from .legacy_score import meets_reference as legacy_matches
    from .frozen_v2 import meets_reference as study_matches
    from .local_score import meets_reference
else:
    import cloud_compare as cloud
    from legacy_score import meets_reference as legacy_matches
    from frozen_v2 import meets_reference as study_matches
    from local_score import meets_reference


def review_key(row):
    """Group equivalent answer text without displaying the automatic score or run order."""
    text = " || ".join(turn["answer"] for turn in row["turns"])
    clean = re.sub(r"(?i)(^|\|\| )demo data\. ", r"\1", text.replace("*", ""))
    return row["id"] + " " + re.sub(r"\s+", " ", clean).strip()


def review_id(row):
    return hashlib.sha256(review_key(row).encode()).hexdigest()[:16]


def records(directory):
    meta = json.loads((directory / "manifest.json").read_bytes())
    data = (directory / "attempts.jsonl").read_text(encoding="utf-8")
    return meta, [json.loads(line) for line in data.splitlines()]


def review_sheet(rows):
    return dict(sorted((review_id(row), review_key(row)) for row in rows))


def validate(meta, rows):
    tasks = {t["id"]: t for t in meta["tasks"]}
    expected = {(t, n) for t in tasks for n in range(6)}
    if (
        len(tasks) != 40
        or meta["repeats"] != 6
        or meta["blocks"] != 2
        or len(rows) != 240
        or {(r["id"], r["repetition"]) for r in rows} != expected
    ):
        raise ValueError("A complete release study requires 40 unique tasks with six attempts each")
    if meta["tasks"] != json.loads(cloud.STUDY.read_bytes()):
        raise ValueError("Scenario set or reference answers changed")
    if meta["model"] != cloud.MODEL or meta["endpoint"] != cloud.ENDPOINT:
        raise ValueError("Unexpected model or provider")
    # Git can check out text files using a different line ending on Windows.
    version = meta.get("grader_version", 1)
    files = {1: "legacy_score.py", 2: "frozen_v2.py", 3: "local_score.py"}
    if version not in files:
        raise ValueError("Unsupported grader version")
    expected = {
        cloud.STUDY: meta["study_sha256"],
        cloud.ROOT / "evals" / files[version]: meta["checksums"]["local_score.py"],
    }
    if version == 3:
        expected[cloud.ROOT / "evals/frozen_v2.py"] = meta["checksums"]["frozen_v2.py"]
    for path, digest in expected.items():
        value = path.read_bytes().replace(b"\r\n", b"\n")
        if digest not in {
            hashlib.sha256(data).hexdigest() for data in (value, value.replace(b"\n", b"\r\n"))
        }:
            raise ValueError(f"Wrong version of {path.name}")
    if len({r["prompt"] for r in rows}) != 1:
        raise ValueError("Prompt version changed during study")
    for row in rows:
        if row["source"] != meta["source"] or row["block"] != 1 + row["repetition"] // 3:
            raise ValueError("Unexpected source or block")
        prompts = [t["query"] for t in row["turns"]]
        questions = tasks[row["id"]]["questions"]
        if prompts != questions[: len(prompts)] or (not row.get("error") and prompts != questions):
            raise ValueError("Question or turn mismatch")
        if any(c.get("model", meta["model"]) != meta["model"] for c in row["calls"]):
            raise ValueError("Wrong response model")
        if not row.get("error") and (
            not row["calls"]
            or not all(
                c.get("model") == meta["model"] and c["requests"][-1] == 200 for c in row["calls"]
            )
        ):
            raise ValueError("Missing live model response")
    return tasks


def classify(task, row, review, *, grader=meets_reference):
    turns = row["turns"]
    final = [turn["answer"] for turn in turns]
    drafts = [turn["draft"] for turn in turns]
    history = len(turns) == len(task["questions"]) and all(t["history"] for t in turns)
    key = review_id(row)
    accepted = review.get(key)
    if accepted is not None and type(accepted) is not bool:
        raise ValueError("Expected yes/no review labels")
    valid = history and not row.get("error")
    return {
        "id": row["id"],
        "repeat": row["repetition"] + 1,
        "block": row["block"],
        "automatic": bool(valid and grader(task, final)),
        "review": bool(valid and accepted) if accepted is not None else None,
        "review_id": key,
        "history": history,
        "error": row.get("error"),
        "verified": all(t["verified"] for t in turns) if history else None,
        "draft_match": bool(grader(task, drafts)) if history and all(drafts) else None,
        "draft_verified": all(t["draft_verified"] for t in turns) if history else None,
        "seconds": row["seconds"],
        "calls": len(row["calls"]),
    }


def breakdown(rows):
    return {
        "attempts": len(rows),
        "automatic": sum(row["automatic"] for row in rows),
        "review": sum(row["review"] for row in rows)
        if all(row["review"] is not None for row in rows)
        else None,
        "history_matches": sum(row["history"] for row in rows),
        "errors": sum(bool(row["error"]) for row in rows),
    }


def summarize(directory, review=None):
    meta, rows = records(directory)
    tasks = validate(meta, rows)
    if review is not None and set(review) != set(review_sheet(rows)):
        raise ValueError("Review must cover each distinct scenario and reply")
    grader = {1: legacy_matches, 2: study_matches, 3: meets_reference}[
        meta.get("grader_version", 1)
    ]
    scored = [classify(tasks[r["id"]], r, review or {}, grader=grader) for r in rows]
    by_topic, by_task = defaultdict(list), defaultdict(list)
    for row in scored:
        by_task[row["id"]].append(row)
        by_topic[row["id"].split("-")[0]].append(row)
    calls = [call for r in rows for call in r["calls"]]
    times = sorted(r["seconds"] for r in rows)
    summary = {
        "model": meta["model"],
        "source": meta["source"],
        "prompt": rows[0]["prompt"],
        "study_sha256": meta["study_sha256"],
        "grader_version": meta.get("grader_version", 1),
        "grader_sha256": meta["checksums"]["local_score.py"],
        "scenarios": len(tasks),
        "repeats": meta["repeats"],
        "total": breakdown(scored),
        "blocks": [breakdown([r for r in scored if r["block"] == n]) for n in (1, 2)],
        "topics": {key: breakdown(group) for key, group in by_topic.items()},
        "tasks": {key: breakdown(group) for key, group in by_task.items()},
        "consistent_passes": sum(all(x["automatic"] for x in group) for group in by_task.values()),
        "consistent_misses": sum(
            not any(x["automatic"] for x in group) for group in by_task.values()
        ),
        "calls": len(calls),
        "completions": sum(c.get("model") == meta["model"] for c in calls),
        "attempts_with_inference": sum(
            any(c.get("model") == meta["model"] for c in r["calls"]) for r in rows
        ),
        "http": dict(Counter(str(resp) for c in calls for resp in c["requests"])),
        "turns": sum(len(r["turns"]) for r in rows),
        "truncated": sum(c.get("finish") == "length" for c in calls),
        "tokens": {
            k: sum((c.get("usage") or {}).get(k) or 0 for c in calls)
            for k in ("prompt_tokens", "completion_tokens", "total_tokens")
        },
        "missing_token_counts": sum(
            (c.get("usage") or {}).get("total_tokens") is None for c in calls
        ),
        "median_seconds": round(median(times), 3),
        "p95_seconds": times[math.ceil(0.95 * len(rows)) - 1],
        "external_inference_charges_usd": meta["external_cost_usd"],
        "graded_drafts": sum(r["draft_match"] is not None for r in scored),
        "matching_drafts": sum(r["draft_match"] is True for r in scored),
        "matching_drafts_rejected": sum(
            r["draft_match"] is True and not r["draft_verified"] for r in scored
        ),
        "nonmatching_drafts_accepted": sum(
            r["draft_match"] is False and r["draft_verified"] for r in scored
        ),
        "distinct_answers_reviewed": len(review or {}),
        "disagreements": sum(r["automatic"] != r["review"] for r in scored) if review else None,
    }
    return summary, scored


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--review", type=Path, help="Optional JSON mapping review IDs to booleans")
    parser.add_argument(
        "--sheet", action="store_true", help="Create a version-hidden review sheet and exit"
    )
    args = parser.parse_args()
    if args.sheet:
        (args.directory / "review-sheet.json").write_text(
            json.dumps(review_sheet(records(args.directory)[1]), indent=2) + "\n", encoding="utf-8"
        )
    else:
        summary, scored = summarize(
            args.directory, json.loads(args.review.read_bytes()) if args.review else None
        )
        for name, value in (("summary", summary), ("scores", scored)):
            (args.directory / f"{name}.json").write_text(
                json.dumps(value, indent=2) + "\n", encoding="utf-8"
            )
        print(summary["total"])
