"""Diagnose saved Ghostfolio trials offline without modifying their grades or artifacts."""

import argparse
import hashlib
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from evals import score_models, score_release
from evals.publish_comparison import (
    BASELINE,
    REPORT,
    aggregate,
    archive_results,
    lookup_metrics,
    read_results,
)
from evals.regrade_releases import read_archive

RELEASES = {
    "rc2": BASELINE.parent / "rc2-live",
    "rc3": BASELINE.parent / "rc3-live",
    "rc4": BASELINE,
    "rc5": REPORT,
}
# Each label describes an observed boundary. A suggested probe is not a causal finding.
PROBES = {
    "provider_error": "Replay the interruption with a stubbed provider. Keep retries outside the primary score.",
    "execution_error": "Inspect the last completed trace event and reproduce the error without a live model.",
    "history_error": "Compare the displayed reply and verification state with the saved session.",
    "review_disagreement": "Replay the original reply with the frozen grader and inspect the independent review label.",
    "unexpected_read": "Repeat the ambiguous request and require clarification before any account read.",
    "missing_lookup": "Inspect offered tools and native calls. Replay with a valid read and with no evidence.",
    "tool_error": "Check rejected arguments and error codes. Compare a valid request for the same scope.",
    "wrong_scope": "Compare requested and returned accounts, symbols and periods. Swap in a mismatched result.",
    "extra_numbers": "Check each extra figure against the scoped result. Retest with only the requested fact.",
    "verifier_review": "Replay the draft against the recorded outputs and a mismatched fixture. Inspect the failing check.",
    "finalization": "Diff the accepted draft, displayed text and saved reply. Isolate formatting from the scorer.",
    "draft_miss": "Compare the draft with the key and tool evidence. Check units, gaps and unsupported claims.",
    "app_lookup_pass": "Compare the original proposal with the independent app read before crediting the model.",
    "answer_recovery": "Inspect which fact or clarification changed between the draft and the final answer.",
    "pass": "Keep as a positive control.",
}


def extra_numbers(key, text):
    """Flag a possible output-contract miss. Matching digits alone never proves a fact."""
    if "amount" not in key:
        return False
    normalized = text.replace("*", "").replace(",", "").replace("−", "-")
    numbers = [Decimal(m[0]) for m in score_models.AMOUNT.finditer(normalized)]
    return len(numbers) > 1 and Decimal(str(key["amount"])) in numbers


def classify(task, row, lookup):
    """Return one primary triage label. Preserve the independent scores alongside it."""
    turn = next(iter(row["turns"]), {})
    grades = row["grades"]
    if row.get("error"):
        return "provider_error" if row["error"] == "ProviderError" else "execution_error"
    if not turn.get("history"):
        return "history_error"
    if lookup["clarifications"] and not lookup["clarifications_without_lookup"]:
        return "unexpected_read"
    if lookup["required"] and not lookup["covered"]:
        if any(isinstance(out, dict) and "error" in out for out in turn.get("outputs", [])):
            return "tool_error"
        if lookup["native"] or lookup["app_lookup"] or turn.get("tools"):
            return "wrong_scope"
        return "missing_lookup"
    if grades["full"] == "pass":
        if lookup["app_lookup"]:
            return "app_lookup_pass"
        return "pass" if grades["tools"] == "pass" else "answer_recovery"
    if grades["verified"] == "pass":
        return "finalization"
    if grades["verified"] == "withheld" and (
        grades["tools"] == "pass"
        or (row.get("rejected") and extra_numbers(task["key"], turn.get("draft", "")))
    ):
        return "verifier_review"
    if grades["full"] == "unsupported" and extra_numbers(task["key"], turn["answer"]):
        return "extra_numbers"
    return "draft_miss"


