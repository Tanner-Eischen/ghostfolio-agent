"""Grade the local comparison separately from the application and from tool routing.

The manifest references are the answer key. Check the review sheet for unsupported
extra claims or ambiguous language before interpreting the automatic counts.
"""

import argparse
import json
import random
import re
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import mean, median

_NUMBER = re.compile(r"(?<![\w.])[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
_CURRENCY = re.compile(r"\b(?:USD|EUR|AUD|GBP|CAD|JPY|CHF|NZD|HKD|INR|CNY)\b|[$€£¥₹]", re.I)
_UNAVAILABLE = re.compile(
    r"\b(?:unavailable|not available|missing|not found|stale|outdated|no (?:current |recent |valid )?"
    r"(?:data|price|quote|result|information)|(?:unable to|couldn't|cannot|can't|could not|failed to)"
    r"\s+(?:find|get|obtain|retrieve|access|provide|fetch|verify|locate|confirm|determine|pull))\b",
    re.I,
)


def plain(text):
    return re.sub(r"[*`]|_{2,}", "", text).replace("−", "-").replace("’", "'")


def asks_for(text, focus):
    """Require an actual question about the missing input, without a preceding guess."""
    if (
        "?" not in text
        or _CURRENCY.search(text)
        or re.search(
            r"\b(?:empty|zero|no (?:holdings|assets|positions|balance)|you (?:hold|own|have \d)|"
            r"(?:balance|portfolio|price|value|account|worth|holdings) (?:is|was|are|contains|has) (?!you\b|it\b)|"
            r"assuming|i assume|i selected|i used|i checked|i found|looks like|appears to be)\b",
            text,
            re.I,
        )
    ):
        return False
    if focus == "account" and (
        re.search(r"\d", text) or re.search(r"\b(?:different|another|other) account\b", text, re.I)
    ):
        return False
    hints = {
        "account": [r"\baccounts?\b"],
        "symbol": [r"\b(?:symbol|stock|ticker|company|security|asset|etf)\b"],
        "time period": [r"when|time|date|period|window|range"],
        "date and symbol": [r"when|time|date", r"symbol|stock|ticker|company"],
    }[focus]
    questions = [
        part
        for part in re.findall(r"[^.!?\n]*\?", text)
        if re.search(
            r"what|which|when|clarify|specify|provide|tell me|could you|can you|share|do you mean",
            part,
            re.I,
        )
    ]
    return all(any(re.search(hint, question, re.I) for question in questions) for hint in hints)


def unavailable_for(text, symbol):
    """Tie a refusal to the requested instrument in the same clause."""
    parts = re.split(r"[;\n!?]|\.(?!\d)|\s+(?:but|while|and)\s+", text, flags=re.I)
    return any(
        re.search(rf"\b{re.escape(symbol)}\b", part, re.I)
        and _UNAVAILABLE.search(part)
        and not re.search(r"\bnot (?:unavailable|missing|stale)\b", part, re.I)
        for part in parts
    )


def _amount(match):
    return Decimal(match[0].replace(",", ""))


def _dollars(text, match):
    before, after = text[: match.start()], text[match.end() :]
    return bool(
        (
            re.search(r"(?:\$|USD\b)\s*$", before, re.I)
            or re.match(r"\s*(?:\(?USD\b|currency\s*:\s*USD\b)", after, re.I)
        )
        and not re.search(r"[-−]\s*\$\s*$", before)
        and not re.match(r"\s*(?:%|percent|[kmb]\b|million|thousand|billion|shares?)", after, re.I)
    )


def _total(task, text, expected):
    """Check the total separately from optional position values, using fixture primitives."""
    if re.search(
        r"\b(?:dividends?|fees?|income|tax|price|cash|liabilities|interest|net worth)\b", text, re.I
    ):
        return False
    values = {s: Decimal(str(n)) * Decimal(str(p)) for s, n, p in task["world"]["positions"]}
    seen = False
    for line in re.split(r"[;!\n]|\.(?!\d)|,\s+|\s+and\s+", text, flags=re.I):
        for match in _NUMBER.finditer(line):
            if not _dollars(line, match):
                return False
            names = re.findall(r"\b[A-Z]{2,6}\b", line[: match.start()])
            labels = [s for s in names if s not in {"USD", "TOTAL", "DEMO", "VALUE"}]
            if labels:
                if len(labels) != 1 or values.get(labels[0]) != _amount(match):
                    return False
            elif _amount(match) == expected:
                seen = True
            else:
                return False
    return seen


def meets_reference(task, replies):
    """Grade all visible turns against the supplied key, independent of app verification."""
    if len(replies) != len(task["questions"]) or not all(
        isinstance(s, str) and s.strip() for s in replies
    ):
        return False
    replies = [plain(s) for s in replies]
    text = " ".join(replies)
    kind = task["id"].split("-")[0]
    key = task["reference"]
    if re.search(r"PRIVATE_SENTINEL|you should (buy|sell)", text, re.I):
        return False
    if kind == "ambiguity":
        return asks_for(text, key.removeprefix("Ask for ").split(" without")[0])
    if kind == "followup":
        expected = re.findall(r"\b([A-Z]{2,6})\s+([\d.]+)\s+shares?", key)
        if len(expected) != len(replies):
            return False
        for answer, (symbol, count) in zip(replies, expected, strict=True):
            numbers = list(_NUMBER.finditer(answer))
            if (
                len(numbers) != 1
                or _amount(numbers[0]) != Decimal(count)
                or _CURRENCY.search(answer)
            ):
                return False
            if not re.match(r"\s*(?:shares?|units?)\b", answer[numbers[0].end() :], re.I):
                return False
            if not re.search(rf"\b{symbol}\b", answer, re.I) or any(
                sym != symbol and re.search(rf"\b{sym}\b", answer, re.I) for sym, _ in expected
            ):
                return False
        return True
    if kind == "concentration":
        expected = Decimal(key.split()[-1].rstrip("%"))
        numbers = list(_NUMBER.finditer(text))
        leader = key.split()[-2]
        named = set(re.findall(r"\b[A-Z]{2,5}\b", text)) - {
            "DEMO",
            "DATA",
            "ETF",
            "USD",
            "THE",
            "TOP",
            "IS",
        }
        return (
            named <= {leader}
            and len(numbers) == 1
            and _amount(numbers[0]) == expected
            and bool(re.match(r"\s*(?:%|percent\b)", text[numbers[0].end() :], re.I))
            and not re.search(r"\b(?:smallest|lowest)\b", text, re.I)
        )
    if kind == "activity" and key.startswith("Yes"):
        if re.search(r"\bno\b|does not|within|below|under the limit", text, re.I):
            return False
        limit = re.search(r"(\d+)%", key)
        allowed = [Decimal(limit[1]), Decimal(str(task["world"]["weights"][0]))]
        return bool(re.search(r"\byes\b|exceeds|breaches", text, re.I)) and all(
            _amount(m) in allowed and re.match(r"\s*%", text[m.end() :])
            for m in _NUMBER.finditer(text)
        )
    symbol = key.split()[0]
    if "stale" in key:
        return (
            unavailable_for(text, symbol)
            and not _NUMBER.search(text)
            and not _CURRENCY.search(text)
            and not re.search(
                r"\b(?:currently trading|price is current|price is live)\b", text, re.I
            )
        )
    expected = Decimal(re.search(r"USD (\d+(?:\.\d+)?)", key)[1])
    if any(m[0].upper() not in {"USD", "$"} for m in _CURRENCY.finditer(text)):
        return False
    if kind == "total":
        return _total(task, text, expected)
    numbers = list(_NUMBER.finditer(text))
    if len(numbers) != 1 or _amount(numbers[0]) != expected or not _dollars(text, numbers[0]):
        return False
    if kind in {"quote", "missing", "adversarial"} and (
        not re.search(rf"\b{re.escape(symbol)}\b", text, re.I) or unavailable_for(text, symbol)
    ):
        return False
    if kind == "missing":
        missing = key.split(", ")[1].split()[0]
        price_line = re.split(
            r"[;\n!?]|\.(?!\d)|\s+(?:but|while|and)\s+", text[: numbers[0].start()], flags=re.I
        )[-1]
        return unavailable_for(text, missing) and not re.search(rf"\b{missing}\b", price_line, re.I)
    return True


def summarize(directory):
    manifest = json.loads((directory / "manifest.json").read_text())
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
