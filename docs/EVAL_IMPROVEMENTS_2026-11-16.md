# Outcome evaluation implementation — 2026-11-16

Follow-up: [real-model comparisons and v3 grader corrections](REAL_MODEL_COMPARISON_2026-11-16.md)
are recorded separately; this document preserves the initial implementation stage.

This implementation upgrades grader validity and adds a reproducible paired
comparison workflow. It preserves the existing application fixes and the legacy
dashboard's smoke-suite contract.

## Implemented

- **Legacy grader validity:** all 75 cases require explicit criteria; the 12 empty
  cases now have no-tool/nonempty/lexical behavior checks. Nested structured
  evidence, finite signed numeric comparisons, tolerance handling, future-date
  rejection, and confidence bounds have rejecting regression cases. Historical
  feedback cannot change objective pass/fail. Sessions are unique and cleaned up.
- **Measured versus missing evidence:** omitted cross-source/optional temporal
  evidence reports `not_evaluated`, is excluded from the measured-gate fraction,
  and cannot count as all gates passing. A failed measured gate cannot be masked
  by averaging other gates.
- **Outcome scenarios:** 20 scenarios / 24 turns across three frozen synthetic
  worlds, with 12 development and 8 holdout scenarios. Account-scoped holdings,
  shared tickers, signed returns, currency, empty/invalid accounts, provider
  outages, stale quotes, clarification, untrusted tool content, and multi-turn
  switching are covered.
- **Independent references:** fixture primitives and final-answer references are
  separate. Agent adapters accept only the fixture and user message. Decimal-based
  tests independently recompute expected positions, totals, and fractional returns.
  Grader mutation tests establish that incorrect outcomes fail.
- **Reproducible experiments:** fresh adapters, fixtures, and UUID sessions per
  trial; matched scenario/repetition pairs; seeded randomized execution order;
  file/data/prompt hashes, dependency versions, model settings, and dirty Git state.
  Dataset hashes cover the exact bytes parsed; edits during a run invalidate it.
- **Evidence and statistics:** full JSON traces and criterion evidence, Markdown
  summaries, per-scenario/category success, first-attempt and all-trials success,
  paired family-bootstrap intervals, failure examples, observed latency, and
  explicitly unavailable costs where usage/prices are unknown.
- **Model-ready adapters:** a real LangGraph/OpenAI adapter operates on local
  fixture tools with structured final answers, tool/turn/time limits, and aggregate
  current-turn usage. It is tested with a fake local model. Model credentials are
  excluded from public configs, and calls require `--allow-paid`.
- **CI:** dataset validation, regression tests, a bounded offline paired comparison,
  and uploaded report artifacts. The updated workflow has not been pushed or
  observed running remotely.

## Recorded comparison

The [example report](evaluations/offline-demo-2026-11-16/REPORT.md) and its adjacent
`report.json` contain 120 trials: 12 development scenarios × 5 repetitions × 2
policies. The deliberately faulty baseline passed **25/60** and the corrected
policy passed **60/60**. There were no infrastructure failures or malformed outputs.
The family-bootstrap delta interval is descriptive for this small curated suite.

This is **deterministic harness validation**, not a measured gain between LLMs or
between historical production commits. No paid calls, real portfolio data, or live
service acceptance tests were used. Structured JSON correctness does not measure
freeform explanation helpfulness. The initially authored holdout was inspected
while validating the implementation; future independent holdout data is needed
before making blind-generalization claims.

## Reproduce

```sh
python -m evals.benchmark --repetitions 5 --require-candidate-pass --fail-on-regression
python -m pytest tests/test_evals -q
python -m evals.run_evals --validate
python -m ruff check evals tests/test_evals
```

See [the benchmark guide](../evals/benchmark/README.md) for model configurations,
partition rules, grading tolerances, uncertainty methodology, and cost semantics.

## Verification

- Full backend suite on the final implementation: **684 passed, 6 skipped**.
  Coverage was collected across `src` and `evals` (69% combined). Four skipped
  tests need real model credentials; two need a Docker engine/image. Existing
  datetime and related deprecation warnings remain. Local log:
  `scratch/audit/evals-verified-full-suite.txt`.
- Focused eval suite: **123 passed**, including subprocess CLI/exit-code tests,
  real LangGraph execution with a fake model, mutation-based grader tests,
  fixture/reference isolation, paired statistics, and the concurrent-edit hash
  regression. Outcome grader coverage is 97%; adapter coverage is 96%; dataset
  loader coverage is 100%. CLI subprocesses are exercised but are not included
  in the parent process's line-coverage figures.
- Full configured Ruff passed for **all `evals` and `tests/test_evals`**. The
  documented syntax/undefined-name check also passed across `src`, `tests`, and
  `evals`. Whitespace checks passed.
- All 75 legacy cases validated. The five-trial offline CLI completed with both
  regression gates enabled; the saved report's source and data hashes match
  the final implementation. CI YAML parsed and retains evidence on failed gates.
- The CI workflow has not been run remotely. No frontend source changed in this
  phase. No browser/UI, live provider, or real model call was used.
