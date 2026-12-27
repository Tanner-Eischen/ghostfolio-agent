# RC4 model comparison

On 16 held-out questions per model, **28 of 48 final attempts** met the automatic key. The corresponding drafts matched on 29 of 48. The key flagged seven drafts and one final answer for unsupported or extra claims. It marked 19 final answers incomplete. All 48 attempts completed. These totals include every scheduled attempt.

[Explore the recorded answers](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html#models) · [Aggregate scores](summary.json) · [Raw synthetic records and manifests](records.zip) · [Original evaluated code](https://github.com/Tanner-Eischen/ghostfolio-agent/tree/23e32a041b7cf7358ce6789acf1b311ede0e318b)

## What changed

A recorded RC3 follow-up about MSFT exposed a distinction the earlier headline score hid. The model said one share. The app read the portfolio and displayed three. The new benchmark saves the proposed answer separately, checks that history matches what the user saw, and records actual model, tool and verification timings.

The control run exposed another distinction. Given a request for a total portfolio value, Qwen4 sent the text `null` for an optional account. The old response asked for an account. The RC4 download now performs one independent unfiltered read for an explicit, unambiguous first-turn whole-portfolio total or ownership quantity after that specific invalid argument. An explicitly missing selection still requires clarification. A model that simply invents a portfolio total without calling a tool gets no credit for the number.

On the live retest Qwen4 again supplied the string `null` on the total request. This time the second lookup took no account argument and returned USD 30,000. All three retest attempts on the truly unspecified account asked for clarification without accessing holdings. The Llama total response still lacked evidence, so the app withheld the number.

The two original panels use the same frozen application. The last table uses the patched RC4 download and only the three scope controls. **There is no second held-out score for the patch.** The earlier [238/240 RC3 result](../rc3-live/REPORT.md) used a different model mix, task set, scoring rules and repetition schedule. Comparing percentages across those studies would be misleading.

## How to read the tables

Each pass column gives matches out of the attempts in that row. A question starts a fresh session. The baseline is an independent cloud request with no tool access or account data. The other three views reuse a single production chat request.

1. **Draft** scores what the model proposed with tools available. Unresolved account questions deliberately exclude tools and previous balances. A model may skip calling a tool. A typed submission is reduced to its proposed facts.
2. **Gate** keeps only drafts accepted at the first check. Rejected drafts are withheld. This measures selection on recorded proposals. It does not simulate an independently deployed pipeline.
3. **Final** scores the visible text after server formatting, gap labels and any correction. A pass also requires a successful final verification and a matching saved answer and decision. An appropriate abstention can pass. A generic refusal does not earn credit for a missing price without naming the asset.

The independent key evaluates the requested numbers, signs, periods, symbols and units. It classifies some extra numbers, including list numbering, as unsupported. This flag is a reason to inspect the response, not a human-confirmed hallucination count. Missing facts or unrecognized phrasing can count as incomplete. A correct-looking sentence about unavailable data can receive semantic credit even when the model skipped a lookup. Inspect the separate tool receipts when assessing tool use. The key does not grade every qualitative statement.

For instance, in the held-out `named` case Qwen3 returned the correct USD 106.25 brokerage balance and added the five AAPL shares, which were also in the account. The request asked for the balance alone. The frozen key flags this for an extra number. The original grade remains in every table. The two MSFT share-count cases use identical questions and different records so a constant answer cannot pass both.

## Held-out questions on the original build

| Model | Attempts | Alone | Draft | Gate | Final | Final flags | Incomplete | Errors | p50 / p95 (s) | App tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| Qwen4-35B-A3B | 16 | 3 | 13 | 11 | 14 | 0 | 2 | 0 | 6.54 / 19.17 | 81,093 |
| Llama-3.2-3B-Instruct | 16 | 2 | 2 | 0 | 2 | 0 | 14 | 0 | 9.34 / 18.73 | 10,210 |
| Qwen3-8B | 16 | 0 | 14 | 10 | 12 | 1 | 3 | 0 | 19.38 / 64.06 | 79,492 |

Of 48 paired attempts, 3 moved from a non-passing proposal to a passing final answer and 4 moved in the opposite direction. 48 matched the saved history. The app marked 7 submissions as structured. The model and baseline together returned 124 confirmed completions and 175,598 reported tokens. Every call record included token counts.

| Model | Cases without final credit and automatic grade |
| --- | --- |
| Qwen4-35B-A3B | flat (incomplete), no-clock (incomplete) |
| Llama-3.2-3B-Instruct | pence (incomplete), flat (incomplete), named (incomplete), split (incomplete), other-size (incomplete), signed (incomplete), positive (incomplete), ahead (incomplete), no-clock (incomplete), offline (incomplete), pair-first (incomplete), pair-last (incomplete), note (incomplete), anchor (incomplete) |
| Qwen3-8B | flat (incomplete), named (unsupported), split (incomplete), other-size (incomplete) |

## Known controls on the original build

| Model | Attempts | Alone | Draft | Gate | Final | Final flags | Incomplete | Errors | p50 / p95 (s) | App tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| Qwen4-35B-A3B | 6 | 2 | 4 | 3 | 4 | 0 | 2 | 0 | 8.93 / 17.73 | 28,727 |
| Llama-3.2-3B-Instruct | 6 | 1 | 2 | 1 | 3 | 0 | 3 | 0 | 10.02 / 11.75 | 3,863 |
| Qwen3-8B | 6 | 0 | 4 | 3 | 4 | 0 | 0 | 2 | 52.34 / 90.11 | 22,804 |

Of 18 paired attempts, 1 moved from a non-passing proposal to a passing final answer and 0 moved in the opposite direction. 16 matched the saved history. The app marked one submission as structured. The model and baseline together returned 44 confirmed completions and 57,001 reported tokens. 2 call records lacked token counts, including any failures before completion.

| Model | Cases without final credit and automatic grade |
| --- | --- |
| Qwen4-35B-A3B | total (incomplete), shares (incomplete) |
| Llama-3.2-3B-Instruct | partial (incomplete), total (incomplete), untrusted (incomplete) |
| Qwen3-8B | old-quote (error), shares (error) |

## Scope controls after the fix

| Model | Attempts | Alone | Draft | Gate | Final | Final flags | Incomplete | Errors | p50 / p95 (s) | App tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| Qwen4-35B-A3B | 3 | 1 | 1 | 0 | 3 | 0 | 0 | 0 | 7.77 / 13.52 | 11,833 |
| Llama-3.2-3B-Instruct | 3 | 1 | 1 | 0 | 2 | 0 | 1 | 0 | 9.81 / 12.03 | 1,902 |
| Qwen3-8B | 3 | 0 | 2 | 1 | 2 | 0 | 1 | 0 | 19.89 / 19.95 | 11,965 |

Of 9 paired attempts, 3 moved from a non-passing proposal to a passing final answer and 0 moved in the opposite direction. 9 matched the saved history. The app marked 0 submissions as structured. The model and baseline together returned 22 confirmed completions and 26,518 reported tokens. Every call record included token counts.

| Model | Cases without final credit and automatic grade |
| --- | --- |
| Qwen4-35B-A3B | None |
| Llama-3.2-3B-Instruct | total (incomplete) |
| Qwen3-8B | shares (incomplete) |

The same three scope controls scored 5/9 before the fix and 7/9 on the retest. One of the original nine attempts timed out. All nine retest requests completed, so service availability also affected this comparison.

## What the aggregate hides

Qwen4 matched 14 of 16 final answers, Qwen3 matched 12 and Llama matched two. Qwen4 and Qwen3 each returned 14 first-call tool selections. Llama returned none through this provider and adapter, so its two final passes are both clarifications. These results characterize this configuration. They cannot establish that every deployment of the same model behaves this way.

The final check reduced the number of flags and cost a net one answer against this strict key. Three proposals gained credit and four lost it. Two losses came from Qwen3 putting MSFT on its own line above the correct share count. The text verifier failed to pair the symbol and quantity. Both Qwen models also lost credit on the zero-value portfolio. The original evidence and error decisions remain visible in the lab. Priorities for a new independent release test are correctly binding multiline quantities, distinguishing zero holdings from unavailable totals and checking that a provider actually emits native tool calls before enabling personal chat.

## Protocol and limitations

- **Provider.** Public AI Horde, anonymous access, USD 0 in inference charges. Each run requested a fixed model ID with temperature zero and a 512-token output cap. The records include model IDs, attempt time, response status, retries, finish reason, reported tokens and prompt hashes where available. The worker pool and model builds can change. No paid fallback was used.
- **Data.** All portfolios, prices, provider failures and account identifiers are fictional. Native tools run against in-process provider fixtures. The production chat route, model tool selection, verification and session readback run inside the worker. No personal account or credential is used in the benchmark. Never repurpose this public adapter for private portfolios.
- **Human review.** The project owner approved three reference behaviors before the scored run. Ask which account is intended when none is selected. Withhold a quote that is 25 hours old. Return the fresh $400 MSFT quote and identify LOST as unavailable. Those three examples are controls. This was not a human review of the generated replies or held-out set.
- **Selection.** A pilot used the six known controls to check model access. It is excluded from scored tables. The 16 new scenarios were set aside before scoring and include a counterfactual pair with an identical question and different holdings, wrong-clock and unavailable quotes, a provider note and a misleading user-supplied price. The cases are public after this study. Treat them as regression cases for future changes and create new unseen cases for further claims.
- **Measurement.** Reported time covers the complete app attempt in the worker, including provider queues, retries and session readback when available. Median and nearest-rank p95 include failed attempts. App token totals exclude the independent baseline. Missing usage is excluded from sums, never estimated as paid use. Times for intermediate views share the same execution. The independent baseline changes both information access and the prompt. These comparisons cannot isolate the causal effect of a prompt or identify a universally best model.
- **Scale.** One attempt per question and model is a small diagnostic sample. Three answers to one portfolio question are correlated. The free workers can have different quantization, context limits and load. The [local load probe](load.json) verified and restored 40 of 40 conversations at concurrency 4 with a scripted model. Its 1634.67 ms p95 measures local ASGI requests only. See [operations](../../OPERATIONS.md) for deployment limits.

## Reproduction

With the development dependencies installed, regrade the published evidence without network access.

```sh
python -m pytest tests/test_evals/test_model_panel.py -q
python scripts/build_lab.py --check
```

To collect new public calls, use the original evaluated revision for the first two panels and the release revision for the recheck. Use a new directory for each campaign. Only use the checked-in fictional cases. Scores can vary.

```sh
python -m evals.compare_models --panel controls --output evals/results/study/controls --allow-public-synthetic
python -m evals.compare_models --panel heldout --output evals/results/study/heldout --allow-public-synthetic
python -m evals.compare_models --panel recheck --output evals/results/study/recheck --allow-public-synthetic
python -m evals.publish_comparison evals/results/study --dest evals/results/regraded
```

The manifests fingerprint the source and fixed scoring rules. The original Python source fingerprint is `ea92f4cb99c9ff95309182c1c26368fc6a8068ef5dc05e0f9fa787964a5cac40`. The release fingerprint is `f09cb2fbd60f83bafa0f51316d6e62e524904fff0f1af372678bea6ee3a689e8`. The archive SHA-256 is `ff66696ff4cd7839eee19583cdf66e314868d1ac33035f1b8de4f271224f2da1`.
