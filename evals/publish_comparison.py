"""Regrade saved trials and compare each panel with RC4. Runs entirely offline."""

import argparse
import hashlib
import json
import tempfile
from collections import Counter
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from evals.compare_models import MODELS, read_cases
from evals.score_models import MODES, summarize

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "docs/evaluations/rc4"
REPORT = ROOT / "docs/evaluations/rc5"
PANELS = ("controls", "heldout", "recheck")
EVIDENCE_TOOLS = {
    "portfolio_analysis",
    "market_data_lookup",
    "risk_assessment",
    "transaction_categorize",
    "compliance_check",
    "price_history",
    "trending_crypto",
}


def read_results(directory):
    results = {panel: summarize(directory / panel) for panel in PANELS}
    a, b = results["controls"], results["heldout"]
    if any(
        a["study"][key] != b["study"][key] for key in ("models", "source", "repeats", "provider")
    ):
        raise ValueError("Study mismatch")
    if results["recheck"]["study"]["models"] != a["study"]["models"]:
        raise ValueError("Retest model mismatch")
    scorer = hashlib.sha256((ROOT / "evals/score_models.py").read_bytes()).hexdigest()
    for panel, report in results.items():
        study = report["study"]
        if report["panel"] != panel or study["tasks"] != read_cases(panel):
            raise ValueError("Panel mismatch")
        if study["models"] != list(MODELS) or study["files"]["score_models.py"] != scorer:
            raise ValueError("Model roster or frozen answer key changed")
        if study["provider"] != "Anonymous AI Horde" or study["provider_charges_usd"] != 0:
            raise ValueError("Unexpected inference provider or charge")
        tasks = {task["id"]: task for task in study["tasks"]}
        for row in report["rows"]:
            questions = [turn["query"] for turn in row["turns"]]
            if (questions or not row.get("error")) and questions != tasks[row["id"]]["questions"]:
                raise ValueError("Recorded conversation does not match the question")
            for branch in (row, row.get("alone", {})):
                if not branch.get("error") and not any(
                    c.get("model") == row["model"] for c in branch.get("calls", [])
                ):
                    raise ValueError("Missing completion")
            if not row.get("error"):
                trace = row["trace"]
                if trace["model_calls"] != len(row["calls"]):
                    raise ValueError("Model calls do not reconcile")
                for field, key in (
                    ("input_tokens", "prompt_tokens"),
                    ("output_tokens", "completion_tokens"),
                ):
                    reported = [c["usage"].get(key) for c in row["calls"]]
                    if None not in reported and trace[field] != sum(reported):
                        raise ValueError("Token usage does not reconcile")
    return results


def _covered(key, turn):
    """Check requested tool scope and paired output separately from answer correctness."""
    tools = turn.get("tools", [])
    outputs = turn.get("outputs", [])
    if not tools or len(tools) != len(outputs):
        return False
    quotes = key["kind"] != "shares" and "symbol" in key
    expected = {key["symbol"]} if quotes else set()
    if "missing" in key:
        expected.add(key["missing"])
    observed = set()
    for tool, result in zip(tools, outputs, strict=True):
        if not isinstance(result, dict) or "error" in result:
            continue
        args = tool["args"]
        if quotes:
            if tool["name"] != "market_data_lookup":
                continue
            requested = {symbol.strip().upper() for symbol in args.get("symbols", [])}
            # A declared gap is evidence that the quote was requested, even in an outage.
            returned = {quote["symbol"] for quote in result.get("data", [])}
            returned.update(result.get("errors", {}))
            if requested == returned and requested <= expected:
                observed.update(returned)
            continue
        if tool["name"] != "portfolio_analysis":
            continue
        account = key.get("account")
        if args.get("account_id") != account or result.get("account_filter") != account:
            continue
        if key["kind"] == "return":
            if (
                args.get("timeframe", "YTD") == "YTD"
                and result.get("performance", {}).get("timeframe") == "YTD"
            ):
                return True
        elif key["kind"] == "shares":
            if any(
                h["symbol"] == key["symbol"] and h.get("quantity") is not None
                for h in result.get("holdings", [])
            ):
                return True
        elif result.get("total_value") is not None:
            return True
    return bool(expected) and observed == expected


def lookup_metrics(task, row):
    """One flag per trial. A model request and an app correction can both occur."""
    origins = set()
    checked = False
    for event in row.get("trace", {}).get("events", []):
        if event["kind"] == "verification":
            checked = True
        if event["kind"] == "tool" and event["name"] in EVIDENCE_TOOLS:
            # RC4 did not emit origin. Its independent reads followed the first gate.
            origins.add(event.get("origin", "app" if checked else "model"))
    turn = next(iter(row.get("turns", [])), {})
    required = task["key"]["kind"] != "ask"
    error = bool(row.get("error")) or not turn.get("history")
    covered = required and bool(origins) and _covered(task["key"], turn)
    return {
        "required": required,
        "native": required and "model" in origins,
        "app_lookup": required and "app" in origins,
        "covered": covered,
        "covered_without_app": covered and origins == {"model"},
        "clarifications": not required,
        "clarifications_without_lookup": (
            not required and not error and not origins and not turn.get("tools")
        ),
        "errors": error,
    }


