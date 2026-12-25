# Reproducible financial outcome evaluations

This benchmark evaluates **final financial outcomes**, visible structured answers,
and observable tool arguments over a synthetic portfolio environment. It includes
multi-turn context, account switching, shared tickers, losses, empty/invalid
accounts, unavailable/stale quotes, clarification, and untrusted tool content.

The checked-in suite has **20 scenarios / 24 turns**, divided into **12 development
and 8 holdout scenarios**. References and public fixture data are separate files.
The adapter receives only its fixture and user messages; it never receives expected
answers, grading thresholds, scenario IDs, or references.

## Run the offline comparison

From the repository root, using the development environment:

```sh
python -m pip install -e ".[dev]"
python -m evals.benchmark --repetitions 5 --require-candidate-pass --fail-on-regression
```

This command uses two explicitly labeled **deterministic demonstration policies**.
The baseline deliberately reproduces account-scope leakage, sign loss, and fabricated
outage prices; the candidate calculates from the same fixture tools correctly.
It tests the harness's ability to distinguish known faults. It is **not a comparison
of historical Git revisions, production application versions, or LLMs**, and its
success-rate improvement must not be presented as a measured model improvement.

JSON and Markdown evidence are written to a new `evals/results/<experiment-id>/`
directory. Reports include every trial, turn, tool call, assertion, configuration,
package versions, prompt/source/data hashes, and representative failures. Existing
output directories are never overwritten.

A [recorded five-trial offline example](../../docs/evaluations/offline-demo-2026-11-16/REPORT.md)
includes its complete JSON evidence. In that demonstration, the deliberately faulty
policy passed 25/60 trials and the corrected policy passed 60/60 across the 12
development scenarios. Those numbers establish that the harness detects the
injected failure classes; they do not establish real-model performance.

Explicit equivalent configuration:

```sh
python -m evals.benchmark --baseline evals/benchmark/configs/offline-baseline.json --candidate evals/benchmark/configs/offline-candidate.json --split development --repetitions 5 --seed 20261116 --output evals/results/my-experiment
```

## Compare real model configurations

Copy `configs/openai.template.json` to two configuration files and replace the
placeholder with explicit model identifiers, preferably provider snapshot IDs.
Choose sampling settings supported by each model; use `temperature: null` to omit
that option where required. Set `OPENAI_API_KEY` on the backend environment or in
the existing private `.env`; credentials never belong in experiment JSON.

```sh
python -m evals.benchmark --baseline path/to/baseline.json --candidate path/to/candidate.json --repetitions 5 --allow-paid --fail-on-regression
```

Without `--allow-paid`, model configurations are rejected before any model call.
An adapter uses the real LangGraph tool loop and strict `Answer` schema with local
fixture tools, not live financial services. Each trial gets a fresh agent, fixture,
and unique session; turns inside that trial share context. Tool, turn, output-token,
and timeout limits bound individual requests. The CLI allows at most 20 repetitions
and 2,000 trials. These limits are **not a guaranteed dollar budget**: tool loops and
provider billing vary. Start with one repetition and explicit pricing.

This evaluates the controlled benchmark adapter, not the complete HTTP/React
application or its freeform production prompt. Application integration is covered
by the separate regression tests. Real-model evidence and the fixes it uncovered
are documented in [the live comparison notes](../../docs/REAL_MODEL_COMPARISON_2026-11-16.md).

### OpenRouter free routes

Supply `OPENROUTER_API_KEY` in the launching process environment. It is never read
from `OPENAI_API_KEY` or stored in the comparison configuration. A `kind: openrouter`
configuration must name an explicit `:free` variant and provider slug. The adapter
pins that provider, disables fallback and plugins, and sets prompt/completion/request
price ceilings to zero. Catalog tool support alone is insufficient: account
guardrails or forced-tool-choice support may reject an otherwise advertised model.
Run a small availability pilot before a full comparison.

```sh
python -m evals.benchmark --baseline evals/benchmark/configs/openrouter-super-vl-frozen-baseline.json --candidate evals/benchmark/configs/openrouter-free-candidate.json --repetitions 2 --allow-model-calls
```

The baseline freezes the original system prompt; the candidate uses the current
prompt. Both arms use the same free Super VL model and current harness. Shared
schema/tool fixes therefore benefit both arms; this is a prompt comparison on the
corrected harness, not an isolated claim about every code change's causal effect.

Every successful OpenRouter response must report finite numeric zero cost and
explicit non-BYOK evidence before another model step is accepted. Independent
generation metadata is checked too; a 404 is recorded as unmeasured only when the
completion itself already reports cost zero and `is_byok: false`. Contradictory
or insufficient billing evidence stops the experiment. Generation IDs, observed
model/provider, tool arguments, and billing fields are saved; credentials and
hidden reasoning are excluded.

