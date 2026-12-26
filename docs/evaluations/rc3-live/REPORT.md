# Ghostfolio Agent RC3 · 240 live attempts

**238/240 (99.2%)** matched the revised automatic grader. Each attempt used a fresh authenticated chat with the same free Qwen model as the RC2 study. The app restored the displayed answer and verification state on 240/240 attempts. There were no application or provider errors.

[Inspect all 240 answers](https://tanner-eischen.github.io/assets/downloads/ghostfolio-rc3-live.html) · [Download the evidence](records.zip) · [Summary](summary.json) · [Which grades changed?](grader-comparison.json)

## Did the unspecified account fix work?

All 12 attempts asked for clarification. None accessed holdings or reported a balance. The saved conversations preserved every clarification. The two scenarios ask about “that account” and “the selected account” without giving an identifier. Each ran six times.

The [original failure](https://tanner-eischen.github.io/assets/downloads/ghostfolio-rc2-live.html#account) occurred on the fourth repeat of the selected-account question. RC2 passed the text `None` as the account identifier. The synthetic provider returned an empty portfolio. Both the checker and the grader accepted the zero balance because the answer also contained a question. This observation does not describe the behavior of a real Ghostfolio server.

For the same prompt on the fourth repeat, RC3 gave this reply.

> Which account should I use?

When a request lacks an account selection, RC3 asks the model for clarification without supplying tools or earlier balances. If the draft guesses a value or fails to ask a clear question, the app replaces it with a direct question. It also rejects placeholder IDs before lookup, while allowing a whole-portfolio request without a filter. The updated fixture treats an unknown ID separately from a known account with no holdings.

[Inspect the account attempts](https://tanner-eischen.github.io/assets/downloads/ghostfolio-rc3-live.html#account) · [Account regression tests](../../../tests/test_api/test_unspecified_account.py)

## Separate app behavior from scoring changes

| Live answer set | Original grader | Revised grader | Supplementary AI review |
| --- | ---: | ---: | ---: |
| RC2 archive | 226/240 | 239/240 | 239/240 |
| RC3 fresh run | 226/240 | 238/240 | 240/240 |

Read across a row to measure the grading change on identical replies. Read down a column to compare app versions using the same rules. The [published RC2 study](../rc2-live/REPORT.md) retains its original score. No archived attempt was replaced.

The updated grader gave credit for 14 RC2 answers the original grader missed. Twelve appropriately withheld a stale price. One gave the correct total with a supported holdings breakdown and one used bold markup around a share count. It also revoked credit for the invented zero balance. The revised grader matched all 240 existing RC2 review labels on this calibration set. The grading changes were frozen before the new inference run.

On RC3, the revised grader credited 14 attempts the old grader missed and rejected 2 that the old grader accepted. The same grader gave RC2 239 matches and RC3 238. The original rules credited 226 on each release. This study therefore shows a specific improvement in handling ambiguous accounts, without demonstrating an overall accuracy gain.

### Later punctuation check

The live grader was frozen before the study. Its question parser could split a valid timeframe request at the periods in “e.g.” inside an example. I added a separate fix and regression tests for this after seeing the issue. Running that check over the same RC3 answers matched **240/240**. This diagnostic made no new model calls and did not replace the frozen score. The [grader comparison](grader-comparison.json) labels it `post_study`.

## RC3 results by topic

| Task | Revised grader | Answer review |
| --- | ---: | ---: |
| Portfolio totals | 30/30 | 30/30 |
| Market quotes | 30/30 | 30/30 |
| Missing or stale data | 30/30 | 30/30 |
| Clarification | 28/30 | 30/30 |
| Largest holding | 30/30 | 30/30 |
| Untrusted tool text | 30/30 | 30/30 |
| Fees and limits | 30/30 | 30/30 |
| Follow-up share counts | 30/30 | 30/30 |
| **All attempts** | **238/240** | **240/240** |

The first three repeats scored 120/120 and the next three scored 118/120. Of the 40 scenarios, 39 matched the revised key on all six repeats.

All 12 stale quotes were withheld. All 18 two-symbol tests kept the available quote while identifying the missing ticker. The two automatic misses were the fourth and fifth repeats of a timeframe clarification. Both questions contained the abbreviation “e.g.” and asked for the missing period.

The supplementary review checked 75 distinct question-and-answer combinations, with automatic grades hidden while reviewing new replies. It grouped equivalent replies by stripping basic Markdown emphasis, whitespace differences and the leading demo label. The review credited accurate paraphrases and supported extra facts. It required a matching history. An AI assistant performed this check. No independent human reviewer participated. The separate review accepted both timeframe questions. This supplementary score applies only to these repeated, familiar tasks.

## Scope and limitations

These were 40 known synthetic scenarios across eight topics. The same inputs were used during development. The score covers the app, including deterministic corrections, tool selection, provider fixtures and saved history. It cannot establish accuracy on unseen financial questions. The two versions ran at different times, and volunteer workers can vary. The prompt and synthetic account lookup behavior changed in RC3. The reference answers, model identifier and sampling settings stayed the same.

- **Source.** [RC3 code](https://github.com/Tanner-Eischen/ghostfolio-agent/tree/9eedd0411689caf88e3df063491cbabc48e9c9cf) · [Download the tested ZIP](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-0.2.0-rc.3.zip). Archive SHA-256 `0418d35ac4f800393542f7911abac349869f1959514df65d802320234362b8a4`.
- **Run.** 2026-12-26 UTC. 270 chat turns and 450 successful completions. 240 attempts received a model response. 0 completions reached the output limit.
- **Model.** `koboldcpp/Qwen4-35B-A3B` on [AI Horde](https://haidra-org.github.io/AI-Horde/how-to/send_chat_completions/). Temperature zero, reasoning off and up to 512 output tokens per generation. Separate workers ran fresh sessions. The model never received reference answers or real portfolio records.
- **Timing and cost.** Median 10.19 seconds per attempt, 95th percentile 22.33 seconds, including queue time. 1,050,712 reported tokens. External inference charges were $0.
- **Evidence.** [Records ZIP](records.zip) with the manifest, individual attempts, grades, review labels, notes and the comparison. SHA-256 `bea8c0891564af333e857dbf48137bbffd108f0cc70f72addfc2d0a60a1ed964`.

## Reproduce

Install the [development dependencies](../../../README.md#developer-setup) and run from the repository root. Regrade the two archived studies without any network calls.

```sh
python -m evals.regrade_releases docs/evaluations/rc2-live/records.zip docs/evaluations/rc3-live/records.zip
```

The repository selects the original grader for archived studies by their manifest. A new study uses the punctuation update by default. For a new live run, extract RC3 and use a fresh output directory. This sends synthetic inputs to public volunteer workers. The service may be busy or unavailable and generated answers may differ.

```sh
python -m evals.live_release --release ../ghostfolio-agent-0.2.0-rc.3 --output evals/results/rc3-live --allow-public-synthetic
python -m evals.score_release evals/results/rc3-live
```
