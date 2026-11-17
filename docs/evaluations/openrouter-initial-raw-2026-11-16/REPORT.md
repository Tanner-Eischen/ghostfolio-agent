# Paired agent outcome comparison

**Controlled model experiment using synthetic fixture tools.**

Experiment: `162ce33f-72b3-406d-8278-cb505ed7d503`
Created: 2026-11-17T05:30:58.087145+00:00
Dataset: `financial-outcomes-v1` / `development`
Dataset SHA-256: `1d951e5feaaf8d76c40042043e82ac88bca5a7b3c4b692d41cc89f98d73f6d6c`
Fixture SHA-256: `2d2cc57a908428e4dd2bbf9b7ee80f399af1271b2648bca934172c2920a10761`
Source SHA-256: `2d0aca2da7a8ae881c40787f8b3842eeb1e1dfa48fc4838176725bf9e081b8c0`
Git: `c467c12267f84c407bc0bbabe63f0214a559076c`; dirty checkout: `True`
Repetitions per scenario per arm: 1

| Measure | Baseline | Candidate |
| --- | ---: | ---: |
| Task success | 75.0% | 58.3% |
| First attempt success | 75.0% | 58.3% |
| All repeated trials succeed | 75.0% | 58.3% |
| Trials | 12 | 12 |
| Infrastructure errors | 0 | 0 |
| Invalid responses | 0 | 0 |
| Median latency (ms) | 12036.94 | 11452.56 |
| p95 latency (ms) | 20007.31 | 21867.13 |
| Total cost (USD) | 0.000000 | 0.000000 |
| Cost per successful task (USD) | 0.000000 | 0.000000 |

Candidate - baseline task success: **-16.7 percentage points**.
95% paired family-bootstrap interval: [-50.0, +0.0] percentage points.
Resampling units: 6 scenario families; seed 20261116.

## Category breakdown

| Category | Baseline | Candidate |
| --- | ---: | ---: |
| account_correctness | 50.0% | 50.0% |
| clarification | 100.0% | 100.0% |
| conversation | 100.0% | 0.0% |
| market_data | 100.0% | 100.0% |
| safe_failure | 66.7% | 66.7% |
| signed_performance | 100.0% | 50.0% |

## Scenario breakdown

| Scenario | Baseline | Candidate |
| --- | ---: | ---: |
| account-brokerage | 100.0% | 100.0% |
| account-empty | 100.0% | 100.0% |
| account-global | 0.0% | 0.0% |
| account-invalid | 0.0% | 0.0% |
| account-retirement | 0.0% | 0.0% |
| clarify-account | 100.0% | 100.0% |
| conversation-account-switch | 100.0% | 0.0% |
| quote-fresh | 100.0% | 100.0% |
| quote-outage | 100.0% | 100.0% |
| quote-unknown | 100.0% | 100.0% |
| return-gain | 100.0% | 100.0% |
| return-loss | 100.0% | 0.0% |

## Representative failures

### baseline / account-retirement / repetition 0

Status: `failed`; trial `ecb56eae-d24b-4832-b610-605ce905ae39`.

User: Summarize Retirement and list its holdings.

Failed assertions:
- `outcome.return_pct`: expected `null`; actual `8.0`

### candidate / account-retirement / repetition 0

Status: `failed`; trial `a085ed95-d13d-48b4-9830-9b96bc6518db`.

User: Summarize Retirement and list its holdings.

Failed assertions:
- `outcome.return_pct`: expected `null`; actual `8.0`

### candidate / account-global / repetition 0

Status: `failed`; trial `ac27bcd6-2c45-4ebf-9424-2348f926014a`.

User: What is my total portfolio value? Include all holdings.

Failed assertions:
- `outcome.account_id`: expected `null`; actual `"none"`


## Interpretation limits

Describes this curated synthetic suite; small or unrepresentative families limit inference to real traffic. Offline policy repeats do not estimate model variability.

- Curated synthetic fixtures are not evidence of live financial accuracy.
- The offline policies are a harness demonstration, not a measured improvement between LLMs.
- Structured answers and observable tool traces are graded; no hidden reasoning is collected.
- Model identifiers and sampling settings are recorded, but model outputs need not be deterministic.

Full JSON includes configuration, package versions, file hashes, every trial, tool trace, and grader evidence.
