"""Build the self-contained public lab from approved synthetic recordings only."""

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "frontend/lab"
RC4 = ROOT / "docs/evaluations/rc4"
RC5 = ROOT / "docs/evaluations/rc5"


def recordings():
    path = ROOT / "docs/evaluations/rc3-live/records.zip"
    with zipfile.ZipFile(path) as archive:
        rows = [json.loads(line) for line in archive.read("attempts.jsonl").splitlines()]
        meta = json.loads(archive.read("manifest.json"))
    selected = []
    for name, title, field, why in [
        (
            "followup-4",
            "A wrong share count",
            "holdings.MSFT.quantity",
            "The model guessed one share. The app had no current evidence for that answer. A fresh lookup returned three.",
        ),
        (
            "ambiguity-4",
            "An unspecified account",
            None,
            "No account was selected. The app withheld the tool list and asked the user to choose an account.",
        ),
        (
            "missing-1",
            "One quote is missing",
            "data.IBM.price",
            "Only IBM had a current quote. The app rebuilt the answer using that price and marked LOST unavailable.",
        ),
        (
            "total-1",
            "A correct total",
            "total_value",
            "The recorded balance matches the combined value of the two positions, in the portfolio currency.",
        ),
    ]:
        row = next(r for r in rows if r["id"] == name and r["repetition"] == 0)
        turn = row["turns"][-1]
        observed = None
        if field:
            output = turn["outputs"][0]
            if field == "total_value":
                observed = f"{output['currency']} {output['total_value']:g}"
            elif field.endswith(".quantity"):
                holding = next(h for h in output["holdings"] if h["symbol"] == field.split(".")[1])
                observed = f"{holding['quantity']:g} shares"
            else:
                quote = next(q for q in output["data"] if q["symbol"] == field.split(".")[1])
                observed = f"{quote['currency']} {quote['price']:g}"
        selected.append(
            {
                "id": name,
                "title": title,
                "query": turn["query"],
                "field": field,
                "observed": observed,
                "context": [t["query"] for t in row["turns"][:-1]],
                "draft": turn["draft"],
                "final": turn["answer"],
                "reason": why,
                "verified": turn["verified"],
                "draft_ok": turn["draft_verified"],
                "history": turn["history"],
                "seconds": row["seconds"],
                "tools": turn["tools"],
                "outputs": turn["outputs"],
                "model": meta["model"],
                "usage": [call["usage"] for call in row["calls"]],
            }
        )
    return {"traces": selected, "source": hashlib.sha256(path.read_bytes()).hexdigest()}


def comparison(reports):
    from evals.publish_comparison import aggregate, lookup_metrics

    totals = aggregate(reports)["panels"]
    panels = {}
    for name, report in reports.items():
        if report["study"]["repeats"] != 1:
            raise ValueError("The viewer requires one attempt per case and model")
        cases = []
        for task in report["study"]["tasks"]:
            models = []
            for label in report["study"]["models"]:
                trial = next(
                    t for t in report["rows"] if t["model"] == label and t["id"] == task["id"]
                )
                turn = next(iter(trial["turns"]), {})
                models.append(
                    {
                        "name": label.split("/")[-1],
                        "id": label,
                        "grades": trial["grades"],
                        "lookup": lookup_metrics(task, trial),
                        "alone": trial.get("alone", {}).get("answer", ""),
                        "tools": trial.get("proposal", ""),
                        "verified": trial.get("proposal", "") if turn.get("draft_verified") else "",
                        "full": turn.get("answer", ""),
                        "format": trial.get("format"),
                        "trace": trial.get("trace", {}),
                        "seconds": trial.get("seconds"),
                        "toolsUsed": turn.get("tools", []),
                        "evidence": turn.get("outputs", []),
                        "refs": trial.get("refs", []),
                        "restored": turn.get("history", False),
                        "checks": {
                            "draft": turn.get("draft_verified"),
                            "final": turn.get("verified"),
                            "triggers": turn.get("triggers", []),
                        },
                        "error": trial.get("error"),
                        "usage": [c.get("usage") for c in trial.get("calls", [])],
                        "baseline": {
                            k: trial.get("alone", {}).get(k) for k in ("seconds", "calls", "error")
                        },
                    }
                )
            cases.append(
                {
                    "id": task["id"],
                    "topic": task["topic"],
                    "query": task["questions"][0],
                    "key": task["key"],
                    "review": task.get("review"),
                    "models": models,
                }
            )
        panels[name] = {"cases": cases, "totals": totals[name]}
    return panels


def build(folder=RC5):
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from evals.publish_comparison import archive_results

    previous = archive_results(RC4)
    current = archive_results(folder)
    if previous == current:
        raise ValueError("The RC5 recording must be a separate run")
    if set(previous) != set(current) or any(
        previous[name]["study"][key] != current[name]["study"][key]
        for name in previous
        for key in ("tasks", "models")
    ):
        raise ValueError("Cannot compare different cases, answer keys or model IDs")
    data = recordings()
    data["comparison"] = comparison(current)
    data["previous"] = comparison(previous)
    page = (LAB / "page.html").read_text(encoding="utf-8")
    assets = {
        "MARK": (ROOT / "frontend/public/mark.svg").read_text(encoding="utf-8"),
        "STYLE": (LAB / "style.css").read_text(encoding="utf-8"),
        "SCRIPT": (LAB / "lab.js").read_text(encoding="utf-8"),
        "RECORDS": json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026"),
    }
    for key, value in assets.items():
        page = page.replace(f"__{key}__", value)
    return page


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    output = ROOT / "frontend/public/agent-lab.html"
    content = build()
    if args.check:
        if content != output.read_text(encoding="utf-8"):
            raise SystemExit("Regenerate the lab with python scripts/build_lab.py")
    else:
        output.write_text(content, encoding="utf-8", newline="\n")
