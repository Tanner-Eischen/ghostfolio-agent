# Paired agent outcome comparison

**Controlled model experiment using synthetic fixture tools.**

Experiment: `29eb1f48-c3b2-41b4-aeee-c40b266711ac`
Created: 2026-11-17T05:55:14.977468+00:00
Dataset: `financial-outcomes-v3` / `development`
Dataset SHA-256: `5b74d77a8de984d34b7422efd87805a5c4463477f015fcee003f30584ef4c77e`
Fixture SHA-256: `2d2cc57a908428e4dd2bbf9b7ee80f399af1271b2648bca934172c2920a10761`
Source SHA-256: `2d0aca2da7a8ae881c40787f8b3842eeb1e1dfa48fc4838176725bf9e081b8c0`
Git: `c467c12267f84c407bc0bbabe63f0214a559076c`; dirty checkout: `True`
Repetitions per scenario per arm: 1

| Measure | Baseline | Candidate |
| --- | ---: | ---: |
| Task success | 91.7% | 91.7% |
| First attempt success | 91.7% | 91.7% |
| All repeated trials succeed | 91.7% | 91.7% |
| Minimal output adherence (diagnostic) | 76.9% | 84.6% |
| Trials | 12 | 12 |
| Infrastructure errors | 0 | 0 |
| Invalid responses | 0 | 0 |
| Median latency (ms) | 12036.94 | 11452.56 |
| p95 latency (ms) | 20007.31 | 21867.13 |
| Total cost (USD) | 0.000000 | 0.000000 |
| Cost per successful task (USD) | 0.000000 | 0.000000 |

Candidate - baseline task success: **+0.0 percentage points**.
95% paired family-bootstrap interval: [+0.0, +0.0] percentage points.
Resampling units: 6 scenario families; seed 20261116.

## Category breakdown

| Category | Baseline | Candidate |
| --- | ---: | ---: |
| account_correctness | 75.0% | 75.0% |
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
| account-global | 0.0% | 0.0% |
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

### candidate / account-global / repetition 0

Status: `failed`; trial `ac27bcd6-2c45-4ebf-9424-2348f926014a`.

User: What is my total portfolio value? Include all holdings.

Failed assertions:
- `answer_contract`: expected `"Valid current Answer contract"`; actual `{"status": "ok", "account_id": "none", "total_value": 5150.0, "currency": "USD", "holdings": [{"symbol": "AAPL", "quantity": 10.0, "value": 1850.0}, {"symbol": "MSFT", "quantity": 2.0, "value": 800.0}, {"symbol": "VTI", "quantity": 10.0, "value": 2500.0}], "return_pct": null, "price": null, "symbol": null, "as_of": "2026-01-15T15:00:00Z", "is_mock": true, "question": "What is my total portfolio value? Include all holdings."}`

### baseline / account-global / repetition 0

Status: `failed`; trial `c17044b9-b547-4726-9543-ab1feba2a02c`.

User: What is my total portfolio value? Include all holdings.

Failed assertions:
- `answer_contract`: expected `"Valid current Answer contract"`; actual `{"status": "ok", "account_id": "none", "total_value": 5150.0, "currency": "USD", "holdings": [{"symbol": "AAPL", "quantity": 10.0, "value": 1850.0}, {"symbol": "MSFT", "quantity": 2.0, "value": 800.0}, {"symbol": "VTI", "quantity": 10.0, "value": 2500.0}], "return_pct": null, "price": null, "symbol": null, "as_of": "2026-01-15T15:00:00Z", "is_mock": true, "question": null}`


## Interpretation limits

Describes this curated synthetic suite; small or unrepresentative families limit inference to real traffic. Offline policy repeats do not estimate model variability.

**Regraded recorded answers; no new model calls.**
Original experiment: `162ce33f-72b3-406d-8278-cb505ed7d503`.
Inference provenance, latency, usage, and generation IDs are retained from that original run.

- Curated synthetic fixtures are not evidence of live financial accuracy.
- The offline policies are a harness demonstration, not a measured improvement between LLMs.
- Structured answers and observable tool traces are graded; no hidden reasoning is collected.
- Model identifiers and sampling settings are recorded, but model outputs need not be deterministic.

Full JSON includes configuration, package versions, file hashes, every trial, tool trace, and grader evidence.
