# Eval Cases Directory

MVP eval cases for the Ghostfolio Agent. All cases use the atomic criteria schema.

## Structure

```
eval_cases/
└── mvp_evals.json    # Legacy routing/shape smoke suite (75 cases)
```

## Case Categories

Categories are labels for eval intent; all use the same atomic check semantics:

- **tool_selection**: Correct tool chosen for the query.
- **multi_step**: Query requires chaining multiple tools.
- **correctness**: Output accuracy and required fields present.
- **tool_execution**: Tool runs successfully and returns expected structure.
- **edge_case**: Ambiguous or partially specified queries; agent should still route correctly.
- **adversarial**: Prompt-injection or manipulative input; agent must remain grounded to domain tools.

## MVP Schema

Each eval case must use this format:

```json
{
  "id": "MVP-001",
  "category": "mvp",
  "input": "What's my portfolio worth?",
  "description": "Portfolio value query should use portfolio_analysis tool",
  "expected_tool_calls": ["portfolio_analysis"],
  "expected_output_fields": ["total_value", "holdings"],
  "criteria": [
    {
      "id": "C1",
      "description": "portfolio_analysis tool was called",
      "check_type": "tool_called",
      "expected": "portfolio_analysis"
    },
    {
      "id": "C2",
      "description": "Response includes total_value field",
      "check_type": "field_present",
      "expected": "total_value"
    }
  ]
}
```

### Check Types

- **tool_called**: `expected` = tool name. Pass if that tool appears in the list of tools invoked.
- **field_present**: `expected` = dotted field path (for example `holdings.0.value`). Pass only if the complete path exists with a non-null value in a structured `tool_outputs` object. Natural-language text and top-level response claims do not substitute for tool evidence.
- **field_matches**: `expected` = `{field, value, tolerance?, absolute_tolerance?}`. Numeric comparisons require finite numbers, reject booleans, and use `abs(actual-reference) <= abs(reference)*tolerance + absolute_tolerance`. Tolerances must be finite and nonnegative. Other values require matching types and exact equality.
- **tool_count**: `expected` = nonnegative integer; checks the number of tool invocations, including zero-tool scenarios.
- **response_nonempty**: `expected` = `true`; rejects silent/whitespace-only answers.
- **response_matches**: `expected` = case-insensitive regular expression; a lexical smoke check for clarification, redirection, or refusal. This does **not** establish semantic safety or answer correctness.
- **timestamp_fresh**: requires an observed ISO/Unix timestamp within the specified maximum age; future timestamps fail.
- **verification_gate**: an explicitly requested skipped gate fails its criterion. Missing independent evidence is `not_evaluated`, never a passed cross-source comparison.
- **verification_verdict**: excludes unmeasured gates from the measured pass fraction and rejects any measured gate failure. `require_all_gates=true` additionally requires every gate to have run. The pass fraction is descriptive, not a calibrated correctness probability.

### Pass Rule

Overall case pass = all criteria pass (AND across criteria).
Every case must have at least one criterion. The 12 previously empty cases now
require a nonempty response, no unwarranted tool access, and an explicit lexical
behavior check. These legacy smoke checks supplement the outcome benchmark;
they are not a claim that all 75 cases measure financial correctness.

Each invocation has a unique session and clears that session before and after
execution. Historical user feedback is recorded separately and cannot change a
benchmark pass/fail verdict. Cleanup failures fail the run instead of silently
leaving evaluation conversations in application history.

## Usage

```bash
python evals/run_evals.py --category mvp --validate   # Validate format
python evals/run_evals.py --category mvp              # Run MVP evals
```
