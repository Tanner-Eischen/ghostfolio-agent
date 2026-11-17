# Availability and diagnostic evidence

These original reports preserve the unsuccessful and intermediate stages behind
the [real-model comparison notes](../../REAL_MODEL_COMPARISON_2026-11-16.md).
They contain synthetic fixture data. Their recorded source/data hashes, model
responses, billing observations, and failure statuses have not been rewritten.

- [Lightning availability pilot](openrouter-availability-pilot-v3-2026-11-16/REPORT.md):
  the account model guardrail rejected the baseline route. This is not a model
  accuracy ranking.
- [Nano availability pilot](openrouter-nano-pilot-2026-11-16/REPORT.md): the provider
  rejected the forced tool-choice value required by the structured-agent harness.
- [Aggregate-loop diagnostic](openrouter-aggregate-diagnostic-2026-11-16/REPORT.md):
  repeated string-None arguments exhausted the tool-call budget.
- [No-argument aggregate diagnostic](openrouter-aggregate-v3-2026-11-16/REPORT.md):
  retrieval worked, but the final answer still used an invalid account placeholder.
- [Validated-answer diagnostic](openrouter-aggregate-validated-2026-11-16/REPORT.md):
  structured validation feedback repaired the aggregate answer for both prompts.
- [Billing-verification abort](openrouter-availability-pilot-v2-2026-11-16.abort.json):
  the initial guard stopped on an unavailable duplicate generation receipt. The
  later implementation distinguishes that missing receipt from complete primary
  zero-cost/non-BYOK evidence.

Each completed comparison directory includes the full `report.json` and
`trials.jsonl`. The adjacent [index](index.json) summarizes counts. Private account
quota metadata, credential files, and local scratch scripts are not publication
artifacts.
