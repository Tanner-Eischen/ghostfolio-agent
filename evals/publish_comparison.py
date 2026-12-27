"""Package the two frozen panels and the separate post-fix control run. No network access or model inference."""

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from evals.score_models import MODES, summarize
from evals.compare_models import read_cases

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "docs/evaluations/rc4"
PANELS = ("controls", "heldout", "recheck")


def read_results(directory):
    results = {panel: summarize(directory / panel) for panel in PANELS}
    a, b = results["controls"], results["heldout"]
    if any(
        a["study"][key] != b["study"][key] for key in ("models", "source", "repeats", "provider")
    ):
        raise ValueError("Study mismatch")
    if results["recheck"]["study"]["models"] != a["study"]["models"]:
        raise ValueError("Retest model mismatch")
    for panel, report in results.items():
        if report["panel"] != panel or report["study"]["tasks"] != read_cases(panel):
            raise ValueError("Panel mismatch")
        for row in report["rows"]:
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


def aggregate(results):
    summary = {
        "source": results["controls"]["study"]["source"],
        "provider": "Anonymous AI Horde",
        "provider_charges_usd": 0,
        "panels": {},
    }
    for name, report in results.items():
        rows = report["rows"]
        calls = [c for r in rows for c in r["calls"] + r.get("alone", {}).get("calls", [])]
        totals = {
            mode: {
                k: sum(r["grades"][mode] == k for r in rows)
                for k in ("pass", "unsupported", "incomplete", "withheld", "error")
            }
            for mode in MODES
        }
        summary["panels"][name] = {
            "source": report["study"]["source"],
            "cases": len(report["study"]["tasks"]),
            "attempts": len(rows),
            "models": report["models"],
            "totals": totals,
            "structured": sum(r.get("format") == "structured" for r in rows),
            "completions": sum("model" in c for c in calls),
            "reported_tokens": sum(c.get("usage", {}).get("total_tokens") or 0 for c in calls),
            "missing_usage": sum(c.get("usage", {}).get("total_tokens") is None for c in calls),
            "history_matches": sum(bool(r.get("turns") and r["turns"][0]["history"]) for r in rows),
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
    summary = aggregate(results)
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