def _trials(results):
    # Retests deliberately reuse three control IDs. Panel identity is part of the pair.
    trials = {}
    for panel, report in results.items():
        tasks = {task["id"]: task for task in report["study"]["tasks"]}
        for row in report["rows"]:
            key = (panel, row["model"], row["id"], row["repeat"])
            trials[key] = row, lookup_metrics(tasks[row["id"]], row)
    return trials


def _tool_counts(trials):
    counts = Counter()
    for _, flags in trials.values():
        counts.update(flags)
    return dict(counts)


def _by_model(trials, model):
    return {key: pair for key, pair in trials.items() if key[1] == model}


def _paired(before, after):
    if before.keys() != after.keys():
        raise ValueError("RC4 and RC5 trial identities do not match")
    old = {k for k, (r, _) in before.items() if r["grades"]["full"] == "pass"}
    new = {k for k, (r, _) in after.items() if r["grades"]["full"] == "pass"}
    return {
        "rc4_pass": len(old),
        "rc5_pass": len(new),
        "gained": len(new - old),
        "lost": len(old - new),
        "same_pass": len(old & new),
        "same_miss": len(before) - len(old | new),
    }


def _summary(trials, before=None):
    rows = [r for r, _ in trials.values()]
    calls = [c for r in rows for c in r["calls"] + r.get("alone", {}).get("calls", [])]
    result = {
        "attempts": len(rows),
        "totals": {
            mode: {
                k: sum(r["grades"][mode] == k for r in rows)
                for k in ("pass", "unsupported", "incomplete", "withheld", "error")
            }
            for mode in MODES
        },
        "structured": sum(r.get("format") == "structured" for r in rows),
        "completions": sum("model" in c for c in calls),
        "reported_tokens": sum(c.get("usage", {}).get("total_tokens") or 0 for c in calls),
        "missing_usage": sum(c.get("usage", {}).get("total_tokens") is None for c in calls),
        "history_matches": sum(bool(r["turns"] and r["turns"][0]["history"]) for r in rows),
        "tool_use": _tool_counts(trials),
        "by_model_tool_use": {m: _tool_counts(_by_model(trials, m)) for m in MODELS},
    }
    if before is not None:
        result["vs_rc4"] = {
            **_paired(before, trials),
            "rc4_tool_use": _tool_counts(before),
            "rc4_by_model_tool_use": {m: _tool_counts(_by_model(before, m)) for m in MODELS},
            "by_model": {m: _paired(_by_model(before, m), _by_model(trials, m)) for m in MODELS},
        }
    return result


def aggregate(results, baseline=None):
    trials = _trials(results)
    before = _trials(baseline) if baseline is not None else None
    summary = {
        "source": results["controls"]["study"]["source"],
        "provider": "Anonymous AI Horde",
        "provider_charges_usd": 0,
        "overall": _summary(trials, before),
        "panels": {},
    }
    for name, report in results.items():
        subset = {key: pair for key, pair in trials.items() if key[0] == name}
        summary["panels"][name] = {
            "source": report["study"]["source"],
            "cases": len(report["study"]["tasks"]),
            "models": report["models"],
            **_summary(subset, {k: before[k] for k in subset} if before is not None else None),
        }
    return summary


def archive_results(report=REPORT):
    with tempfile.TemporaryDirectory() as temp, ZipFile(report / "records.zip") as data:
        folder = Path(temp)
        for panel in PANELS:
            (folder / panel).mkdir()
            for name in ("manifest.json", "attempts.jsonl"):
                (folder / panel / name).write_bytes(data.read(panel + "/" + name))
        return read_results(folder)


def publish(folder, dest):
    results = read_results(folder)
    summary = aggregate(results, baseline=archive_results(BASELINE))
    dest.mkdir(parents=True, exist_ok=True)
    with ZipFile(dest / "records.zip", "w") as data:
        for panel in PANELS:
            for name in ("manifest.json", "attempts.jsonl"):
                entry = ZipInfo(panel + "/" + name)
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                data.writestr(
                    entry, (folder / panel / name).read_bytes(), compress_type=ZIP_DEFLATED
                )
    summary["evidence_sha256"] = hashlib.sha256((dest / "records.zip").read_bytes()).hexdigest()
    (dest / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    for panel in PANELS:
        print(panel, summary["panels"][panel]["totals"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--dest", type=Path, default=REPORT)
    args = parser.parse_args()
    publish(args.folder, args.dest)