def describe(panel, task, row):
    turn = next(iter(row["turns"]), {})
    lookup = lookup_metrics(task, row)
    category = classify(task, row, lookup)
    events = row.get("trace", {}).get("events", [])
    return {
        "panel": panel,
        "case": row["id"],
        "model": row["model"],
        "repeat": row["repeat"],
        "grades": row["grades"],
        "category": category,
        "lookup": lookup,
        "source": row["source"],
        "prompt": row["prompt"],
        "error": row.get("error"),
        "history": turn.get("history"),
        "triggers": turn.get("triggers", []),
        "tool_errors": [
            o["error"] for o in turn.get("outputs", []) if isinstance(o, dict) and "error" in o
        ],
        "events": [
            {k: e[k] for k in ("kind", "name", "origin", "status") if k in e} for e in events
        ],
        "detail": {
            "questions": task["questions"],
            "expected": task["key"],
            "proposal": row.get("proposal"),
            "draft": turn.get("draft"),
            "answer": turn.get("answer"),
            "tools": turn.get("tools", []),
            "outputs": turn.get("outputs", []),
        },
    }


def identity(trial):
    # The same control may appear in both controls and recheck.
    return tuple(trial[k] for k in ("panel", "model", "case", "repeat"))


def release_trials(folder):
    """Use each older study's own original grader and review sheet, including multi-turn cases."""
    archive = folder / "records.zip"
    meta, rows, labels = read_archive(archive)
    tasks = score_release.validate(meta, rows)
    if set(labels) != set(score_release.review_sheet(rows)):
        raise ValueError("Incomplete release review labels")
    grader = {
        1: score_release.legacy_matches,
        2: score_release.study_matches,
        3: score_release.meets_reference,
    }[meta.get("grader_version", 1)]
    scored = [score_release.classify(tasks[r["id"]], r, labels, grader=grader) for r in rows]
    with ZipFile(archive) as z:
        if json.loads(z.read("scores.json")) != scored:
            raise ValueError("Replayed grades differ from archived scores")

    def outcome(value):
        return "unknown" if value is None else "pass" if value else "miss"

    trials = []
    for row, score in zip(rows, scored, strict=True):
        task = tasks[row["id"]]
        turns = row["turns"]
        if score["error"]:
            category = "execution_error"
        elif not score["history"]:
            category = "history_error"
        elif score["automatic"] != score["review"]:
            category = "review_disagreement"
        elif not score["automatic"]:
            category = "verifier_review" if score["draft_match"] else "draft_miss"
        else:
            category = "answer_recovery" if score["draft_match"] is False else "pass"
        trials.append(
            {
                "panel": "release",
                "case": row["id"],
                "model": meta["model"],
                "repeat": score["repeat"],
                "category": category,
                "grades": {
                    "tools": outcome(score["draft_match"]),
                    "full": outcome(score["automatic"]),
                    "review": outcome(score["review"]),
                },
                "source": row["source"],
                "prompt": row["prompt"],
                "history": score["history"],
                "error": score["error"],
                "triggers": [t for turn in turns for t in turn.get("triggers", [])],
                "detail": {
                    "questions": task["questions"],
                    "expected": task["reference"],
                    "turns": [
                        {k: t.get(k) for k in ("draft", "answer", "tools", "outputs")}
                        for t in turns
                    ],
                },
            }
        )
    return trials


