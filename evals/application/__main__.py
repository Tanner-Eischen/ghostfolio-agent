"""Run in a dedicated process. The default mode has no external model or provider."""

import argparse
import asyncio
import json
from decimal import Decimal
from pathlib import Path

from evals.application.cases import cases, reviewed_cases
from evals.application.runner import run
from evals.benchmark.statistics import paired_comparison
from evals.runner_api import publish_run


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, required=True, help="New directory for immutable run artifacts"
    )
    parser.add_argument(
        "--publish", action="store_true", help="Register locally in the evaluations dashboard"
    )
    parser.add_argument("--split", choices=["all", "development", "reserved"], default="all")
    parser.add_argument(
        "--reviewed-cases", type=Path, help="Use only an independently reviewed synthetic JSON set"
    )
    parser.add_argument("--repetitions", type=int, default=1, choices=range(1, 11))
    parser.add_argument("--case", action="append", help="Exact scenario ID, repeatable")
    parser.add_argument("--model", help="Opt in to a real OpenAI model instead of the local script")
    parser.add_argument(
        "--baseline-model", help="Compare a second model or prompt on the same cases"
    )
    parser.add_argument("--prompt", type=Path)
    parser.add_argument("--baseline-prompt", type=Path)
    parser.add_argument("--allow-paid", action="store_true")
    parser.add_argument("--request-limit", type=int, default=0, help="Total across both arms")
    parser.add_argument(
        "--budget-usd", type=Decimal, help="Reservation budget across all paid arms"
    )
    parser.add_argument(
        "--max-request-usd", type=Decimal, help="Conservative per-call reservation for either model"
    )
    args = parser.parse_args(argv)
    if (args.baseline_model or args.prompt or args.baseline_prompt) and not args.model:
        parser.error("Prompt and baseline options require a candidate --model")
    args.paired = bool(args.baseline_model or args.baseline_prompt)
    if args.model:
        if not args.allow_paid or not 1 <= args.request_limit <= 2000:
            parser.error("External models require --allow-paid and --request-limit from 1 to 2000")
        if any(
            n is None or not n.is_finite() or n <= 0
            for n in (args.budget_usd, args.max_request_usd)
        ):
            parser.error(
                "Provide positive --budget-usd and --max-request-usd for all external requests"
            )
        args.request_limit = min(
            args.request_limit, int(args.budget_usd // args.max_request_usd)
        ) // (2 if args.paired else 1)
        if not args.request_limit:
            parser.error("Insufficient budget for one request per arm")
    elif args.request_limit or args.budget_usd or args.max_request_usd or args.allow_paid:
        parser.error("Paid trial flags require --model")
    if args.reviewed_cases and args.split != "all":
        parser.error("A reviewed dataset is already separate from the public splits")
    try:
        corpus = reviewed_cases(args.reviewed_cases) if args.reviewed_cases else cases()
    except (ValueError, OSError, TypeError):
        parser.error("Invalid reviewed synthetic cases. See evals/application/README.md")
    selected = [
        c for c in corpus if args.split in ("all", c.split) and (not args.case or c.id in args.case)
    ]
    if not selected or args.case and set(args.case) != {c.id for c in selected}:
        parser.error("Unknown scenario or split mismatch")
    args.selected = selected
    if args.output.exists():
        parser.error("--output must name a new directory")
    return args


def compare(baseline, candidate):
    def records(report):
        return [
            dict(
                row,
                turns=[],
                status="infrastructure_error" if "error" in row else "completed",
                cost_usd=None,
                input_tokens=None,
                output_tokens=None,
            )
            for row in report["trials"]
            if not row["mutation"]
        ]

    return paired_comparison(records(baseline), records(candidate), seed=1729)


async def main(args):
    args.output.mkdir(parents=True, exist_ok=False)

    def save(name, payload):
        with (args.output / f"{name}.json").open("x", encoding="utf-8") as target:
            json.dump(payload, target, indent=2, ensure_ascii=True, allow_nan=False)

    async def evaluate(name, model, prompt):
        report = await run(
            args.selected,
            model=model,
            prompt=prompt.read_text(encoding="utf-8") if prompt else None,
            repetitions=args.repetitions,
            request_limit=args.request_limit,
            allow_paid=args.allow_paid,
        )
        if model:
            report["config_used"]["reserved_usd"] = str(
                report["config_used"]["requests"] * args.max_request_usd
            )
        save(name, report)
        if args.publish:
            publish_run(report)
        print(name, report["run_id"], json.dumps(report["metrics"]))
        return report

    baseline = None
    if args.paired:
        baseline = await evaluate(
            "baseline", args.baseline_model or args.model, args.baseline_prompt
        )
    candidate = await evaluate("candidate", args.model, args.prompt)
    failed = any(not t["passed"] for t in candidate["trials"])
    if baseline:
        comparison = compare(baseline, candidate)
        save("comparison", comparison)
        failed |= bool(comparison["regressed_scenarios"] or baseline["metrics"]["errors"])
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(arguments())))
