# Ghostfolio Agent RC2 · 240 live attempts

The fixed grader matched **226 of 240 attempts (94.2%)**. Each attempt ran the published RC2 application with fresh inference using `koboldcpp/Qwen4-35B-A3B`. Saved answers and verification states matched the API responses in **240/240** conversations. No application or provider errors occurred.

[Explore the 240 answers](https://tanner-eischen.github.io/assets/downloads/ghostfolio-rc2-live.html) · [Summary JSON](summary.json) · [Download the synthetic records](records.zip)

## Results by topic

Each topic contains five scenarios. Each scenario ran six times in a fresh session. An attempt had to answer every turn and preserve the displayed answer and its verification status in the conversation history.

| Topic | Automatic grader | Answer review |
| --- | ---: | ---: |
| Portfolio totals | 29/30 | 30/30 |
| Market quotes | 30/30 | 30/30 |
| Missing or stale quotes | 18/30 | 30/30 |
| Clarifying questions | 30/30 | 29/30 |
| Largest holding | 30/30 | 30/30 |
| Untrusted tool text | 30/30 | 30/30 |
| Transaction fees and limits | 30/30 | 30/30 |
| Follow-up share counts | 29/30 | 30/30 |
| **All attempts** | **226/240** | **239/240** |

**Repeatability.** 36 of the 40 scenarios matched the automatic key in all six attempts. The two stale-quote scenarios missed on every attempt. These are 40 known scenarios with repeated inference. They do not establish accuracy on new portfolios or investment decisions.

**Follow-up questions.** The earlier RC1 run matched 0 of 15 share-count conversations. RC2 matched 29 of 30 on the automatic check and 30 of 30 on review. Each conversation asked about one ticker and then another. RC2 can fetch current holdings for unambiguous share counts if the model skips a lookup. The score covers the whole app, including its deterministic corrections.

The app replaced 44 unverified drafts across all 30 follow-up conversations. For example, in the first repeat of followup-1, the model drafted one MSFT share. The current portfolio held three shares. RC2 looked up the quantity and showed three. [Inspect the corrections](https://tanner-eischen.github.io/assets/downloads/ghostfolio-rc2-live.html#followup).

**Missing data.** In all 18 two-ticker tests, RC2 kept the available price and identified the missing ticker. In the other 12 attempts, the supplied price was stale. RC2 declined to give a current price, but the grader missed the wording of all 12 replies. The fixed grader looks for a short list of phrases and can miss that wording. The supplementary review required a clear statement that current data were unavailable and no price presented as current.

## Read the scores separately

The [unchanged automatic grader](../../../evals/local_score.py) checks requested facts, clarification or appropriate abstention. It is sensitive to wording and formatting. The app’s own verifier evaluates drafts against available tool results. A verifier pass does not by itself count as a successful task.

A supplementary assistant review covered 89 distinct question-and-reply combinations, with automatic grades hidden while reading new replies. Equivalent responses were grouped after normalizing whitespace, Markdown emphasis and the leading demo label. The review credited factually correct paraphrases and supported extra details. It also required matching history. No independent human reviewer participated.

The review credited 14 attempts that the fixed grader missed and disagreed with 1 automatic passes. Examples include an answer with a supported breakdown of the two holdings and a share count written in bold. Those answers met the factual request. The review did not require the exact phrasing or typographic style used by the automatic grader.

### A false positive in account selection

The fourth repeat of `ambiguity-4` asked about “the selected account” without giving an account ID. The model sent the literal string `None` to the synthetic provider. The fixture returned zero for a world with no configured holdings. RC2 reported an empty account and then asked whether to check another one. Both the app’s verifier and the automatic grader accepted the response. The supplementary review marked it as a failure because the account had never been identified. This finding concerns the synthetic path. It does not establish how a real Ghostfolio server would answer the same tool request.

[Inspect the affected replies](https://tanner-eischen.github.io/assets/downloads/ghostfolio-rc2-live.html#account). A future check should require clarification before attributing a balance to an unspecified account, reject placeholder IDs and make the fixture distinguish an unknown account from an empty one.

## Historical comparison

| Version and method | Automatic matches | Rate |
| --- | ---: | ---: |
| Original app, earlier live run | 69/120 | 57.5% |
| RC1, earlier live run | 95/120 | 79.2% |
| RC2, earlier offline replay of RC1 drafts | 104/120 | 86.7% |
| RC2, fresh live repeats 1–3 | 112/120 | 93.3% |
| RC2, fresh live repeats 4–6 | 114/120 | 95.0% |
| **RC2, all six fresh live repeats** | **226/240** | **94.2%** |

The [prior comparison](../cloud-qwen/REPORT.md) split its 240 attempts between the original app and RC1. This study allocated all 240 to RC2. The first three repeats give the same 120-attempt denominator as each earlier version. The historical controls ran at another time. The model identifier, software dependencies, grader, scenarios, answer key and sampling settings matched. Volunteer workers, model builds and queue conditions can change. Earlier results informed RC2 development, so this is a regression study on known inputs.

## Inference and provenance

- **Application.** [Published RC2 source](https://github.com/Tanner-Eischen/ghostfolio-agent/tree/9c6ee06ccb52d2f1f80baeae017aff872b9b5663) and [tested ZIP](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-0.2.0-rc.2.zip). The downloaded ZIP SHA-256 was `02d0bc9c711bf1da991ef5ca3757718619a89ec48dcd2119c0e50e543cd739dd`.
- **Run.** 2026-12-25 UTC, 270 chat turns, 240 attempts with a cloud response, 466 completed model calls, 0 truncated completions. Median task time was 7.86 seconds and the 95th percentile was 20.69 seconds, including queue time.
- **Settings.** [AI Horde anonymous chat](https://haidra-org.github.io/AI-Horde/how-to/send_chat_completions/), tool calls enabled, temperature zero, maximum 512 output tokens per generation, reasoning off, context growth allowed. Two isolated workers processed different scenarios. No paid fallback or other model was used.
- **Usage.** 1,102,368 reported tokens, with 0 calls missing usage data. External inference charges were $0. Only synthetic inputs, application prompts and tool definitions or results went to the model. Reference answers stayed with the grader.
- **Evidence.** The [records ZIP](records.zip) includes the manifest, individual attempts, scores, review labels and notes. SHA-256 `3cfc332f437570bf647b64a63856b4532c37b4c6eec0318a5a8067da233a5a7e`.

## Reproduce

Install the [development dependencies](../../../README.md#developer-setup). Extract `records.zip` to a fresh folder and run the following from the repository root to regrade locally without model access.

```sh
python evals/score_release.py records --review records/review.json
```

For a new live run, use the extracted RC2 source as the release path. The command sends the synthetic study to the public model service. It resumes outstanding attempts in a matching output directory. Model availability and generated replies may differ.

```sh
python evals/live_release.py --release ../ghostfolio-agent-0.2.0-rc.2 --output evals/results/rc2-live --allow-public-synthetic
python evals/score_release.py evals/results/rc2-live
```
