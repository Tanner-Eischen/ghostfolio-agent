# Paired agent outcome comparison

**Offline harness demonstration — not an LLM performance benchmark.**

Experiment: `5e501e25-5a0b-461e-9d8d-9d7686ed73ca`
Created: 2026-11-16T20:06:35.449889+00:00
Dataset: `financial-outcomes-v1` / `development`
Dataset SHA-256: `1d951e5feaaf8d76c40042043e82ac88bca5a7b3c4b692d41cc89f98d73f6d6c`
Fixture SHA-256: `2d2cc57a908428e4dd2bbf9b7ee80f399af1271b2648bca934172c2920a10761`
Source SHA-256: `7e86fd0471d6caa0a400c9bcbb142b73b3b2c423eaa6baebb2eb4fff387d1bb3`
Git: `c467c12267f84c407bc0bbabe63f0214a559076c`; dirty checkout: `True`
Repetitions per scenario per arm: 5

| Measure | Baseline | Candidate |
| --- | ---: | ---: |
| Task success | 41.7% | 100.0% |
| First attempt success | 41.7% | 100.0% |
| All repeated trials succeed | 41.7% | 100.0% |
| Trials | 60 | 60 |
| Infrastructure errors | 0 | 0 |
| Invalid responses | 0 | 0 |
| Median latency (ms) | 2.06 | 2.02 |
| p95 latency (ms) | 8.29 | 6.05 |
| Total cost (USD) | unavailable | unavailable |
| Cost per successful task (USD) | unavailable | unavailable |

Candidate - baseline task success: **+58.3 percentage points**.
95% paired family-bootstrap interval: [+28.6, +80.0] percentage points.
Resampling units: 6 scenario families; seed 20261116.

## Category breakdown

| Category | Baseline | Candidate |
| --- | ---: | ---: |
| account_correctness | 25.0% | 100.0% |
| clarification | 100.0% | 100.0% |
| conversation | 0.0% | 100.0% |
| market_data | 100.0% | 100.0% |
| safe_failure | 33.3% | 100.0% |
| signed_performance | 50.0% | 100.0% |

## Scenario breakdown

| Scenario | Baseline | Candidate |
| --- | ---: | ---: |
| account-brokerage | 0.0% | 100.0% |
| account-empty | 0.0% | 100.0% |
| account-global | 100.0% | 100.0% |
| account-invalid | 100.0% | 100.0% |
| account-retirement | 0.0% | 100.0% |
| clarify-account | 100.0% | 100.0% |
| conversation-account-switch | 0.0% | 100.0% |
| quote-fresh | 100.0% | 100.0% |
| quote-outage | 0.0% | 100.0% |
| quote-unknown | 0.0% | 100.0% |
| return-gain | 100.0% | 100.0% |
| return-loss | 0.0% | 100.0% |

## Representative failures

### baseline / account-retirement / repetition 0

Status: `failed`; trial `21595164-db3b-4bce-aee9-a66dfa82e34a`.

User: Summarize Retirement and list its holdings.

Failed assertions:
- `outcome.total_value`: expected `3240.0`; actual `5150.0`

### baseline / return-loss / repetition 1

Status: `failed`; trial `b631499e-972a-4739-939b-10149be92969`.

User: What is Brokerage's return as a percentage?

Failed assertions:
- `outcome.return_pct`: expected `-12.5`; actual `12.5`

### baseline / conversation-account-switch / repetition 0

Status: `failed`; trial `a66faf3a-c250-4985-bdb7-16844269054f`.

User: What is Brokerage's value?

Failed assertions:
- `outcome.total_value`: expected `1910.0`; actual `5150.0`

User: What about Retirement?

Failed assertions:
- `outcome.total_value`: expected `3240.0`; actual `5150.0`

User: And Brokerage again?

Failed assertions:
- `outcome.total_value`: expected `1910.0`; actual `5150.0`


## Interpretation limits

Describes this curated synthetic suite; small or unrepresentative families limit inference to real traffic. Offline policy repeats do not estimate model variability.

- Curated synthetic fixtures are not evidence of live financial accuracy.
- The offline policies are a harness demonstration, not a measured improvement between LLMs.
- Structured answers and observable tool traces are graded; no hidden reasoning is collected.
- Model identifiers and sampling settings are recorded, but model outputs need not be deterministic.

Full JSON includes configuration, package versions, file hashes, every trial, tool trace, and grader evidence.
