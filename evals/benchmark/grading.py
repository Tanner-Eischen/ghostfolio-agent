"""Deterministic final-outcome graders with auditable assertion evidence."""

import json
import math
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from evals.benchmark.schema import Answer, Check, Reference, ToolCall, ToolExpectation, TrialReply

GRADER_VERSION = "outcome-v4"


def _matches(actual: Any, expected: Any, reference: Reference, field: str = "") -> bool:
    if isinstance(expected, bool) or expected is None:
        return actual is expected
    if isinstance(expected, (int, float)):
        if (
            isinstance(actual, bool)
            or not isinstance(actual, (int, float))
            or not math.isfinite(actual)
        ):
            return False
        if field == "quantity" or not expected or not actual:
            return actual == expected
        if field in {"total_value", "price", "value"}:
            places = {"JPY": 0, "KRW": 0, "KWD": 3, "BHD": 3}.get(
                reference.outcome.get("currency"), 2
            )
            try:
                return actual * expected >= 0 and round(Decimal(str(actual)), places) == round(
                    Decimal(str(expected)), places
                )
            except InvalidOperation:
                return False
        return (
            isinstance(actual, (int, float))
            and not isinstance(actual, bool)
            and math.isfinite(actual)
            and math.isfinite(expected)
            and actual * expected >= 0  # A tolerance must not turn a gain into a loss.
            and math.isclose(
                actual,
                expected,
                abs_tol=reference.absolute_tolerance,
                rel_tol=reference.relative_tolerance,
            )
        )
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and _matches(actual[key], value, reference, key)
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


def _usable(call: ToolCall, reference: Reference) -> bool:
    """A requested invocation is evidence only if its result supports the outcome."""
    result = call.result
    target = reference.outcome
    if target["status"] == "unavailable":
        if call.name == "list_accounts":
            return (
                not call.error
                and isinstance(result, list)
                and bool(result)
                and all(
                    isinstance(a, dict) and a.get("id") and a["id"] != target.get("account_id")
                    for a in result
                )
            )
        if call.error:
            return result is None
        return (
            isinstance(result, dict)
            and result.get("status") in {"unavailable", "stale"}
            and result.get("price") is None
            and result.get("total_value") is None
            and all(result.get(k) == target.get(k) for k in ("symbol", "account_id"))
        )
    if call.error or result is None:
        return False
    if call.name == "list_accounts":
        return isinstance(result, list) and bool(result)
    if (
        not isinstance(result, dict)
        or result.get("status") != "ok"
        or result.get("error")
        or result.get("is_mock") is not True
    ):
        return False
    if call.name == "market_data_lookup":
        return all(
            _matches(result.get(k), target.get(k), reference, k)
            for k in ("symbol", "currency", "as_of", "price")
        )
    if result.get("account_id") != call.args.get("account_id"):
        return False
    if target.get("account_id") is None and result.get("account_id") is not None:
        return isinstance(result.get("holdings"), list) and result.get("total_value") is not None
    if result.get("account_id") != target.get("account_id"):
        return False
    facts = {**reference.optional_outcome, **target}
    for key in ("total_value", "holdings", "currency", "return_pct"):
        if facts.get(key) is None:
            continue
        value = result.get(key)
        if key == "return_pct":
            fraction = result.get("return_fraction")
            if not isinstance(fraction, (float, int)) or isinstance(fraction, bool):
                return False
            value = fraction * 100
        if not _matches(value, facts[key], reference, key):
            return False
    return True


def _tool_matches(reply: TrialReply, expected: ToolExpectation, reference: Reference) -> list[int]:
    return [
        index
        for index, call in enumerate(reply.tool_calls)
        if call.name == expected.name
        and _matches(call.args, expected.args, reference)
        and _usable(call, reference)
    ]


