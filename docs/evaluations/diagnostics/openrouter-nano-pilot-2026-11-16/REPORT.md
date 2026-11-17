# Paired agent outcome comparison

**Controlled model experiment using synthetic fixture tools.**

Experiment: `97c47629-ebd0-4ae4-aa85-be764fe5f3fa`
Created: 2026-11-17T05:29:29.507274+00:00
Dataset: `financial-outcomes-v1-availability-pilot` / `development`
Dataset SHA-256: `5e8adfba4f4d8fda430a5a11e2fe3adb17f7a8817ff035c2876a321f7e1e1970`
Fixture SHA-256: `2d2cc57a908428e4dd2bbf9b7ee80f399af1271b2648bca934172c2920a10761`
Source SHA-256: `085b7730ff2f67ef27dc6c6d42b8cc8d4742f5be8af92cad00174b76bcad84c3`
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
| Median latency (ms) | 1888.31 | 11355.86 |
| p95 latency (ms) | 2394.45 | 14403.67 |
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

Status: `infrastructure_error`; trial `8f132b63-ec0a-4da6-9572-adf9fd07b777`.
- OpenAIModelNotFoundError: Error code: 404 - No endpoints found that support the provided 'tool_choice' value. To learn more about provider routing, visit: https://openrouter.ai/docs/guides/routing/provider-selection

### baseline / account-brokerage / repetition 0

Status: `infrastructure_error`; trial `1094ce68-6f0c-4a2d-8c5c-de737963ed11`.
- OpenAIModelNotFoundError: Error code: 404 - No endpoints found that support the provided 'tool_choice' value. To learn more about provider routing, visit: https://openrouter.ai/docs/guides/routing/provider-selection


## Interpretation limits

Describes this curated synthetic suite; small or unrepresentative families limit inference to real traffic. Offline policy repeats do not estimate model variability.

- Curated synthetic fixtures are not evidence of live financial accuracy.
- The offline policies are a harness demonstration, not a measured improvement between LLMs.
- Structured answers and observable tool traces are graded; no hidden reasoning is collected.
- Model identifiers and sampling settings are recorded, but model outputs need not be deterministic.

Full JSON includes configuration, package versions, file hashes, every trial, tool trace, and grader evidence.
