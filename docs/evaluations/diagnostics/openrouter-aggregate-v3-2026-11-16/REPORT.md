# Paired agent outcome comparison

**Controlled model experiment using synthetic fixture tools.**

Experiment: `23dce931-fb64-4286-9d9c-806fe9a16f1c`
Created: 2026-11-17T05:47:31.097999+00:00
Dataset: `financial-outcomes-v3-aggregate-diagnostic` / `development`
Dataset SHA-256: `b1466e86bb98539cb2b1df5606d7852d6041ee3a0e2a6e38009c0478f050286a`
Fixture SHA-256: `2d2cc57a908428e4dd2bbf9b7ee80f399af1271b2648bca934172c2920a10761`
Source SHA-256: `e505cc705f017afd69e82dfd26d923a266b6d6410ea25aa62b727a1b24b68abc`
Git: `c467c12267f84c407bc0bbabe63f0214a559076c`; dirty checkout: `True`
Repetitions per scenario per arm: 1

| Measure | Baseline | Candidate |
| --- | ---: | ---: |
| Task success | 0.0% | 0.0% |
| First attempt success | 0.0% | 0.0% |
| All repeated trials succeed | 0.0% | 0.0% |
| Minimal output adherence (diagnostic) | 100.0% | 100.0% |
| Trials | 1 | 1 |
| Infrastructure errors | 0 | 0 |
| Invalid responses | 0 | 0 |
| Median latency (ms) | 8856.54 | 9256.26 |
| p95 latency (ms) | 8856.54 | 9256.26 |
| Total cost (USD) | 0.000000 | 0.000000 |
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

Status: `failed`; trial `11fcffb4-21b9-4ab1-b180-40e496d236d1`.

User: What is my total portfolio value? Include all holdings.

Failed assertions:
- `outcome.account_id`: expected `null`; actual `"None"`

### baseline / account-global / repetition 0

Status: `failed`; trial `2a37d5ae-893f-4e57-a278-7ed95db22c9b`.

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