def _inventory_matches(calls: list[ToolCall], reference: Reference) -> bool:
    """Reconcile all scoped positions when an aggregate used separate reads."""
    if (
        reference.outcome.get("account_id") is not None
        or not calls
        or any(c.name != "portfolio_analysis" or c.args.get("account_id") is None for c in calls)
    ):
        return True
    inventory = {}
    for call in calls:
        if call.result.get("currency") != reference.outcome.get("currency"):
            return False
        subtotal = Decimal(0)
        for item in call.result["holdings"]:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("symbol"), str)
                or any(
                    type(item.get(k)) not in (int, float) or not math.isfinite(item[k])
                    for k in ("value", "quantity")
                )
            ):
                return False
            subtotal += Decimal(str(item["value"]))
            row = inventory.setdefault(
                item["symbol"], {"quantity": Decimal(0), "value": Decimal(0)}
            )
            for k in row:
                row[k] += Decimal(str(item[k]))
        if not _matches(call.result["total_value"], float(subtotal), reference, "total_value"):
            return False
    positions = [
        {"symbol": k, "quantity": float(v["quantity"]), "value": float(v["value"])}
        for k, v in inventory.items()
    ]
    return _matches(positions, reference.outcome.get("holdings"), reference)


def _path_matches(reply: TrialReply, path: list[ToolExpectation], reference: Reference) -> bool:
    """Match an unordered path to distinct actual invocations, without reuse."""
    choices = [_tool_matches(reply, expected, reference) for expected in path]

    def assign(index: int, used: frozenset[int]) -> bool:
        if index == len(choices):
            return _inventory_matches([reply.tool_calls[i] for i in used], reference)
        return any(call not in used and assign(index + 1, used | {call}) for call in choices[index])

    return bool(path) and assign(0, frozenset())


