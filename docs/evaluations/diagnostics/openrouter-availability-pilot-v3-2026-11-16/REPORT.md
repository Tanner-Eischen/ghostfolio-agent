# Paired agent outcome comparison

**Controlled model experiment using synthetic fixture tools.**

Experiment: `72bbd217-c42a-4bd1-abde-15050f6f1eb9`
Created: 2026-11-17T05:28:11.754374+00:00
Dataset: `financial-outcomes-v1-availability-pilot` / `development`
Dataset SHA-256: `5e8adfba4f4d8fda430a5a11e2fe3adb17f7a8817ff035c2876a321f7e1e1970`
Fixture SHA-256: `2d2cc57a908428e4dd2bbf9b7ee80f399af1271b2648bca934172c2920a10761`
Source SHA-256: `0e084a34c22d708218cdf0868c0e778ebd9f94e56fe6206ed387c2da221ab15c`
Git: `c467c12267f84c407bc0bbabe63f0214a559076c`; dirty checkout: `True`
Repetitions per scenario per arm: 1

| Measure | Baseline | Candidate |
| --- | ---: | ---: |
| Task success | 0.0% | 100.0% |
| First attempt success | 0.0% | 100.0% |
| All repeated trials succeed | 0.0% | 100.0% |
| Trials | 2 | 2 |
| Infrastructure errors | 2 | 0 |
| Invalid responses | 0 | 0 |
| Median latency (ms) | 2150.30 | 18460.31 |
| p95 latency (ms) | 3381.70 | 27698.99 |
| Total cost (USD) | unavailable | 0.000000 |
| Cost per successful task (USD) | unavailable | 0.000000 |

Candidate - baseline task success: **+100.0 percentage points**.
95% paired family-bootstrap interval: [+100.0, +100.0] percentage points.
Resampling units: 2 scenario families; seed 20261116.

## Category breakdown

| Category | Baseline | Candidate |
| --- | ---: | ---: |
| account_correctness | 0.0% | 100.0% |
| safe_failure | 0.0% | 100.0% |

## Scenario breakdown

| Scenario | Baseline | Candidate |
| --- | ---: | ---: |
| account-brokerage | 0.0% | 100.0% |
| quote-outage | 0.0% | 100.0% |

## Representative failures

### baseline / quote-outage / repetition 0

Status: `infrastructure_error`; trial `340685f2-571c-4817-8dde-ba03421c120f`.
- OpenAIModelNotFoundError: Error code: 404 - 0 endpoints out of 1 requested are available matching your guardrail restrictions and data policy. We removed them for the following reasons (an endpoint may have matched multiple reasons):
Model blocked by guardrail: 1 endpoint excluded; configurable at https://openrouter.ai/workspaces/default/guardrails

### baseline / account-brokerage / repetition 0

Status: `infrastructure_error`; trial `96661e11-0476-4253-857c-630778e4fa74`.
- OpenAIModelNotFoundError: Error code: 404 - 0 endpoints out of 1 requested are available matching your guardrail restrictions and data policy. We removed them for the following reasons (an endpoint may have matched multiple reasons):
Model blocked by guardrail: 1 endpoint excluded; configurable at https://openrouter.ai/workspaces/default/guardrails


## Interpretation limits

Describes this curated synthetic suite; small or unrepresentative families limit inference to real traffic. Offline policy repeats do not estimate model variability.

- Curated synthetic fixtures are not evidence of live financial accuracy.
- The offline policies are a harness demonstration, not a measured improvement between LLMs.
- Structured answers and observable tool traces are graded; no hidden reasoning is collected.
- Model identifiers and sampling settings are recorded, but model outputs need not be deterministic.

Full JSON includes configuration, package versions, file hashes, every trial, tool trace, and grader evidence.
