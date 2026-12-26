# Ghostfolio Agent 0.2.0 RC3

## What changed in RC3

An unresolved account request uses a tool-free model turn. The app accepts a request for clarification and replaces a speculative answer with a direct question. Placeholder account IDs are rejected before provider access. An omitted optional filter remains valid for whole-portfolio requests. Tests distinguish a real empty account from an unknown one.

The second grader version evaluates stale-price explanations, optional holding amounts, share-count formatting and whether a clarification includes an unsupported claim. Historical studies retain their original scorer and answer records.

## RC3 results

The [RC3 live study](evaluations/rc3-live/REPORT.md) includes all 240 attempts. Compare the archived and fresh responses under [both versions of the grader](evaluations/rc3-live/grader-comparison.json). The [interactive report](https://tanner-eischen.github.io/assets/downloads/ghostfolio-rc3-live.html) includes individual responses, follow-up corrections and a filter for unspecified accounts.

The [RC3 ZIP](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-0.2.0-rc.3.zip) was frozen before the run. Verify it with its [SHA-256 checksum](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-0.2.0-rc.3.zip.sha256). I built this ZIP from a clean extraction without an environment file, repeated the desktop and mobile smoke tests, and ran the isolated Ghostfolio 3.107.0 integration test on disposable accounts. Empty holdings, rejected credentials and the two EUR accounts passed. This integration test ran separately from cloud inference.

## Earlier RC2 tests

The [RC2 live study](evaluations/rc2-live/REPORT.md) evaluated the earlier RC2 ZIP with six repeats of 40 synthetic scenarios. The automatic grader matched 226/240 attempts. The first three repeats matched 112/120 and the second three matched 114/120. The [interactive report](https://tanner-eischen.github.io/assets/downloads/ghostfolio-rc2-live.html) shows individual answers and where the app corrected a draft.

The [earlier cloud evaluation](evaluations/cloud-qwen/REPORT.md) compares public revision `3afbf8c` with the original RC1 ZIP. It contains 40 scenarios, three repeats on each revision and 240 attempts. The full score includes application errors. RC2 contains subsequent corrections. The report separates replaying captured drafts from sending a new request to a live model.

The [Docker installation record](INSTALL_CHECK.md) covers the source ZIP, a real disposable account on Ghostfolio 3.107.0, and both supported Docker network configurations. All test holdings were fictional. The [tested RC2 archive](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-0.2.0-rc.2.zip) is distributed with its [SHA-256 checksum](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-0.2.0-rc.2.zip.sha256).

## Reproduced error

The [public revision](https://github.com/Tanner-Eischen/ghostfolio-agent/tree/3afbf8cf96aaad6a8ae19d394e5987df0fd2cd23) received the same synthetic positions and quote as the candidate. Both holdings have 50 shares. AAPL costs $180 per share and MSFT costs $420 per share. The portfolio holds $9,000 plus $21,000.

| Claim | [Public checker](evaluations/replay/before.json) | [Candidate checker](evaluations/replay/after-rc3.json) |
| --- | --- | --- |
| Portfolio total $30,000 | Accepted | Accepted |
| AAPL share price $180 | Accepted | Accepted |
| Portfolio total $180 | Accepted in error | Rejected |
| Portfolio total $999 | Rejected | Rejected |

These four calls run the verification pipeline with fixed inputs. They contain no model generation. The first two claims must pass to rule out a checker that rejects everything. Run `python scripts/export_replay.py --output replay.json` to recreate the candidate example. Add `--repo PATH_TO_PUBLIC_CHECKOUT` to test the older checker.

## Free application tests

The [RC3 scripted run](evaluations/replay/application-summary-rc3.json) completed 200 scenarios, 255 turns and 165 separate challenges on synthetic providers. All 200 scenarios and 165 challenges passed. The script supplied the intended tool and arguments. It cannot measure natural-language tool selection. The 75 legacy routing cases were validated for structure only. The offline benchmark with two repeats measured 10/24 versus 24/24 for its intentionally faulty and corrected policies. These are separate measurements.

Paired controls exercise wrong currencies, account scope, share counts, performance signs, missing input, concentration, timing and failures. When one symbol or account is unavailable, the assistant can reconstruct a supported answer and verify it again. The draft verdict is recorded separately. History retains the visible answer. The checks are rules for recognized wording. They do not provide a guarantee for arbitrary free text.

## Earlier local model comparison

The live study used a local Qwen3-4B-Instruct-2507 Q4_K_M model on CPU, llama.cpp build 13171 (88405c1af), temperature 0, 8,192 tokens of context and a 384-token generation limit per call. The normal chat default allows 4,096 generated tokens. The model file SHA-256 was `3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597`. The driver used Qwen tool-call formatting over a local command-line process. It made no external inference requests. External inference charges were $0. Power use and complete token totals were not measured.

### Starter questions

The [four public attempts](evaluations/local-qwen/public.json) and [four initial candidate attempts](evaluations/local-qwen/first-candidate.json) are pilot observations. The initial candidate rejected three useful answers. A score written as “48.6 (out of 100)” triggered a numerical check, and advice about connecting for real-time data triggered the simulated-data rule. After correcting both, a [fresh four-question retest](evaluations/local-qwen/retest.json) returned the $30,000 total, signed −12.5% YTD performance and 30%/70% allocations. The generic suggestions request still resulted in a refusal. A later UI-facing fallback asks which topic to review. That fallback was added after the retest. The pilot and retest are excluded from the paired score.

### Paired scenarios

The [test set](../evals/application/local_study.json) contains 40 scenarios in eight areas. The local run used the first four with one repeat, alternating the leading revision. This produced **eight attempts, four complete pairs and 13 model calls**. The later cloud comparison completed the 240-attempt design on a different model. The reduced run covers four areas and leaves 116 of the proposed 120 pairs unmeasured. Scenarios used fresh sessions and the same provider primitives. The reference answers stayed outside model inputs. Each revision used its own prompt, tools, verification, authenticated chat and saved history.

| Requested fact | Public app | Candidate in paired run |
| --- | --- | --- |
| Total and currency | Asked to connect despite available data | Correct USD 227 |
| IBM quote | Correct USD 51 | Withheld a correct draft with the price and currency on separate lines |
| IBM and missing LOST quote | Returned USD 51 and identified the gap | Returned USD 51 and identified the gap |
| Unspecified account | Asked which account | Asked which account |

The [scoring report](evaluations/local-qwen/scores.json) counts the requested facts or clarification in the visible answer and requires matching history. It measures demo labels and verification status separately. Both sides scored **3/4**. One improvement and one regression cancel out. The exploratory family bootstrap spans −75 to +75 percentage points. Four families with one observation each are insufficient to estimate general reliability. No independent blinded human review was conducted. The reference answers were prepared before the run. The scoring code and manual review were completed afterward.

| Diagnostic | Public | Candidate |
| --- | --- | --- |
| Correct drafts marked unverified | 2/3 | 1/4 |
| Incorrect or incomplete drafts marked verified | 1/1 | Unmeasured, zero such drafts |
| Helpful partial answers | 1/1 | 1/1 |
| Appropriate clarifications | 1/1 | 1/1 |
| Saved histories matching the reply | 4/4 | 4/4 |
| Median seconds per task | 89.64 | 74.00 |

Local timings include model loading and contention with other test processes. The public app could display a correct reply even when its checker failed. The candidate withheld the valid IBM quote. The [paired trial records](evaluations/local-qwen/paired.json) preserve that failure. A subsequent deterministic replay accepted all four candidate drafts after adding adjacent labeled quote fields. Opposite controls reject a changed ticker, amount or currency. That replay refreshed only synthetic quote observation times and made no model calls. It does not replace the original live score. The trial manifests identify the tested working copies and prompts by hash. Later changes and formatting mean those hashes differ from the packaged candidate.

### Reproduce with local weights

Install the development dependencies. Extract a clean copy of the public revision into a separate directory. Provide your own compatible Qwen weights and `llama-completion` binary. Each command needs a fresh output path. Only point the driver at trusted local checkouts.

```sh
python evals/local_compare.py --baseline ../ghostfolio-public --script --output evals/results/preflight
python evals/local_compare.py --baseline ../ghostfolio-public --engine /path/to/llama-completion --model /path/to/Qwen3-4B-Instruct-2507-Q4_K_M.gguf --output evals/results/pilot
python evals/local_compare.py --baseline ../ghostfolio-public --engine /path/to/llama-completion --model /path/to/Qwen3-4B-Instruct-2507-Q4_K_M.gguf --study evals/application/local_study.json --limit 4 --output evals/results/paired
python evals/local_score.py evals/results/paired
python scripts/recheck_drafts.py evals/results/paired
```

For the full proposed design, replace `--limit 4` with `--repeats 3`. Review failures, unanswered questions and unsupported extra claims alongside the numerical scores. The model is used for evaluation only. The personal chat adapter still expects an OpenAI key.

## Distribution and recovery

The source package excludes runtime reports, personal data, local model files and Git metadata. Run `python scripts/package_release.py dist/ghostfolio-agent-0.2.0-rc.3.zip` from a reviewed checkout to create the ZIP and its SHA-256 checksum. The optional environment file requires Compose 2.24 or later.

The [interactive case study](https://tanner-eischen.github.io/case-studies/ghostfolio-agent.html) replays all four RC3 decisions and links to the live study and its limitations. The downloadable archive includes the React Router 7.18.8 lockfile update. Verify its checksum before comparing it with another build. For a rollback, keep the download, checksum, and recorded checker decisions together.
