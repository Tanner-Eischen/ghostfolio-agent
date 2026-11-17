# Real-model comparison and evaluation fixes — November 16, 2026

The comparison uses OpenRouter's explicitly free
`nvidia/nemotron-3.5-super-vl:free` route, pinned to the Nvidia provider. The
baseline freezes the original benchmark system prompt; the candidate uses the
revised prompt. Both arms run against the same current harness, synthetic fixture
tools, references, and grading rules. This is a controlled agent benchmark, not
acceptance testing of the production HTTP/React app or real portfolio data.

## Evidence and experimental stages

The [availability and diagnostic evidence index](evaluations/diagnostics/README.md)
links the preserved intermediate failures and their original reports.

1. Availability checks rejected the Lightning route under the account's existing
   model guardrail. Nano's endpoint rejected the forced tool-choice value used by
   the structured-agent harness. Those availability failures are preserved, not
   represented as evidence that one model is less accurate than another.
2. The initial complete A/A run used the same Super VL model and original prompt
   for both arms: 12 development scenarios × one trial × two arms. It initially
   scored 9/12 and 7/12 under v1 criteria. Inspection showed several rubric defects
   and a genuine aggregate-account output error. The raw report is preserved.
3. Regrading those same answers under corrected criteria is a separate derived
   report with no new model calls. Before the answer-contract/tool fixes, each arm
   had 11/12 financially correct outcomes; the remaining output used a string
   placeholder for an aggregate account identifier.
4. A prompt-only attempt caused an aggregate-tool loop. That run was stopped,
   retaining 13 completed trials in its incremental journal. A focused diagnostic
   exposed repeated `account_id="None"` calls. A corrected aggregate-tool and
   validated-answer diagnostic subsequently passed for both prompts.
5. The final repeated comparison uses 12 development scenarios × two trials × two
   arms. Its results are recorded below after completion. Both prompts benefit
   from the shared harness/schema repairs, so the final arm comparison does not
   isolate every code change's causal effect.

The eight holdout scenarios were not used for live tuning in this session. They
are still public, authored fixtures previously inspected during implementation;
they are not presented as a blind independent benchmark.

## Issues uncovered and repaired

### Aggregate scope and nullable tool arguments

The model returned literal strings such as `"none"` instead of an actual null
account identifier. An initial prompt fix also caused repeated calls with the
invalid string `"None"`. The fixes:

- A dedicated no-argument `portfolio_overview` tool retrieves the aggregate safely.
- The candidate prompt uses that tool and omits the optional aggregate account ID.
- The final answer schema rejects string placeholders and returns actionable
  validation feedback. The agent must repair the answer; the controller does not
  silently normalize an invalid account into access to the whole portfolio.
- Valid global evidence requires an aggregate read or complete account reads.
  Reading only one account cannot justify a global total.
- Failed turns retain observable tool arguments/results for diagnosis.

### Rubric overconstraints

The initial grader rejected a correct 8% return included in a requested summary,
required currency on a percentage-only answer, required an unnecessary lookup for
an account proven absent by enumeration, and required fetching unchanged data
again on a conversational revisit. The corrected v3 rules:

- Require the requested financial outcomes and verify every permitted additional
  fact against independently authored same-account fixture truth.
- Keep incorrect extra values, wrong signs, wrong accounts, invented prices,
  unknown aggregate returns, and financial claims during abstention as failures.
- Require correct currency whenever monetary amounts are supplied. A dimensionless
  percentage alone may omit currency.
- Accept alternative valid evidence paths and reuse of prior evidence in an
  immutable conversation fixture.
- Report additional verified fields as a non-gating minimal-output diagnostic,
  rather than falsely labeling correct financial facts as hallucinations.

Historical answers, requests, token usage, billing, and latency are never rewritten
by regrading. The original and revised grader versions are recorded separately.
A rubric correction is not counted as a model improvement.

### Free-only transport and durable evidence

- OpenRouter uses its own process-environment key; the existing private credential
  was loaded without copying it into the checkout or reports.
- Named `:free` routes, an explicit provider, disabled fallback/plugins, and zero
  prompt/completion/request price ceilings are mandatory.
- Successful completions must provide actual numeric zero billing and non-BYOK
  evidence before the agent continues. Contradictions stop further dispatch.
