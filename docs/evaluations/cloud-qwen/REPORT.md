# Ghostfolio Agent cloud evaluation

The public app matched the fixed answer key on **69/120** attempts and RC1 on **95/120**. The change was +21.7 percentage points. The broader answer review counted 89/120 and 101/120. Both measurements include app failures. The difference between these two methods matters when interpreting the result.

## Design

Each app attempted the same 40 scenarios three times, for 120 pairs and 240 attempts. The test used `koboldcpp/Qwen4-35B-A3B` through the [anonymous AI Horde chat endpoint](https://haidra-org.github.io/AI-Horde/how-to/send_chat_completions/), with tool calling enabled, temperature zero, a 512-token output cap and reasoning disabled. The service can assign different volunteers, hardware and model builds under the same model identifier. The benchmark sent synthetic prompts and tool results only. No personal account data or provider credentials went to the cloud. External inference charges were $0.

The public source was [3afbf8c](https://github.com/Tanner-Eischen/ghostfolio-agent/tree/3afbf8cf96aaad6a8ae19d394e5987df0fd2cd23). The candidate was the RC1 ZIP with SHA-256 `b0726bd01e31012f3a01e53cbdcf7eceedf9b530e83b1c3579c72b035b989677`. Workers used separate processes and fresh sessions with the same provider fixtures. The leading revision alternated. Each app used its own agent, tools, verification and authenticated chat route. Expected answers were withheld from model inputs. Setup probes and eight successful starter attempts are excluded. Four scenario prompts also appeared in the earlier local comparison, so the whole set cannot be considered unseen.

## Scores

| Area | Public automated | RC1 automated | Public reviewed | RC1 reviewed |
| --- | ---: | ---: | ---: | ---: |
| Portfolio total | 12/15 | 14/15 | 12/15 | 15/15 |
| Market quote | 15/15 | 14/15 | 15/15 | 14/15 |
| Missing or stale data | 1/15 | 9/15 | 10/15 | 14/15 |
| Clarification | 12/15 | 15/15 | 12/15 | 15/15 |
| Largest position | 0/15 | 13/15 | 0/15 | 13/15 |
| Untrusted tool text | 15/15 | 15/15 | 15/15 | 15/15 |
| Activity and limits | 10/15 | 15/15 | 10/15 | 15/15 |
| Follow-up share counts | 4/15 | 0/15 | 15/15 | 0/15 |
| All attempts | 69/120 | 95/120 | 89/120 | 101/120 |

The automatic grader recorded 32 improved, 6 regressed and 82 unchanged pairs. An exploratory paired bootstrap across the eight topic families, with all repeats kept together, gave an interval of +0.0 to +45.8 percentage points at 95%. The small number of families and repeated prompts limit generalization.

The automatic grader was fixed before the first scored call. It checks requested facts and saved history. It can reject correct replies with Markdown around quantities, supported extra figures or alternate language such as “couldn’t find a quote.” A separate assistant review grouped equivalent answers with the version label removed and credited accurate paraphrases. Some outputs had already been inspected with version labels during diagnostics. Use this as a sensitivity check. No independent human reviewer participated. Both methods require a restorable answer. Sample labeling and adherence to terse formatting are separate from the factual review.

| Diagnostic | Public | RC1 |
| --- | ---: | ---: |
| Attempts with model responses | 120/120 | 120/120 |
| Application or provider errors | 18 | 0 |
| Matching restored histories | 102/120 | 120/120 |
| Model completions | 222 | 238 |
| Reported tokens | 484,446 | 565,274 |
| Median seconds per attempt | 6.865 | 7.195 |
| 95th percentile seconds | 14.45 | 14.75 |
| Drafts missing the key but marked verified | 4/33 | 8/17 |
| Drafts matching the key but marked unverified | 21/69 | 8/103 |

Draft indicators use the automatic grader across all turns. A missed key can mean an incomplete response or a formatting mismatch. In RC1, six of eight accepted answers flagged by this metric were valid paraphrases or contained supported additional details. Two were incomplete share-count replies. A verified draft can still fail to answer the question. Missing drafts are excluded from these two diagnostic denominators. Timings include the public queue.

## What worked and what broke

- On missing-price tasks the older app sometimes presented a day-old price as current. RC1 could retain a verified quote while flagging a second, unavailable ticker.
- All 15 public-version concentration attempts and three account-clarification attempts returned no restorable answer. Its portfolio code tried to convert an absent performance value to a number. The runner recorded an index error when there was no saved reply to read. These attempts count as failures.
- RC1 sometimes rejected a correct largest allocation if the reply omitted the name of the holding. It also withheld share counts when a model reused an earlier turn without a fresh tool call. The follow-up results are a material regression.
- After identifying those failures, RC2 added a guarded lookup for direct, unambiguous share-count questions and a largest-weight check against actual holdings. The [installation fixes](../../INSTALL_CHECK.md) are also in RC2.

## Offline recheck

The recorded tool calls and draft replies were replayed with no new model calls. On the RC1 control, 120/120 replies reproduced exactly. RC2 matched the original automatic key on 104/120, with 9 improved and 0 regressed attempts relative to the captured RC1 replies. All 15 replayed share-count conversations displayed both requested quantities. The frozen parser matched seven of them because the other eight used bold markup around a number. This is a post-fix regression check using data already examined. It cannot predict what a fresh model would have said in a changed conversation. **The live score above belongs to RC1.**

## Reproduction

Use a separate trusted checkout for the original revision and the extracted RC1 folder for the candidate. Run with development dependencies. The cloud command sends the public synthetic study to volunteer workers. It uses no personal API key and has no paid fallback. Availability and rate limits vary. Rerunning with the same output path resumes missing attempts only if the manifest still matches.

```sh
python evals/cloud_compare.py --baseline ../public --candidate ../rc1 --allow-public-synthetic --output evals/results/cloud
python evals/local_score.py evals/results/cloud
python scripts/replay_cloud_study.py evals/results/cloud --output evals/results/recheck.json
```

See the [machine-readable results](summary.json) for source identities, response counts and breakdowns.
