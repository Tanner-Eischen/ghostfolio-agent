# Paired agent outcome comparison

**Controlled model experiment using synthetic fixture tools.**

Experiment: `28e35e03-6d98-4208-bb82-b3ac2d087ad2`
Created: 2026-11-17T05:42:38.831489+00:00
Dataset: `financial-outcomes-v2-aggregate-diagnostic` / `development`
Dataset SHA-256: `7a706b4b1bd9b11764932abf8b531e0bcbeb6d16bff3cea17a146c11ebbc8361`
Fixture SHA-256: `2d2cc57a908428e4dd2bbf9b7ee80f399af1271b2648bca934172c2920a10761`
Source SHA-256: `b5445d1ac6b4e9b242866638e9e21f1146717925b58e767363444cdd1b8a6d88`
Git: `c467c12267f84c407bc0bbabe63f0214a559076c`; dirty checkout: `True`
Repetitions per scenario per arm: 1

| Measure | Baseline | Candidate |
| --- | ---: | ---: |
| Task success | 0.0% | 0.0% |
| First attempt success | 0.0% | 0.0% |
| All repeated trials succeed | 0.0% | 0.0% |
| Trials | 1 | 1 |
| Infrastructure errors | 0 | 1 |
| Invalid responses | 0 | 0 |
| Median latency (ms) | 14976.83 | 28593.42 |
| p95 latency (ms) | 14976.83 | 28593.42 |
| Total cost (USD) | 0.000000 | unavailable |
| Cost per successful task (USD) | unavailable | unavailable |

Candidate - baseline task success: **+0.0 percentage points**.
95% paired family-bootstrap interval: [+0.0, +0.0] percentage points.
Resampling units: 1 scenario families; seed 20261116.

## Category breakdown

| Category | Baseline | Candidate |
| --- | ---: | ---: |
| account_correctness | 0.0% | 0.0% |

## Scenario breakdown

| Scenario | Baseline | Candidate |
| --- | ---: | ---: |
| account-global | 0.0% | 0.0% |

## Representative failures

### candidate / account-global / repetition 0

Status: `infrastructure_error`; trial `9f011296-9377-4264-87ad-bd67e910137d`.
- RuntimeError: Tool-call budget exceeded

### baseline / account-global / repetition 0

Status: `failed`; trial `751b9586-5e02-4332-b3b2-af2c2ccd78d6`.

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