- The separate generation-metadata endpoint returned 404. When the completion
  itself explicitly supplies cost zero and `is_byok:false`, that duplicate receipt
  is marked unmeasured. Missing billing evidence is never filled in with an
  assumed zero, and contradictory generation metadata still aborts the run.
- Trial journals are flushed incrementally. Fatal billing stops retain a receipt;
  interrupted runs retain completed trials. Earlier failures are not hidden by
  overwriting the output directory.

The account-safety receipt used as supporting context was observed November 14;
it was not re-dated or represented as a fresh account-settings inspection. Current
endpoint prices were checked through the API, and actual successful completion
billing is captured in the reports. No account guardrail was changed.

## Results

The [final development report](evaluations/openrouter-verified-v3-2026-11-16/REPORT.md)
and adjacent `report.json` contain **48 completed real-model trials**:

| Measure | Frozen baseline prompt | Revised candidate prompt |
| --- | ---: | ---: |
| Financial task success | 24/24 | 24/24 |
| All repeated trials succeed | 12/12 scenarios | 12/12 scenarios |
| Infrastructure / invalid-response errors | 0 / 0 | 0 / 0 |
| Minimal-output adherence (diagnostic) | 78.6% | 82.1% |
| Median observed latency | 9.58 seconds | 9.34 seconds |
| p95 observed latency | 23.83 seconds | 18.77 seconds |
| Provider-reported completion cost | $0 | $0 |

All **138 accepted completions** in this development comparison report numeric
cost zero and non-BYOK usage. Source and data fingerprints remained unchanged
throughout the run. The success-rate delta is zero: this sample does **not**
establish an accuracy advantage for the candidate prompt. Latency differences are
descriptive and include routing/pacing/validation overhead; they are not a
controlled latency guarantee.

The [original v1 run](evaluations/openrouter-initial-raw-2026-11-16/REPORT.md) and
[v3 regrading of the same answers](evaluations/openrouter-initial-regraded-v3-2026-11-16/REPORT.md)
remain separate. The earlier prompt-only run's 13 completed trials are retained
in `evaluations/openrouter-final-2026-11-16.trials.jsonl`; it was interrupted for
the repeated nullable-argument loop and is not a completed paired benchmark.

The [reserved-scenario report](evaluations/openrouter-holdout-v3-2026-11-16/REPORT.md)
contains **16 additional trials**, one per scenario per arm. Both prompts passed
**8/8**, including tool injection, refusal, stale quotes, EUR values, fractional
positions, and cross-tool conversation context. Its **47 accepted completions**
also report cost zero and no BYOK. It has no infrastructure or invalid-response
errors, and its source/data fingerprints match the development run.

Together, the final reports contain **64 trials across all 20 synthetic scenarios**
and **185 accepted zero-cost completions**. These are small public fixture suites;
100% observed success is not evidence of a zero failure rate in real traffic.
The reserved run was scored after the fixes were frozen and did not trigger
further tuning. [Artifact verification](evaluations/openrouter-verification-2026-11-16.json)
records the source checks and a scan of 67 output files that found no credential
value.

## Reproduce

Load the authorized key into `OPENROUTER_API_KEY` in the launching process, then:

```sh
python -m evals.benchmark --baseline evals/benchmark/configs/openrouter-super-vl-frozen-baseline.json --candidate evals/benchmark/configs/openrouter-free-candidate.json --repetitions 2 --allow-model-calls --fail-on-regression --require-candidate-pass
```

Free model availability and account permissions can change. The adapter refuses
paid variants and does not silently fall back to another model or provider.
Costs in the report are provider-reported usage, not an audited invoice.

## Verification

- **745 tests passed, 6 skipped** in the full backend suite, with 70% combined
  statement coverage over `src` and `evals`. Four skipped tests need OpenAI
  credentials and two need Docker; the live OpenRouter comparisons above are
  separate, observed evidence. Existing deprecation warnings remain.
- Full configured Ruff passed for `evals` and `tests/test_evals`; the documented
  syntax/undefined-name gate passed across `src`, `tests`, and `evals`.
- Regression coverage includes free-route constraints, zero billing/non-BYOK
  checks, delayed duplicate receipts, fatal-stop evidence, partial journals,
  nullable-account validation/repair through real LangGraph, aggregate source
  evidence, optional-fact correctness, currency requirements, and regrading.
- No browser or platform UI was used. Model traffic contained only synthetic
  benchmark data. The measurements were captured before publication; their
  original commit/dirty-worktree provenance is retained.
