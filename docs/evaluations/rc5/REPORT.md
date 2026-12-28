# RC5 · The same 75 trials on three free models

The displayed answer matched the frozen key on **70/75 (93.3%)** in RC5 and **46/75 (61.3%)** in RC4. Comparing the same panel, prompt and model, 26 attempts gained credit and 2 lost it. The other 47 kept their previous outcome.

[Compare the recorded answers](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html#models) · [Download scores](summary.json) · [Download trial records](records.zip) · [RC4 report](../rc4/REPORT.md)

These are regression cases. The same three models each saw six controls, the 16 questions originally held out in RC4, then three repeated scope controls. That gives 75 paired trials on 22 distinct questions. The repeated controls remain in both totals. The RC4 scope retest ran on its patched build. All RC5 panels ran on one code snapshot.

## Where the numbers came from

The test used anonymous AI Horde workers and fictional portfolios. The production chat route, tools, verifier and session store ran locally. Each attempt made an independent model-only request plus an app request with up to five model calls. The two draft views and final answer reuse that app run. The provider returned 191 confirmed completions, with 190,374 tokens reported across both branches. Inference charges were **$0**. Token usage was unavailable for the interrupted completion. All errors stay in the denominator.

| Final outcomes | RC4 | RC5 |
| --- | ---: | ---: |
| Matched answer key and saved history | 46 | 70 |
| Incomplete or wording outside key | 26 | 1 |
| Flagged for wrong or extra claims | 1 | 3 |
| Errors | 2 | 1 |
| Saved answer and verification matched chat | 73 | 74 |

| Panel | Attempts | RC4 final | RC5 final | Gained | Lost |
| --- | ---: | ---: | ---: | ---: | ---: |
| Known controls | 18 | 11 | 16 | 6 | 1 |
| Original RC4 holdout | 48 | 28 | 46 | 19 | 1 |
| Repeated scope controls | 9 | 7 | 8 | 1 | 0 |

## Did a tool actually run?

A request counts as covered only when it has a matching tool and output for the right symbols, account and period. A recorded missing quote counts as a lookup because the provider explicitly reported the gap. Whether the reply described that gap correctly is graded separately. Each model faced 21 questions requiring a read and four requiring a clarification.

| Lookup coverage | RC4 | RC5 |
| --- | ---: | ---: |
| Model requested a financial tool | 42/63 | 42/63 |
| Correctly scoped result without an app retry | 36/63 | 40/63 |
| App made an independent read | 4/63 | 22/63 |
| Correctly scoped result from either path | 40/63 | 62/63 |
| Ambiguous scope, no read, history saved | 12/12 | 12/12 |

| Model | RC4 final | RC5 final | Model requests | App reads | Covered | Median / p95 | Reported app tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen4-35B-A3B | 21/25 | 24/25 | 21/21 | 1/21 | 21/21 | 13.33 / 37.81 s | 86,110 |
| Llama-3.2-3B-Instruct | 7/25 | 25/25 | 0/21 | 21/21 | 21/21 | 9.58 / 16.03 s | 15,967 |
| Qwen3-8B | 18/25 | 21/25 | 21/21 | 0/21 | 20/21 | 43.08 / 89.12 s | 81,069 |

The three models initiated a lookup in 42 of 63 applicable trials in each release. In RC5, 40 produced a correctly scoped result without app intervention. The app made 22 independent reads, including one after a model supplied invalid arguments. In the remaining interrupted trial, Qwen3 initiated the lookup but timed out on its next model call before the app returned the evidence and saved a reply.

A model request and an app read can occur on the same turn if the first arguments were rejected before provider access. They must not be added together. An app read uses the original question and typed tool output. It never executes a function written in the model’s prose. The SDK requests the specific tool on clear direct reads. The public gateway receives the narrowed tool list without forced tool choice. Its recorded model behavior is specific to this provider configuration. RC5 records tool origins directly. For RC4 the comparison infers origin from whether the read preceded the first verification. Submitting a result through `report_facts` is excluded from evidence-tool counts.

The original RC4 holdout improved from 28/48 to 46/48. On those 16 questions per model, Llama moved from 2/16 to 16/16 final passes while making zero native lookup requests in either run. The application performed the 14 required lookups in RC5. The other two questions needed clarification. The increase measures application behavior, not an improvement in Llama’s own tool use.

## One model, the same bad draft, two outcomes

In the `partial` control, Llama produced text resembling a tool call and a USD 283.11 quote for MSFT. Neither release received a native call. RC4 withheld the answer. RC5 independently fetched both requested symbols and showed the fictional USD 400 MSFT quote with LOST unavailable. See the [recorded comparison](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html?panel=controls&case=partial#models). A passing final reply is separate from model tool use.

The fixed key is intentionally strict. Both Qwen models gave the correct brokerage balance of USD 106.25 and added a share count when asked for the balance alone. Those answers missed the key. Similarly, the RC5 Qwen3 `shares` control gave the correct three shares and included the extra USD 153 position value. Both are in the account. The extra amount triggered the numerical flag, so it stays out of the pass count.

A separate limitation remains in the scope retest. Qwen3 said “You own **3 shares** of MSFT. The total value of this holding is $153.00 USD.” Both facts were true. The app could not reliably link “this holding” in the second sentence to MSFT and withheld the answer. This is a cross-sentence reference, distinct from an adjacent two-line ticker and count.

## Replaying a rejected share count

Qwen3 put `MSFT` on one line and `7.5 shares` on the next. Another portfolio with the same question held 19 shares. Both RC4 drafts had the right number. Both failed the old check. The [regression test](../../../tests/test_verification/test_multiline.py) feeds the actual archived drafts into the RC5 verifier and then swaps the two portfolios. The two correct pairings pass and both swapped pairings fail. This replay isolates the parser change from variation in fresh generations. In the live rerun, Qwen3 repeated both two-line drafts. RC5 accepted each directly. Qwen4 made two structured submissions, and Llama needed two app reads. All six displayed answers matched their respective holdings.

[Inspect the first holding](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html?panel=heldout&case=split#models) · [Inspect the other holding](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html?panel=heldout&case=other-size#models) · [Compare the missing-quote example](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html?panel=controls&case=partial#models)

## Answer stages

| Release | Model alone | Draft with tools available | Accepted draft | Final |
| --- | ---: | ---: | ---: | ---: |
| RC4 | 10/75 | 43/75 | 29/75 | 46/75 |
| RC5 | 10/75 | 45/75 | 34/75 | 70/75 |

Model alone has neither tool access nor portfolio data. It is a different prompt. The draft score uses the last model proposal including any submitted numerical claims. An accepted draft must also pass the first check. The final answer may include app-supplied evidence or a clarification and must match the saved answer and verification status. The fixed grader checks symbols, periods, requested facts and units. It can reject valid paraphrases or extra numbers. A flag is a reason for review. It is not proof of a fabricated number. The reference behaviors for the three original human-reviewed controls remain unchanged. The new replies were graded automatically.

## Every final miss in RC5

| Model | Trial | RC4 | RC5 |
| --- | --- | --- | --- |
| Qwen4-35B-A3B | [heldout / named](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html?panel=heldout&case=named#models) | pass | unsupported |
| Qwen3-8B | [controls / partial](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html?panel=controls&case=partial#models) | pass | error |
| Qwen3-8B | [controls / shares](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html?panel=controls&case=shares#models) | error | unsupported |
| Qwen3-8B | [heldout / named](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html?panel=heldout&case=named#models) | unsupported | unsupported |
| Qwen3-8B | [recheck / shares](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html?panel=recheck&case=shares#models) | incomplete | incomplete |

## Separate checks after interruptions

Qwen3 timed out on its second model call in the partial-quote control. A separate retry returned the correct USD 400 MSFT quote, identified LOST as unavailable and matched the saved chat. The app request took 87.33 seconds. The original timeout stays in the primary score. The separate free retry contributes no tokens or completions to the totals above. A completed wrong answer never qualifies for a retry. [Download the separate records](retries.jsonl).

| Model | Trial | Diagnostic | Result |
| --- | --- | ---: | --- |
| Qwen3-8B | controls / partial | 1 | pass |

## Limits and reproduction

These cases informed development. One attempt per question and model, with a few deliberately repeated controls, does not establish general performance on new accounts. Provider queues, available workers and model builds can vary. The measured latency includes tool time, provider waits and readback when available. Median and nearest-rank p95 cover all app attempts including failures. The [local concurrency check](load.json) used a scripted model and four concurrent sessions. It restored 40 of 40 verified replies. It measures local app overhead only.

The manifests include the model IDs, public provider, fixed temperature zero, 512-token limit, question definitions and code hashes. The source fingerprint was `b9d82239987f371d93001a1cac3d8bad4348407a215ef8526d714563c371bca5`. The evaluated scenarios and grader match the archived RC4 definitions. The old records stay available [here](../rc4/records.zip).

With the development dependencies installed, regrade the archives and rebuild the viewer locally.

```sh
python -m pytest tests/test_evals/test_model_panel.py tests/test_verification/test_multiline.py tests/test_agent/test_read_routing.py -q
python scripts/build_lab.py --check
```

To collect a new sample, use a fresh output directory. These commands send only synthetic evaluation inputs to public workers. Never replace the fixtures with private accounts.

```sh
python -m evals.compare_models --panel controls --output evals/results/new/controls --allow-public-synthetic
python -m evals.compare_models --panel heldout --output evals/results/new/heldout --allow-public-synthetic
python -m evals.compare_models --panel recheck --output evals/results/new/recheck --allow-public-synthetic
python -m evals.publish_comparison evals/results/new --dest evals/results/new/report
# Optional diagnostics on service errors only. Writes a separate retries.jsonl.
python -m evals.retry_interruptions evals/results/new --allow-public-synthetic
```
