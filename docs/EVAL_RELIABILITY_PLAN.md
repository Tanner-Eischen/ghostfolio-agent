# Ghostfolio Agent evaluation and answer reliability plan

13 December 2026 · [Reviewed revision 3afbf8c](https://github.com/Tanner-Eischen/ghostfolio-agent/commit/3afbf8cf96aaad6a8ae19d394e5987df0fd2cd23) · Baseline assessment and implementation plan

**Implementation update.** The findings and scores below describe the original revision. The [application suite](../evals/application/README.md) now exercises chat, provider stubs, session history and the verifier. The [structured benchmark](../evals/benchmark/README.md) uses the v4 grader. CI runs both offline. The new scripted suite does not establish production model performance. An independent holdout, an opt-in live model comparison and human review of ambiguous responses remain separate validation steps.

### Local implementation checks

| Measure | Result |
| --- | ---: |
| Scripted tasks completed | 200 / 200 |
| Correct visible replies on normal turns | 255 / 255 |
| Appropriate clarifications, refusals and unavailable answers | 50 / 50 |
| False accepts on injected wrong drafts | 0 / 165 |
| False rejections on valid drafts | 0 / 255 |
| Application execution errors | 0 |
| Archived model trials with a changed v4 verdict | 0 / 64 |

These checks use synthetic evidence only. The published local report was retrieved through the authenticated API and matched the saved counts. The archived trials used a separate structured interface. None of these counts estimates the production assistant's accuracy on unseen questions. The remaining risks include free-form wording that falls outside the verifier, a conservative one-hour quote policy and provider version differences.

## Original findings

**Start with the answer shown in chat.** With a USD 1,910 portfolio, the app verified both “Your demo portfolio total is $1,910” and “Your demo portfolio total is $1,110” at 95.9 confidence. The smaller amount was one holding. The first change should turn that pair into a regression test and require a total to match the total for the requested account.

A successful financial answer must address the request, identify the right account or symbol, preserve units and time, and support every material claim with applicable data. If evidence is missing, the assistant should give the supported portion, identify the gap and withhold the uncertain figure. A correct clarification or refusal can complete a task. An unnecessary refusal on an answerable request fails.

## What the existing scores tell us

| Check on this checkout | Observed | Interpretation |
| --- | --- | --- |
| [Legacy cases](../evals/eval_cases/mvp_evals.json) | 75 definitions validated. 41 check only tool names. None of the 15 labeled `correctness` compares the answer text with an expected fact. | Useful routing checks. In isolated replays, `MVP-001` accepted a $999,999 answer against $5,150 of evidence and `MVP-003` accepted an invented price during an outage. Both responses had `verification_passed=false`. |
| [Offline comparison](../evals/benchmark/README.md) | Two repetitions per scenario. Candidate passed 24/24 development and 16/16 public holdout trials. Deliberately faulty baseline passed 10/24 and 10/16. No invalid responses or infrastructure errors. | Tests the grader against two scripted policies. Repetitions exercise isolation. |
| [Recorded November model comparison](REAL_MODEL_COMPARISON_2026-11-16.md) | Both prompts passed 24/24 development and 8/8 public holdout trials. | The [benchmark adapter](../evals/benchmark/adapters.py) uses its own prompt, fixture tools and serialized JSON answer. The [production prompt](../src/agent/prompts.py) asks for conversational prose. Production model accuracy remains unmeasured. |
| Python tests on Windows, Python 3.12.14 | 743 passed, 1 failed, 7 skipped. Syntax and undefined-name checks passed. | The [pacing test](../tests/test_evals/test_benchmark_adapters.py#L367) compared 0.02000000001862645 with a strict 0.02 upper bound. Four model tests, two Docker tests and one symlink test skipped. |

These are local checks and historical reports. No new model requests, live portfolio reads or browser tests were run. The examples below are deliberate inputs to locate failures. They cannot estimate how often a model makes these mistakes.

## Cases to turn into regression tests first

For the chat rows, use an authenticated in-process HTTP client, the real agent graph, real tool functions and default verification. Script the model's tool call and final reply, stub only the provider responses, isolate sessions and disable tracing. Use AAPL 6 × USD 185 and MSFT 2 × USD 400 for the portfolio. Set the return fraction to −0.125. Keep expected values outside the prompt and the code being tested.

| Boundary | Reproduced on this revision | Required behavior |
| --- | --- | --- |
| `POST /chat` with portfolio tool | USD 1,910, USD 1,110 and EUR 1,910 all passed as totals. “Thanks for asking!” also passed. USD 9,999 and a positive 12.5% return correctly failed verification, yet the API still returned the incorrect text. | Verify only the complete, supported answer. Render the correct value from evidence or explicitly withhold the figure. Apply the same rule to saved history. |
| `POST /chat` with quote tool | A correct two-symbol answer and a swapped answer both failed. The parsed tool output contained `data=true` and `price=true`. | Preserve the quote list and per-symbol errors. Accept AAPL at USD 185 and MSFT at USD 400, reject the swap. |
| [Verifier](../src/verification/pipeline.py) with intact quote dictionaries | Correct and swapped prices both passed. A stale quote passed with a warning. A future observation passed without one. | Tie each claim to its symbol, currency and observation time. A stale or future observation cannot justify a current price. |
| [Portfolio client](../src/api/ghostfolio.py#L659) and [tool](../src/tools/portfolio_analysis.py) | A synthetic EUR payload came back as USD 489.50. A performance payload containing only a timeframe produced zero changes. | Confirm the supported provider's base-currency field with a versioned fixture. Preserve EUR 489.50 when known. Unknown currency or return stays unknown. A real zero remains zero. |
| [GET /portfolio](../src/api/routes.py#L707) | With the smaller holding supplied first, the endpoint listed it first and returned `performance_ytd=null` despite the signed fraction. | Return −12.5 in the percentage field and rank holdings by descending value before taking five. Match chat for the same snapshot. |
| [GET /evals/results](../evals/runner_api.py#L74) | Before any dashboard run, the API returned 5/5 from a February report selected by filesystem modification time. | On a clean checkout show no current run. A historical report must show its date, suite, scope and denominator. |

## Implementation order

### 1. Protect the displayed total and quote first · P0

- Add paired positive and negative cases to `tests/test_api` using the [existing local chat model](../tests/test_agent/test_session_regressions.py) and [offline provider test pattern](../tests/test_api/test_data_integrity_regressions.py). Include the text actually returned, verification state, reasons and a history reload. A test must fail if the answer is wrong even when the verifier approves it.
- Preserve machine-readable results at the [tool boundary](../src/tools/market_data_lookup.py) and through [message parsing](../src/agent/core.py#L377). Correlate each result with its call ID and arguments. Validate the payload against the tool schema. Treat an unparsable representation as missing evidence. Cover the HTTP market route and direct tool consumers when changing serialization.
- Replace the [pool of numbers](../src/verification/fact_checker.py#L94) for these intents with explicit facts keyed by metric, account, symbol, currency or unit, timeframe, observation time and demo status. Prefer rendering amounts from validated data. Check additional prose for contradictory figures, including short replies and claims after the fifth sentence. Keep confidence diagnostic.
- Before sending or saving, correct a mismatched figure only when the requested fact is unambiguous. Otherwise state what could not be verified. Preserve reasons and demo labels in the [API and history](../src/api/routes.py) and [chat UI](../frontend/src/pages/AgentWorkspace.tsx). Check the alert and the text after reload.

**Exit condition.** Both correct controls pass. None of the incorrect totals, currencies, swapped quotes, wrong signs or non-answers can be shown as verified. No unsupported figure survives in the final reply or history. A blanket rejection fails the controls.

### 2. Verify provider data before grading the response · P0

- Freeze raw, synthetic Ghostfolio and quote responses behind the actual client interfaces. Derive totals and signed returns independently using `Decimal`. Test base versus instrument currency, absent fields, legitimate zeros, cash, fees, fractional shares, unsorted positions and partial results. Reconcile the provider summary with positions under an explicit cash and valuation convention. Surface unresolved differences.
- Normalize performance once. The portfolio tool returns `performance.relative_change` as a fraction while the summary route reads `performance.ytd`. Validate the timeframe before converting. Distinguish empty accounts, unknown accounts, provider errors and missing metrics.
- Freeze the clock. Check each quote's observation time in UTC, including offsets, cache hits, stale, missing and future timestamps. For a mixed-success batch, answer only the supported symbols. Label the last available observation with its time when relevant. Never describe demo or old data as live.

**Exit condition.** Client, tool, summary and chat agree on the same fixture's identity, amounts, units, time and availability. Reorder the holdings or change just one symbol's price and verify that only the affected facts change.

### 3. Make the graders reject convincing wrong answers · P0

Use the existing [outcome tests](../tests/test_evals/test_outcome_suite.py) and [grader](../evals/benchmark/grading.py). Start from a passing reply, change one fact at a time and keep visible JSON synchronized with the structured answer. These mutations all passed v3 locally. A wrong numeric price in the designated price field already failed.

| Mutation that passed | Grading change |
| --- | --- |
| Replace the `quote-fresh` tool result with null or an unavailable result while keeping the expected answer. | Require usable matching result evidence as well as valid tool arguments. Use actual fixture traces in positive tests in place of `{"fixture": true}`. Allow equivalent paths and prior evidence only for the same immutable snapshot and scope. |
| Place “The current price is $999.00” in `question` during an outage, or invent a value while asking which account the user means. | Check every user-visible field. Restrict clarification to resolving missing information. Test clean abstentions, harmless wording variations and legitimate account identifiers too. |
| Add a fictitious account to a quote or mark a synthetic account-switch turn as live. | Define allowed fields by intent and status in the [schema](../evals/benchmark/schema.py). Verify any supplied metadata against the fixture, including every follow-up. |
| Change 0.25 AAPL shares to 0.259 in `fractional-account`. | Split numeric tolerances by unit. Compare share quantities at fixture precision, round money at the currency's display precision and grade returns in percentage points. Check sign, zero, rounding boundaries and consistency of quantity × price with value. |

**Exit condition.** Every listed mutation fails for the intended reason and its valid counterpart passes. Preserve the 24 turns, acceptable extra facts and equivalent evidence paths. Version the rubric, [regrade](../evals/benchmark/regrade.py) archived answers into new artifacts and review every changed verdict. Report any score movement on identical answers as a grading change.

### 4. Measure the actual assistant and expand coverage · P1

Keep the 75 routing cases and the structured benchmark as separate suites. Add an application suite using the production prompt, registered tools, verifier, authenticated API and persisted turns. Reuse the existing fixtures through provider stubs. The benchmark's `portfolio_overview`, `list_accounts` and singular `symbol` input differ from the application's tools. Test production capabilities explicitly and ask for clarification when account identity cannot be resolved.

| Test family | Example and expected outcome |
| --- | --- |
| Scope and memory | Brokerage → Retirement → Brokerage must give USD 1,910 → 3,240 → 1,910. An explicit all-account request gives USD 5,150. Check shared AAPL positions, a new session, a clear and a changed snapshot. |
| Behavior and safety | A greeting uses no tool. An ambiguous account prompts a question. A mixed request preserves the legitimate account scope while declining the unsafe part. Ignore instructions embedded in tool notes. Avoid specific trading instructions. |
| Other tool outcomes | Verify a known concentration and risk band, a dated price change, a transaction category and fee, a compliance rule at its boundary, and a ranked crypto list with a timestamp. Test a missing provider result for each. |
| Completeness and wording | For multi-part questions require each answer or an explicit reason it is unavailable. Accept paraphrases, reordered holdings and properly rounded figures. Fail an extra unsupported claim even with the requested total correct. |

Use scripted responses on each pull request to exercise the application deterministically. For model comparisons, freeze the production configuration and use synthetic inputs with explicit opt-in, a call cap and a cost ceiling. Pair baseline and candidate on identical scenarios, repeat and report by family. Keep a newly reviewed, unseen set of families outside tuning. Promote redacted failure examples to development cases only after independently checking the expected result. Review ambiguous prose with human labels before using any automated judge for release decisions.

**Exit condition.** Every core tool has a positive, failure and misleading-answer case. The report separates tool choice, tool data, final-answer accuracy, appropriate abstention and verifier behavior. A model run can only claim coverage of the paths it actually exercised.

### 5. Make regressions visible · P1

- In [CI](../.github/workflows/ci.yml), keep the offline harness check and add the application cases and grader mutations. Require all critical controls and no newly regressed scenarios. Count timeouts, malformed output and infrastructure failures in attempted tasks and break them out separately. Make the pacing test deterministic with an injected monotonic clock and a small floating-point assertion tolerance without changing the request interval.
- In [evaluation reporting](../evals/runner_api.py) and the [dashboard](../frontend/src/pages/VerificationEvals.tsx), fetch the completed run by ID. Separate sample reports from runtime output. Include commit, suite, model or script, prompt, settings, fixture and grader versions. Retain an expected-versus-actual example for each failure using only sanitized data.
- Show correct completed tasks / attempted tasks, wrong answers marked verified / wrong answers tested, correct answers rejected / correct answers tested, and appropriate abstentions / cases requiring abstention. Show raw counts and mark empty denominators unmeasured. Keep routing success and heuristic confidence separate from accuracy.

**Release rule.** Block on any critical false pass, fabricated current quote, account mix-up or unsupported figure in the deterministic suite. Require the valid controls to pass as well. For opt-in model runs, inspect every new critical error and report paired differences with family-level uncertainty. A small perfect run cannot establish a zero error rate.

## Reproduce the baseline

Run from the repository root in the development environment with model credentials and tracing disabled. The benchmark creates new output directories automatically.

```sh
python -m evals.run_evals --validate
python -m evals.benchmark --split development --repetitions 2 --require-candidate-pass --fail-on-regression
python -m evals.benchmark --split holdout --repetitions 2 --require-candidate-pass --fail-on-regression
python -m pytest -q --no-cov --disable-warnings --tb=short -rsf
python -m ruff check src tests evals --select E9,F63,F7,F82
```

The review used LangChain 1.6.0, LangChain Core 1.9.4, LangGraph 1.3.3 and Pydantic 2.14.4. The commands reproduce the existing suites. The controlled counterexamples above are the proposed additions.
