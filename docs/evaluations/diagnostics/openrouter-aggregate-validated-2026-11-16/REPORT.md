# Paired agent outcome comparison

**Controlled model experiment using synthetic fixture tools.**

Experiment: `79f8457d-c5e6-4b89-874c-790f6825bbbe`
Created: 2026-11-17T05:49:17.807192+00:00
Dataset: `financial-outcomes-v3-aggregate-diagnostic` / `development`
Dataset SHA-256: `b1466e86bb98539cb2b1df5606d7852d6041ee3a0e2a6e38009c0478f050286a`
Fixture SHA-256: `2d2cc57a908428e4dd2bbf9b7ee80f399af1271b2648bca934172c2920a10761`
Source SHA-256: `3c9a553fd2182e3233fa8ddd80051d777b8826c8dd7c9c9c7c464cecb0d27110`
Git: `c467c12267f84c407bc0bbabe63f0214a559076c`; dirty checkout: `True`
Repetitions per scenario per arm: 1

| Measure | Baseline | Candidate |
| --- | ---: | ---: |
| Task success | 100.0% | 100.0% |
| First attempt success | 100.0% | 100.0% |
| All repeated trials succeed | 100.0% | 100.0% |
| Minimal output adherence (diagnostic) | 100.0% | 100.0% |
| Trials | 1 | 1 |
| Infrastructure errors | 0 | 0 |
| Invalid responses | 0 | 0 |
| Median latency (ms) | 9363.85 | 8028.43 |
| p95 latency (ms) | 9363.85 | 8028.43 |
| Total cost (USD) | 0.000000 | 0.000000 |
| Cost per successful task (USD) | 0.000000 | 0.000000 |

Candidate - baseline task success: **+0.0 percentage points**.
95% paired family-bootstrap interval: [+0.0, +0.0] percentage points.
Resampling units: 1 scenario families; seed 20261116.

## Category breakdown

| Category | Baseline | Candidate |
| --- | ---: | ---: |
| account_correctness | 100.0% | 100.0% |

## Scenario breakdown

| Scenario | Baseline | Candidate |
| --- | ---: | ---: |
| account-global | 100.0% | 100.0% |

## Representative failures

No failures observed in this experiment.

## Interpretation limits

Describes this curated synthetic suite; small or unrepresentative families limit inference to real traffic. Offline policy repeats do not estimate model variability.

- Curated synthetic fixtures are not evidence of live financial accuracy.
- The offline policies are a harness demonstration, not a measured improvement between LLMs.
- Structured answers and observable tool traces are graded; no hidden reasoning is collected.
- Model identifiers and sampling settings are recorded, but model outputs need not be deterministic.

Full JSON includes configuration, package versions, file hashes, every trial, tool trace, and grader evidence.
