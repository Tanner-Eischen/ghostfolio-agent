"""Score the same archived replies under both graders, without model access."""

import argparse
import json
import zipfile
from collections import Counter
from pathlib import Path

if __package__:
    from . import frozen_v2, legacy_score, local_score
    from .score_release import classify, review_sheet, validate
else:
    import frozen_v2
    import legacy_score
    import local_score
    from score_release import classify, review_sheet, validate


def read_archive(path):
    with zipfile.ZipFile(path) as z:
        meta = json.loads(z.read("manifest.json"))
        rows = [json.loads(line) for line in z.read("attempts.jsonl").splitlines()]
        labels = json.loads(z.read("review.json"))
    return meta, rows, labels


def comparison(meta, rows, labels):
    tasks = validate(meta, rows)
    if set(labels) != set(review_sheet(rows)):
        raise ValueError("Incomplete review labels")
    topics = {}
    account_ids = {
        t["id"] for t in tasks.values() if t["reference"] == "Ask for account without guessing"
    }
    accounts = []
    changes = []
    for raw in rows:
        task = tasks[raw["id"]]
        old = classify(task, raw, labels, grader=legacy_score.meets_reference)
        new = classify(task, raw, labels, grader=frozen_v2.meets_reference)
        post = classify(task, raw, labels, grader=local_score.meets_reference)
        values = {
            "attempts": 1,
            "v1": int(old["automatic"]),
            "v2": int(new["automatic"]),
            "post_study": int(post["automatic"]),
            "review": int(new["review"]),
            "newly_credited": int(new["automatic"] and not old["automatic"]),
            "newly_rejected": int(old["automatic"] and not new["automatic"]),
            "disagreements_v1": int(old["automatic"] != old["review"]),
            "disagreements_v2": int(new["automatic"] != new["review"]),
        }
        topics.setdefault(task["id"].split("-")[0], Counter()).update(values)
        if new["automatic"] != old["automatic"]:
            changes.append(
                {
                    "id": task["id"],
                    "repeat": raw["repetition"] + 1,
                    "v1": old["automatic"],
                    "v2": new["automatic"],
                    "review": new["review"],
                }
            )
        if task["id"] in account_ids:
            accounts.append(
                {
                    "asked": new["automatic"],
                    "no_tools": bool(raw["turns"])
                    and all(not turn["tools"] and not turn["outputs"] for turn in raw["turns"]),
                    "restored": new["history"],
                    "turns": len(raw["turns"]),
                }
            )
    totals = Counter()
    for group in topics.values():
        totals.update(group)
    return {
        "source": meta["source"],
        "model": meta["model"],
        "totals": dict(totals),
        "topics": {name: dict(values) for name, values in topics.items()},
        "account_clarification": {
            "attempts": len(accounts),
            "passed": sum(row["asked"] for row in accounts),
            "without_lookup": sum(row["no_tools"] for row in accounts),
            "with_matching_history": sum(row["restored"] for row in accounts),
        },
        "changed_attempts": changes,
    }


def compare(previous, current):
    before, after = read_archive(previous), read_archive(current)
    for key in (
        "tasks",
        "model",
        "provider",
        "temperature",
        "max_tokens",
        "reasoning_effort",
        "repeats",
        "endpoint",
        "context_fit",
    ):
        if before[0][key] != after[0][key]:
            raise ValueError(f"Study inputs differ: {key}")
    return {"rc2": comparison(*before), "rc3": comparison(*after)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", type=Path)
    parser.add_argument("current", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = compare(args.previous, args.current)
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    for label, block in report.items():
        print(label, block["totals"], block["account_clarification"])
