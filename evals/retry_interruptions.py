"""Collect separate, unscored diagnostics for interrupted synthetic requests.

The 75 primary rows are immutable. A wrong answer never qualifies for a retry.
Only the local panel definitions supply questions and provider fixtures.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from evals import compare_models as campaign
from evals.score_models import grade, summarize


def interrupted(row):
    return bool(row.get("error") or row.get("alone", {}).get("error"))


def identity(panel, row):
    return panel, row["model"], row["id"], row["repeat"]


def diagnostic_targets(root, previous):
    """Use only incomplete service calls, and stop after a complete response."""
    for panel in campaign.PANELS:
        path = root / panel
        cases = campaign.read_cases(panel)
        expected = campaign.manifest(panel, cases, 1)
        study = summarize(path)
        if study["study"] != expected:
            raise ValueError(f"Study changed for {panel}")
        by_id = {c["id"]: c for c in cases}
        for trial in study["rows"]:
            key = identity(panel, trial)
            prior = previous.get(key, [])
            if not interrupted(trial) or len(prior) >= 2 or any(not interrupted(r) for r in prior):
                continue
            yield panel, trial, by_id[trial["id"]], len(prior) + 1


def collect(root):
    path = root / "retries.jsonl"
    previous = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            previous.setdefault(identity(row["panel"], row), []).append(row)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "HOME",
            "USERPROFILE",
            "LOCALAPPDATA",
            "TEMP",
            "TMP",
        }
    }
    env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    targets = list(diagnostic_targets(root, previous))
    with path.open("a", encoding="utf-8", newline="\n") as out:
        for panel, trial, case, number in targets:
            model = trial["model"]
            with subprocess.Popen(
                [sys.executable, campaign.__file__, "--worker", model],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                env=env,
            ) as worker:
                try:
                    retry = campaign.invoke(worker, trial["repeat"], model, case)
                finally:
                    worker.stdin.close()
            if retry["source"] != trial["source"]:
                raise ValueError("Application changed")
            calls = retry["calls"] + retry["alone"]["calls"]
            if any(c.get("model") != model for c in calls):
                retry["error"] = "ProviderError"
            retry.update(
                panel=panel,
                diagnostic=number,
                primary_started=trial["started"],
                grades=grade(case, retry),
            )
            out.write(json.dumps(retry, allow_nan=False) + "\n")
            out.flush()
            print(panel, model, case["id"], "retry", number, retry["grades"]["full"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--allow-public-synthetic", action="store_true", required=True)
    collect(parser.parse_args().root)
