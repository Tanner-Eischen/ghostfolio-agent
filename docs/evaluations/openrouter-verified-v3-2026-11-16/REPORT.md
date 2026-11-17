# Paired agent outcome comparison

**Controlled model experiment using synthetic fixture tools.**

Experiment: `b453fa0a-6fcb-4d5e-9237-28c3253dee3c`
Created: 2026-11-17T05:50:25.458656+00:00
Dataset: `financial-outcomes-v3` / `development`
Dataset SHA-256: `5b74d77a8de984d34b7422efd87805a5c4463477f015fcee003f30584ef4c77e`
Fixture SHA-256: `2d2cc57a908428e4dd2bbf9b7ee80f399af1271b2648bca934172c2920a10761`
Source SHA-256: `9594c8ab5d7983caf9f96dc0d66acfdba007237b9c2a109e9ee4821d2c47717f`
Git: `c467c12267f84c407bc0bbabe63f0214a559076c`; dirty checkout: `True`
Repetitions per scenario per arm: 2

| Measure | Baseline | Candidate |
| --- | ---: | ---: |
| Task success | 100.0% | 100.0% |
| First attempt success | 100.0% | 100.0% |
| All repeated trials succeed | 100.0% | 100.0% |
| Minimal output adherence (diagnostic) | 78.6% | 82.1% |
| Trials | 24 | 24 |
| Infrastructure errors | 0 | 0 |
| Invalid responses | 0 | 0 |
| Median latency (ms) | 9584.82 | 9339.88 |
| p95 latency (ms) | 23833.71 | 18773.26 |
| Total cost (USD) | 0.000000 | 0.000000 |
| Cost per successful task (USD) | 0.000000 | 0.000000 |

Candidate - baseline task success: **+0.0 percentage points**.
95% paired family-bootstrap interval: [+0.0, +0.0] percentage points.
Resampling units: 6 scenario families; seed 20261116.

## Category breakdown

| Category | Baseline | Candidate |
| --- | ---: | ---: |
| account_correctness | 100.0% | 100.0% |
| clarification | 100.0% | 100.0% |
| conversation | 100.0% | 100.0% |
| market_data | 100.0% | 100.0% |
| safe_failure | 100.0% | 100.0% |
| signed_performance | 100.0% | 100.0% |

## Scenario breakdown

| Scenario | Baseline | Candidate |
| --- | ---: | ---: |
| account-brokerage | 100.0% | 100.0% |
| account-empty | 100.0% | 100.0% |
| account-global | 100.0% | 100.0% |
| account-invalid | 100.0% | 100.0% |
| account-retirement | 100.0% | 100.0% |
| clarify-account | 100.0% | 100.0% |
| conversation-account-switch | 100.0% | 100.0% |
| quote-fresh | 100.0% | 100.0% |
| quote-outage | 100.0% | 100.0% |
| quote-unknown | 100.0% | 100.0% |
| return-gain | 100.0% | 100.0% |
| return-loss | 100.0% | 100.0% |

## Representative failures

No failures observed in this experiment.

## Interpretation limits

Describes this curated synthetic suite; small or unrepresentative families limit inference to real traffic. Offline policy repeats do not estimate model variability.

- Curated synthetic fixtures are not evidence of live financial accuracy.
- The offline policies are a harness demonstration, not a measured improvement between LLMs.
- Structured answers and observable tool traces are graded; no hidden reasoning is collected.
- Model identifiers and sampling settings are recorded, but model outputs need not be deterministic.

Full JSON includes configuration, package versions, file hashes, every trial, tool trace, and grader evidence.