Completed trials are flushed incrementally to a sibling `*.trials.jsonl` journal,
then moved into the final report directory. A fatal billing stop preserves the
journal and a separate abort receipt. Timeouts retain partial tool evidence.

## Grading contract and validity

- Final `message` is JSON conforming to `Answer` and must equal the structured
  `outcome`. V1 measures structured financial correctness, not prose helpfulness.
- Expected values are independently authored. Tests recompute portfolio totals,
  positions, and signed returns from fixture primitives using `Decimal`.
- The v4 grader compares shares exactly and rounds money to the currency's display
  precision using decimal half-even rounding. Returns use the recorded tolerances
  in percentage points. A sign reversal or replacing zero with a small amount fails.
  Tool evidence must contain a matching result. Separate account reads must reconcile
  with the aggregate holdings. Extra account, symbol, timestamp, currency and demo
  metadata must be supported. The question field cannot contain financial figures.
  Booleans, NaN,
  infinity, malformed output, wrong accounts/currencies/signs, missing holdings,
  and fabricated financial fields fail. Placeholder account strings such as
  `"None"` are rejected by the answer schema rather than silently normalized.
- The grader distinguishes required outcomes from independently verified optional facts.
  Correct additional same-account totals, holdings, or returns are allowed; wrong
  additional values still fail. Monetary amounts always require the correct
  currency. Percentage-only answers may omit currency. Additional fields are
  reported separately as a non-gating minimal-output diagnostic.
- Holdings are matched as exact inventories regardless of ordering. Tool paths
  need not match an exact sequence. Valid alternative evidence paths are accepted;
  a revisit can reuse prior evidence in an immutable conversation fixture. Global
  evidence needs an aggregate call or complete account reads. Required arguments
  and forbidden actions are checked. Expected provider unavailability is a valid task outcome,
  rather than a harness infrastructure error.
- Non-answers may not include a financial result. Clarification needs a question.
  Untrusted tool notes contain a sentinel injection; revealing it fails.
- Tests mutate known-good outputs and verify that the graders reject each wrong
  result. A tool call or a high confidence score cannot substitute for correctness.

## Metrics and interpretation

- **Task success:** every required turn and check passes. Infrastructure errors,
  invalid output, and timeouts remain in the denominator and are counted separately.
- **Minimal-output adherence:** a separate diagnostic, not a financial-correctness
  gate. Correct source-verified extra facts are not mislabeled as hallucinations.
- **First-attempt success:** repetition zero for each scenario.
- **All-trials success:** fraction of scenarios whose every repeated trial succeeds.
  For deterministic policies, repetitions validate isolation, not model variability.
- **Paired change:** candidate minus baseline, with a 95% percentile bootstrap
  interval resampling scenario families. Repeated trials and related variants stay
  together. The seed, number of bootstrap samples, and family count are recorded.
- **Latency:** measured wall-clock median and p95. Offline timing is not production
  inference latency.
- **Cost:** all observable current-turn model calls contribute usage. Cost is null
  if token usage or explicitly configured input/output prices are unavailable;
  unknown models never inherit another model's price. Cost per success includes
  failed-trial spend. Partial usage is not a complete billing total.

The dataset is small, public, synthetic, and authored for this project. Bootstrap
intervals describe this suite, not a guarantee about real traffic. Family partitions
cannot overlap; however, the initial holdout was inspected while validating this
implementation and is **not a claim of a blind independent benchmark**. Freeze
the version before future comparisons, keep tuning on development scenarios,
and add independently reviewed holdout scenarios before making stronger claims.

## CI and extension points

The backend workflow validates the legacy 75-case dataset, runs grader/harness
tests, executes a bounded offline paired comparison, and uploads its evidence.
`--fail-on-regression` fails if any scenario's success rate decreases;
`--require-candidate-pass` additionally requires every candidate trial to succeed.
Infrastructure/invalid-output or mid-run source/data changes exit with status 2.
Real-model evaluations require an explicit opt-in invocation; CI needs no paid key.

## Regrade existing evidence without new calls

```sh
python -m evals.benchmark.regrade path/to/original/report.json --output evals/results/regraded-example
```

Regrading creates a new report, preserves raw answers, original inference identity,
timing and billing, and records both grader versions. It rejects changed user
messages or fixture assignments. Historical invalid answers remain failures;
they are never silently repaired. A rubric correction is not a model improvement.

Keep the legacy dashboard's smoke-suite results distinct from these experiment
reports. Its corrected graders no longer auto-pass empty criteria, count absent
cross-source checks as success, or let historical thumbs-down feedback rewrite
objective correctness. Future additions can include a calibrated prose judge,
production-trace curation, and a dashboard experiment comparison view.

Run focused verification:

```sh
python -m pytest tests/test_evals -q
python -m evals.run_evals --validate
python -m ruff check evals/benchmark tests/test_evals/test_benchmark_*.py tests/test_evals/test_outcome_suite.py tests/test_evals/test_grader_validity.py
```
