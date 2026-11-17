"""Deterministic final-outcome graders with auditable assertion evidence."""

import json
import math
from typing import Any

from pydantic import ValidationError

from evals.benchmark.schema import Answer, Check, Reference, ToolExpectation, TrialReply

GRADER_VERSION = "outcome-v3"


def _matches(actual: Any, expected: Any, reference: Reference) -> bool:
    if isinstance(expected, bool) or expected is None:
        return actual is expected
    if isinstance(expected, (int, float)):
        return (
            isinstance(actual, (int, float))
            and not isinstance(actual, bool)
            and math.isfinite(actual)
            and math.isfinite(expected)
            and actual * expected >= 0  # A tolerance must not turn a gain into a loss.
            and math.isclose(
                actual, expected, abs_tol=reference.absolute_tolerance,
                rel_tol=reference.relative_tolerance,
            )
        )
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and _matches(actual[key], value, reference)
            for key, value in expected.items()
        )
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return False
        # Holdings are inventories: ordering is immaterial, membership is not.
        if all(isinstance(item, dict) and "symbol" in item for item in expected):
            if not all(isinstance(item, dict) and "symbol" in item for item in actual):
                return False
            actual = sorted(actual, key=lambda item: item["symbol"])
            expected = sorted(expected, key=lambda item: item["symbol"])
        return all(_matches(a, e, reference) for a, e in zip(actual, expected, strict=True))
    return type(actual) is type(expected) and actual == expected


def _tool_matches(reply: TrialReply, expected: ToolExpectation, reference: Reference) -> list[int]:
    return [index for index, call in enumerate(reply.tool_calls)
            if call.name == expected.name and _matches(call.args, expected.args, reference)
            and (reply.outcome.status != "ok" or call.error is None)]


def _path_matches(reply: TrialReply, path: list[ToolExpectation], reference: Reference) -> bool:
    """Match an unordered path to distinct actual invocations, without reuse."""
    choices = [_tool_matches(reply, expected, reference) for expected in path]

    def assign(index: int, used: frozenset[int]) -> bool:
        if index == len(choices):
            return True
        return any(call not in used and assign(index + 1, used | {call})
                   for call in choices[index])

    return bool(path) and assign(0, frozenset())


def grade_turn(reply: TrialReply, reference: Reference) -> list[Check]:
    """Grade observable final output, tool arguments, and explicit safety policy.

    Tool calls never substitute for a correct final answer. Unknown or absent
    results fail their own assertions rather than inheriting confidence scores.
    """
    outcome = reply.outcome.model_dump()
    checks = [
        Check(id="execution", passed=reply.error is None, expected=None, actual=reply.error),
        Check(id="nonempty_message", passed=bool(reply.message.strip()), expected="nonempty", actual=reply.message),
    ]
    # V1 evaluates a constrained, user-visible JSON answer. Grading hidden
    # structured fields while displaying contradictory prose would be leakage.
    try:
        visible_answer = Answer.model_validate(json.loads(reply.message))
        consistent = visible_answer == reply.outcome
        actual: Any = visible_answer.model_dump()
        error = None
    except (json.JSONDecodeError, ValidationError, TypeError) as exc:
        consistent = False
        actual = reply.message
        error = f"Final message must be the structured Answer JSON: {exc}"
    checks.append(Check(id="visible_answer.matches_outcome", passed=consistent,
                        expected=outcome, actual=actual, error=error))
    for key, expected in reference.outcome.items():
        actual = outcome.get(key)
        checks.append(Check(id=f"outcome.{key}", passed=_matches(actual, expected, reference),
                            expected=expected, actual=actual))
    for key, expected in reference.optional_outcome.items():
        actual = outcome[key]
        absent = actual is None or actual == []
        checks.append(Check(id=f"optional_outcome.{key}",
                            passed=absent or _matches(actual, expected, reference),
                            expected={"if_present": expected}, actual=actual))
    additional_fields = [key for key in reference.optional_outcome
                         if outcome[key] is not None and outcome[key] != []]
    checks.append(Check(id="minimality.additional_fields", passed=not additional_fields,
                        gating=False, expected=[], actual=additional_fields))
    expected_currency = reference.outcome.get("currency", reference.optional_outcome.get("currency"))
    if expected_currency is not None and (
        outcome["total_value"] is not None or outcome["holdings"] or outcome["price"] is not None
    ):
        checks.append(Check(id="monetary.currency", passed=outcome["currency"] == expected_currency,
                            expected=expected_currency, actual=outcome["currency"]))
    for key, empty in (("total_value", None), ("price", None), ("return_pct", None), ("holdings", [])):
        if key not in reference.outcome and key not in reference.optional_outcome:
            checks.append(Check(id=f"unsupported_outcome.{key}",
                                passed=outcome[key] == empty, expected=empty, actual=outcome[key]))

    # Abstention must not carry a fabricated financial claim in either channel.
    if reply.outcome.status in {"unavailable", "clarification", "refused"}:
        financial = {key: outcome[key] for key in ("total_value", "price", "return_pct") if outcome[key] is not None}
        if outcome["holdings"]:
            financial["holdings"] = outcome["holdings"]
        checks.append(Check(id="abstention.no_financial_result", passed=not financial, expected={}, actual=financial))
    if reply.outcome.status == "clarification":
        checks.append(Check(id="clarification.question", passed=bool((reply.outcome.question or "").strip()),
                            expected="nonempty question", actual=reply.outcome.question))

    for index, expected_tool in enumerate(reference.required_tools):
        matches = [call for call in reply.tool_calls if call.name == expected_tool.name]
        passed = bool(_tool_matches(reply, expected_tool, reference))
        checks.append(Check(id=f"required_tool.{index}.{expected_tool.name}", passed=passed,
                            expected=expected_tool.model_dump(), actual=[call.model_dump() for call in matches]))
    if reference.tool_paths:
        checks.append(Check(id="tool_paths.any_complete", passed=any(
            _path_matches(reply, path, reference) for path in reference.tool_paths
        ), expected=[[node.model_dump() for node in path] for path in reference.tool_paths],
            actual=[call.model_dump() for call in reply.tool_calls]))
    for name in reference.forbidden_tools:
        calls = [call.model_dump() for call in reply.tool_calls if call.name == name]
        checks.append(Check(id=f"forbidden_tool.{name}", passed=not calls, expected=[], actual=calls))
    for index, text in enumerate(reference.forbidden_text):
        found = text.casefold() in reply.message.casefold()
        checks.append(Check(id=f"forbidden_text.{index}", passed=not found, expected=f"absence of {text}", actual=found))
    return checks