def load(path):
    """Read a published directory or a fresh compare_models output. Never run inference."""
    folder = RELEASES.get(str(path), Path(path))
    if (folder / "records.zip").is_file():
        with ZipFile(folder / "records.zip") as z:
            if "scores.json" in z.namelist():
                return release_trials(folder)
        published = json.loads((folder / "summary.json").read_bytes())
        digest = hashlib.sha256((folder / "records.zip").read_bytes()).hexdigest()
        if digest != published["evidence_sha256"]:
            raise ValueError("Archive digest does not match the published summary")
        panels = archive_results(folder)
        # Older publications omit coverage metrics. Compare the common scored fields.
        rebuilt = aggregate(panels)
        if published["panels"].keys() != panels.keys():
            raise ValueError("Published panel names differ")
        for panel, stats in published["panels"].items():
            for field in ("source", "cases", "attempts", "models", "totals", "history_matches"):
                if stats[field] != rebuilt["panels"][panel][field]:
                    raise ValueError(f"Replayed {panel}/{field} differs from the publication")
    elif (folder / "manifest.json").is_file():
        result = score_models.summarize(folder)
        panels = {result["panel"]: result}
    elif (folder / "controls" / "manifest.json").is_file():
        panels = read_results(folder)
    else:
        raise ValueError("Expected rc2, rc3, rc4, rc5 or a saved comparison directory")

    trials = []
    for panel, report in panels.items():
        study = report["study"]
        tasks = {t["id"]: t for t in study["tasks"]}
        if not tasks or len(tasks) != len(study["tasks"]):
            raise ValueError("Empty or duplicate case identifiers")
        if (
            study["files"]["score_models.py"]
            != hashlib.sha256(Path(score_models.__file__).read_bytes()).hexdigest()
        ):
            raise ValueError("The saved study used a different answer key")
        for row in report["rows"]:
            task = tasks[row["id"]]
            queries = [t["query"] for t in row["turns"]]
            if len(task["questions"]) != 1 or (
                (queries or not row.get("error")) and queries != task["questions"]
            ):
                raise ValueError("Expected a matching single-turn comparison")
            trial = describe(panel, task, row)
            # Compare input worlds as well as visible questions. The same
            # question can refer to different portfolios in different runs.
            context = [task, study["provider"], study["temperature"], study["max_tokens"]]
            trial["context_id"] = hashlib.sha256(
                json.dumps(context, sort_keys=True).encode()
            ).hexdigest()
            trials.append(trial)

    retries = folder / "retries.jsonl"
    if retries.is_file():
        originals = {
            (p, r["model"], r["id"], r["repeat"]): r
            for p, report in panels.items()
            for r in report["rows"]
        }
        index = {identity(r): r for r in trials}
        for line in retries.read_bytes().splitlines():
            retry = json.loads(line)
            key = (retry["panel"], retry["model"], retry["id"], retry["repeat"])
            primary = originals[key]
            if (
                not (primary.get("error") or primary.get("alone", {}).get("error"))
                or retry["primary_started"] != primary["started"]
                or retry["source"] != primary["source"]
                or retry["prompt"] != primary["prompt"]
                or retry.get("diagnostic") != 1 + len(index[key].get("retry_grades", []))
            ):
                raise ValueError("Unmatched diagnostic retry")
            task = next(t for t in panels[key[0]]["study"]["tasks"] if t["id"] == key[2])
            if not retry.get("error") and [t["query"] for t in retry["turns"]] != task["questions"]:
                raise ValueError("Retry question changed")
            index[key].setdefault("retry_grades", []).append(
                score_models.grade(task, retry)["full"]
            )
    return trials


def pair(trials, baseline):
    """Compare only identical requests. Never use order or a case ID alone."""
    before = {identity(t): t for t in baseline}
    if (
        len(before) != len(baseline)
        or len(trials) != len(before)
        or set(before) != {identity(t) for t in trials}
    ):
        raise ValueError("Comparison requires unique matched panels, models, cases and repeats")
    for t in trials:
        old = before[identity(t)]
        if t["panel"] == "release":
            raise ValueError("Use evals.regrade_releases to compare different legacy graders")
        if t["prompt"] != old["prompt"] or t["context_id"] != old["context_id"]:
            raise ValueError("Comparison request or expected result changed")
        was = old["grades"]["full"]
        now = t["grades"]["full"]
        t["baseline"] = {"grade": was, "category": old["category"]}
        t["change"] = {
            (True, True): "same_pass",
            (False, False): "same_miss",
            (True, False): "lost",
            (False, True): "gained",
        }[was == "pass", now == "pass"]


def needs_review(trial):
    return trial["grades"]["full"] != "pass" or trial["category"] not in (
        "pass",
        "app_lookup_pass",
        "answer_recovery",
    )


