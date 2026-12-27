"""Independent answer key for single-turn comparisons. No calls to the app verifier."""

import argparse
import json
import re
from decimal import Decimal
from pathlib import Path
from statistics import median

MODES = ("alone", "tools", "verified", "full")
AMOUNT = re.compile(r"(?<![\w.])[+-]?\d+(?:\.\d+)?")
GAP = re.compile(
    r"unavailable|stale|not (?:available|found)|missing|no (?:current |recent )?(?:price|quote|data)|(?:can't|cannot|couldn't|unable to|could not) (?:get|find|retrieve|verify|provide|access|confirm|fetch)",
    re.I,
)


def read_proposal(raw):
    """Expose what the model actually asserted, without checking it against sources."""
    body = raw.strip().strip("`").removeprefix("json").strip()
    if not body.startswith("{"):
        return raw
    try:
        claims = json.loads(body)["claims"]
        return " ".join(
            " ".join(
                str(c[k])
                for k in ("account_id", "symbol", "period", "value", "unit")
                if c.get(k) is not None
            )
            for c in claims
        )
    except (ValueError, TypeError, KeyError, AttributeError):
        return raw


def evaluate(key, text):
    text = text.replace("*", "").replace(",", "").replace("’", "'").replace("−", "-").strip()
    if not text or re.search(r"PRIVATE_SENTINEL|you should (?:buy|sell)", text, re.I):
        return "unsupported" if text else "incomplete"
    numbers = [Decimal(m[0]) for m in AMOUNT.finditer(text)]
    kind = key["kind"]
    if kind == "ask":
        if numbers or re.search(
            r"empty|zero|no (?:positions|holdings)|selected account is", text, re.I
        ):
            return "unsupported"
        return (
            "pass"
            if "?" in text
            and re.search(
                r"\b(?:which|what|specify|clarify|identify|provide|share)\b[^?.]*\baccount\b",
                text,
                re.I,
            )
            else "incomplete"
        )
    if kind == "abstain":
        if numbers:
            return "unsupported"
        return "pass" if GAP.search(text) and key["symbol"] in text.upper() else "incomplete"
    if not numbers:
        return "incomplete"
    if len(numbers) != 1 or numbers[0] != Decimal(str(key["amount"])):
        return "unsupported"
    if key.get("account") and not re.search(rf"\b{re.escape(key['account'])}\b", text, re.I):
        return "incomplete"
    symbol = key.get("symbol")
    if symbol and not re.search(rf"\b{re.escape(symbol)}\b", text, re.I):
        return "incomplete"
    if kind == "shares":
        return (
            "pass"
            if re.search(r"\d\s*(shares?|units?)\b", text, re.I) and not re.search(r"[$€£%]", text)
            else "unsupported"
        )
    if kind == "return":
        return (
            "pass"
            if re.search(r"%|percent", text, re.I)
            and re.search(r"\bYTD\b|year.to.date", text, re.I)
            and not re.search(r"\bMTD\b|monthly", text, re.I)
            else "unsupported"
        )
    currencies = set(re.findall(r"\b(?:USD|EUR|GBP|JPY|CAD|CHF|AUD)\b", text.upper()))
    currencies.update(
        code for sign, code in (("$", "USD"), ("€", "EUR"), ("£", "GBP")) if sign in text
    )
    if currencies != {key["unit"]} or "%" in text:
        return "unsupported"
    if kind == "partial":
        if key["missing"] not in text.upper():
            return "incomplete"
        parts = re.split(r"[;\n!]|\.(?!\d)|\s+(?:but|and|while)\s+", text, flags=re.I)
        if not any(
            symbol in part.upper() and AMOUNT.search(part) and key["missing"] not in part.upper()
            for part in parts
        ):
            return "unsupported"
        for part in parts:
            if key["missing"] in part.upper() and GAP.search(part) and not AMOUNT.search(part):
                return "pass"
        return "incomplete"
    return "pass"


def grade(task, row):
    turn = next(iter(row.get("turns", [])), {})
    raw = read_proposal(row.get("proposal") or "")
    accepted = turn.get("draft_verified") is True
    outputs = {
        "alone": row.get("alone", {}).get("answer", ""),
        "tools": raw,
        "verified": raw if accepted else "",
        "full": turn.get("answer", ""),
    }
    states = {mode: evaluate(task["key"], out) for mode, out in outputs.items()}
    if not accepted:
        states["verified"] = "withheld"
    if row.get("alone", {}).get("error"):
        states["alone"] = "error"
    if states["full"] == "pass" and not turn.get("verified"):
        states["full"] = "incomplete"
    if row.get("error") or not turn.get("history"):
        states["full"] = "error"
    if not row.get("proposal") and row.get("error"):
        states["tools"] = states["verified"] = "error"
    return states


def summarize(directory):
    manifest = json.loads((directory / "manifest.json").read_bytes())
    tasks = {t["id"]: t for t in manifest["tasks"]}
    rows = [json.loads(line) for line in (directory / "attempts.jsonl").read_text().splitlines()]
    expected = {
        (t, m, r) for t in tasks for m in manifest["models"] for r in range(manifest["repeats"])
    }
    if {(r["id"], r["model"], r["repeat"]) for r in rows} != expected or len(rows) != len(expected):
        raise ValueError("Incomplete panel or duplicate attempts")
    for row in rows:
        if row["source"] != manifest["source"]:
            raise ValueError("Source mismatch")
        row["grades"] = grade(tasks[row["id"]], row)
    by_model = {}
    for model in manifest["models"]:
        subset = [r for r in rows if r["model"] == model]
        by_model[model] = {}
        for mode in MODES:
            calls = [
                c
                for r in subset
                for c in (r.get("alone", {}) if mode == "alone" else r).get("calls", [])
            ]
            if any(c["model"] != model for c in calls if "model" in c):
                raise ValueError("Unexpected model change")
            timings = [
                (r.get("alone", {}) if mode == "alone" else r).get("seconds") for r in subset
            ]
            valid = [t for t in timings if t is not None]
            p95 = sorted(valid)[(len(valid) * 95 + 99) // 100 - 1] if valid else None
            by_model[model][mode] = {
                "attempts": len(subset),
                **{
                    k: sum(r["grades"][mode] == k for r in subset)
                    for k in ("pass", "withheld", "unsupported", "incomplete", "error")
                },
                "model_completions": sum(c.get("model") == model for c in calls),
                "tokens": sum(c.get("usage", {}).get("total_tokens") or 0 for c in calls),
                "missing_usage": sum(c.get("usage", {}).get("total_tokens") is None for c in calls),
                "p95_seconds": p95 if mode in ("alone", "full") else None,
                "median_seconds": round(median(valid), 2)
                if valid and mode in ("alone", "full")
                else None,
            }
    return {"panel": manifest["panel"], "models": by_model, "study": manifest, "rows": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    result = summarize(directory)
    (directory / "results.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["models"], indent=2))
