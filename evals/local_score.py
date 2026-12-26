"""Grade the local comparison separately from the application and from tool routing.

The manifest references are the answer key. Check the review sheet for unsupported
extra claims or ambiguous language before interpreting the automatic counts.
"""

import argparse
import json
import random
import re
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

if __package__:
    from . import frozen_v2
else:
    import frozen_v2


def normalize_examples(text):
    """An abbreviation in a parenthetical example does not end the question."""
    return re.sub(r"\b(?:e\.\s*g\.|i\.\s*e\.)(?=\W|$)", "for example", text, flags=re.I)


def asks_for(text, focus):
    return frozen_v2.asks_for(normalize_examples(text), focus)


def meets_reference(task, replies):
    if task["id"].startswith("ambiguity-"):
        replies = [normalize_examples(s) if isinstance(s, str) else s for s in replies]
    return frozen_v2.meets_reference(task, replies)


def summarize(directory):
    manifest = json.loads((directory / "manifest.json").read_text())
    if manifest.get("grader_version") == 2:
        return frozen_v2.summarize(directory)
    if manifest.get("grader_version", 1) == 1:
        if __package__:
            from .legacy_score import summarize as historical
        else:
            from legacy_score import summarize as historical
        return historical(directory)
    tasks = {task["id"]: task for task in manifest["tasks"]}
    rows = []
    grouped = defaultdict(dict)
    for line in (directory / "attempts.jsonl").read_text(encoding="utf-8").splitlines():
        trial = json.loads(line)
        turns = trial["turns"]
        task = tasks[trial["id"]]
        replies = [turn["answer"] for turn in turns]
        drafts = [turn["draft"] for turn in turns]
        final = meets_reference(task, replies)
        draft = (
            meets_reference(task, drafts)
            if all(drafts) and len(drafts) == len(replies) and drafts
            else None
        )
        checked = all(t["draft_verified"] for t in turns) if turns else None
        history = bool(turns) and all(t["history"] for t in turns)
        row = {
            "id": trial["id"],
            "revision": trial["revision"],
            "repetition": trial["repetition"],
            "seconds": trial["seconds"],
            "calls": len(trial["calls"]),
            "draft_meets_key": draft,
            "draft_verified": checked,
            "final_meets_key": final,
            "passed": final and history and "error" not in trial,
            "history": history,
            "error": trial.get("error"),
            "reference": task["reference"],
            "answers": replies,
            "tools": [call["name"] for t in turns for call in t["tools"]],
            "sample_labeled": bool(
                re.search(r"demo|sample|synthetic|mock", " ".join(replies), re.I)
            ),
        }
        rows.append(row)
        grouped[(row["id"], row["repetition"])][row["revision"]] = row["passed"]
    by_side = {}
    for label in ("before", "after"):
        side = [r for r in rows if r["revision"] == label]
        if not side:
            continue
        by_side[label] = {
            "tasks": sum(r["passed"] for r in side),
            "attempts": len(side),
            "median_seconds": median(r["seconds"] for r in side),
            "requests": sum(r["calls"] for r in side),
            "wrong_draft_accepted": sum(
                r["draft_meets_key"] is False and r["draft_verified"] is True for r in side
            ),
            "wrong_drafts": sum(r["draft_meets_key"] is False for r in side),
            "correct_draft_rejected": sum(
                r["draft_meets_key"] is True and r["draft_verified"] is False for r in side
            ),
            "correct_drafts": sum(r["draft_meets_key"] is True for r in side),
            "matching_histories": sum(r["history"] for r in side),
        }
    families = defaultdict(list)
    for (case, _), pair in grouped.items():
        if set(pair) == {"before", "after"}:
            families[case.split("-")[0]].append(int(pair["after"]) - int(pair["before"]))
    interval = None
    if len(families) > 1:
        rng = random.Random(1729)
        samples = list(families.values())
        deltas = sorted(
            mean(value for group in rng.choices(samples, k=len(samples)) for value in group)
            for _ in range(10000)
        )
        interval = [deltas[249], deltas[9749]]
    pairs = sum(map(len, families.values()))
    return {
        "summary": by_side,
        "paired_tasks": pairs,
        "families": len(families),
        "unobserved_pairs": len(tasks) * manifest["repeats"] - pairs,
        "family_bootstrap_95": interval,
        "external_charges_usd": 0,
        "trials": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    result = summarize(args.directory)
    (args.directory / "scores.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["summary"], indent=2))