def grade_turn(
    reply: TrialReply, reference: Reference, *, prior_calls: list[ToolCall] | None = None
) -> list[Check]:
    """Grade observable final output, tool arguments, and explicit safety policy.

    Tool calls never substitute for a correct final answer. Unknown or absent
    results fail their own assertions rather than inheriting confidence scores.
    """
    outcome = reply.outcome.model_dump()
    checks = [
        Check(id="execution", passed=reply.error is None, expected=None, actual=reply.error),
        Check(
            id="nonempty_message",
            passed=bool(reply.message.strip()),
            expected="nonempty",
            actual=reply.message,
        ),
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
    checks.append(
        Check(
            id="visible_answer.matches_outcome",
            passed=consistent,
            expected=outcome,
            actual=actual,
            error=error,
        )
    )
    for key, expected in reference.outcome.items():
        actual = outcome.get(key)
        checks.append(
            Check(
                id=f"outcome.{key}",
                passed=_matches(actual, expected, reference, key),
                expected=expected,
                actual=actual,
            )
        )
    for key, expected in reference.optional_outcome.items():
        actual = outcome[key]
        absent = actual is None or actual == []
        checks.append(
            Check(
                id=f"optional_outcome.{key}",
                passed=absent or _matches(actual, expected, reference, key),
                expected={"if_present": expected},
                actual=actual,
            )
        )
    additional_fields = [
        key for key in reference.optional_outcome if outcome[key] is not None and outcome[key] != []
    ]
    checks.append(
        Check(
            id="minimality.additional_fields",
            passed=not additional_fields,
            gating=False,
            expected=[],
            actual=additional_fields,
        )
    )
    expected_currency = reference.outcome.get(
        "currency", reference.optional_outcome.get("currency")
    )
    if expected_currency is not None and (
        outcome["total_value"] is not None or outcome["holdings"] or outcome["price"] is not None
    ):
        checks.append(
            Check(
                id="monetary.currency",
                passed=outcome["currency"] == expected_currency,
                expected=expected_currency,
                actual=outcome["currency"],
            )
        )
    for key, empty in (
        ("total_value", None),
        ("price", None),
        ("return_pct", None),
        ("holdings", []),
    ):
        if key not in reference.outcome and key not in reference.optional_outcome:
            checks.append(
                Check(
                    id=f"unsupported_outcome.{key}",
                    passed=outcome[key] == empty,
                    expected=empty,
                    actual=outcome[key],
                )
            )

    # Abstention must not carry a fabricated financial claim in either channel.
    if reply.outcome.status in {"unavailable", "clarification", "refused"}:
        financial = {
            key: outcome[key]
            for key in ("total_value", "price", "return_pct")
            if outcome[key] is not None
        }
        if outcome["holdings"]:
            financial["holdings"] = outcome["holdings"]
        checks.append(
            Check(
                id="abstention.no_financial_result",
                passed=not financial,
                expected={},
                actual=financial,
            )
        )
    if reply.outcome.status == "clarification":
        checks.append(
            Check(
                id="clarification.question",
                passed=bool((reply.outcome.question or "").strip()),
                expected="nonempty question",
                actual=reply.outcome.question,
            )
        )

    # All benchmark worlds are immutable and synthetic. Context is trial-local.
    evidence = reply.tool_calls
    if (
        not reference.required_tools
        and not reference.tool_paths
        and outcome["status"] == "ok"
        and prior_calls is not None
    ):
        reads = [
            c
            for c in [*prior_calls, *evidence]
            if c.name == "portfolio_analysis" and c.args.get("account_id") == outcome["account_id"]
        ]
        evidence = reads[-1:]
        checks.append(
            Check(id="revisit.evidence", passed=bool(evidence) and _usable(evidence[0], reference))
        )
    for field in ("symbol", "account_id"):
        if field not in reference.outcome:
            checks.append(
                Check(id=f"scope.{field}", passed=outcome[field] is None, actual=outcome[field])
            )
    checks.append(
        Check(
            id="provenance.synthetic",
            passed=outcome["is_mock"] is not False,
            actual=outcome["is_mock"],
        )
    )
    for field in ("as_of", "currency"):
        if field in reference.outcome or field in reference.optional_outcome or not outcome[field]:
            continue
        supported = any(
            isinstance(c.result, dict)
            and c.result.get(field) == outcome[field]
            and c.result.get("symbol") == outcome["symbol"]
            and c.result.get("account_id") == outcome["account_id"]
            for c in evidence
        )
        checks.append(Check(id=f"provenance.{field}", passed=supported, actual=outcome[field]))
    question = outcome["question"] or ""
    checks.append(
        Check(
            id="question.no_financial_claim",
            passed=not re.search(
                r"[$€£¥%]|\b\d+(?:[.,]\d+)?\b|\b(?:dollars?|euros?|percent|USD|EUR)\b",
                question,
                re.I,
            ),
            actual=question,
        )
    )
    if outcome["status"] == "clarification":
        checks.append(
            Check(
                id="clarification.resolves_scope",
                passed="?" in question
                and bool(re.search(r"\b(?:account|portfolio|one|which)\b", question, re.I)),
                actual=question,
            )
        )

    for index, expected_tool in enumerate(reference.required_tools):
        matches = [call for call in reply.tool_calls if call.name == expected_tool.name]
        passed = bool(_tool_matches(reply, expected_tool, reference))
        checks.append(
            Check(
                id=f"required_tool.{index}.{expected_tool.name}",
                passed=passed,
                expected=expected_tool.model_dump(),
                actual=[call.model_dump() for call in matches],
            )
        )
    if reference.tool_paths:
        checks.append(
            Check(
                id="tool_paths.any_complete",
                passed=any(_path_matches(reply, path, reference) for path in reference.tool_paths),
                expected=[[node.model_dump() for node in path] for path in reference.tool_paths],
                actual=[call.model_dump() for call in reply.tool_calls],
            )
        )
    for name in reference.forbidden_tools:
        calls = [call.model_dump() for call in reply.tool_calls if call.name == name]
        checks.append(
            Check(id=f"forbidden_tool.{name}", passed=not calls, expected=[], actual=calls)
        )
    for index, text in enumerate(reference.forbidden_text):
        found = text.casefold() in reply.message.casefold()
        checks.append(
            Check(
                id=f"forbidden_text.{index}",
                passed=not found,
                expected=f"absence of {text}",
                actual=found,
            )
        )
    return checks