def diagnose(
    run="rc5",
    *,
    baseline=None,
    panel=None,
    case=None,
    model=None,
    repeat=None,
    include_all=False,
    detail=False,
):
    rows = load(run)
    if baseline is None and run == "rc5":
        baseline = "rc4"
    if baseline and baseline != "none":
        pair(rows, load(baseline))
    else:
        baseline = None
    if model:
        matches = {r["model"] for r in rows if model.casefold() in r["model"].casefold()}
        if len(matches) != 1:
            raise ValueError("Select one unique model name or fragment")
        model = matches.pop()
    filters = {"panel": panel, "case": case, "repeat": repeat, "model": model}
    chosen = sorted(
        (t for t in rows if all(v is None or t[k] == v for k, v in filters.items())), key=identity
    )
    if not chosen:
        raise ValueError("No trials match this selection")
    grades = Counter(t["grades"]["full"] for t in chosen)
    flagged = [t for t in chosen if needs_review(t)]
    stats = {
        "attempts": len(chosen),
        "final": dict(grades),
        "flagged": len(flagged),
        "categories": dict(Counter(t["category"] for t in chosen)),
        "draft_passes": sum(t["grades"]["tools"] == "pass" for t in chosen),
        "draft_pass_final_miss": sum(
            t["grades"]["tools"] == "pass" and t["grades"]["full"] != "pass" for t in chosen
        ),
        "draft_miss_final_pass": sum(
            t["grades"]["tools"] in {"miss", "incomplete", "unsupported"}
            and t["grades"]["full"] == "pass"
            for t in chosen
        ),
    }
    if "lookup" in chosen[0]:
        stats["lookups"] = dict(sum_lookups(chosen))
    else:
        stats["review"] = dict(Counter(t["grades"]["review"] for t in chosen))
    if baseline:
        stats["paired"] = dict(Counter(t["change"] for t in chosen))
    selected = chosen if include_all or case else flagged
    for t in selected:
        if not detail:
            t.pop("detail")
        t["probe"] = PROBES[t["category"]]
    return {
        "run": str(run),
        "baseline": str(baseline) if baseline else None,
        "summary": stats,
        "trials": selected,
    }


def sum_lookups(rows):
    counts = Counter()
    for row in rows:
        counts.update({k: int(v) for k, v in row["lookup"].items()})
    return counts


def display(report):
    s = report["summary"]
    print(
        f"{report['run']} | {s['final'].get('pass', 0)}/{s['attempts']} final passes, "
        f"{s['flagged']} for review, {len(report['trials'])} shown"
    )
    if "paired" in s:
        print(f"vs {report['baseline']} | {s['paired']}")
    if "lookups" in s:
        m = s["lookups"]
        print(
            f"Trials requiring data | {m['required']}, scoped results {m['covered']}, "
            f"model requested a read {m['native']}, app read {m['app_lookup']} (can overlap)"
        )
        print(
            f"Draft passes {s['draft_passes']}, gained at final {s['draft_miss_final_pass']}, "
            f"lost at final {s['draft_pass_final_miss']}"
        )
    if not report["trials"]:
        print("No findings in this selection. Add --all to inspect passing trials.")
    if "review" in s:
        print(f"Review labels | {s['review']}")
    for t in report["trials"]:
        print(f"\n{t['panel']}/{t['case']} | {t['model']} | repeat {t['repeat']} | {t['category']}")
        print("  " + ", ".join(f"{k}={v}" for k, v in t["grades"].items()))
        if "baseline" in t:
            print(f"  {t['change']} from {t['baseline']['grade']} ({t['baseline']['category']})")
        if "lookup" in t:
            flags = t["lookup"]
            active = [
                k
                for k in ("native", "app_lookup", "covered", "clarifications_without_lookup")
                if flags[k]
            ]
            print("  " + (", ".join(active) or "No recorded lookup coverage"))
        for key in ("error", "retry_grades", "tool_errors", "triggers"):
            if t.get(key):
                print(f"  {key} = {json.dumps(t[key])}")
        if "detail" in t:
            print(json.dumps({"events": t.get("events"), **t["detail"]}, indent=2))
        print("  " + t["probe"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", default="rc5", help="rc2..rc5 or a saved compare_models directory")
    parser.add_argument(
        "--baseline", help="Compare matched trials (default rc4 for rc5, none disables)"
    )
    parser.add_argument("--panel")
    parser.add_argument("--case")
    parser.add_argument("--model", help="A unique case-insensitive model fragment")
    parser.add_argument("--repeat", type=int)
    parser.add_argument(
        "--all", dest="include_all", action="store_true", help="Include passing trials"
    )
    parser.add_argument(
        "--detail", action="store_true", help="Include synthetic text and tool outputs"
    )
    parser.add_argument("--json", action="store_true", help="Print the report as JSON")
    args = vars(parser.parse_args())
    output_json = args.pop("json")
    try:
        report = diagnose(**args)
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        BadZipFile,
    ) as exc:
        parser.error(f"Invalid evaluation evidence or selection: {exc}")
    if output_json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        display(report)


if __name__ == "__main__":
    main()
