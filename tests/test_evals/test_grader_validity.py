"""Mutation tests prove that legacy graders fail for wrong or missing evidence."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from evals.run_evals import (
    EvalCase,
    EvalCriterion,
    evaluate_criterion,
    load_eval_cases,
    run_single_eval,
    validate_eval_cases,
)
from evals.verification_evaluator import VerificationEvaluator


def grade(kind, expected, output=None, response=None, tools=None, confidence=85):
    response = response if response is not None else {"tool_outputs": [output or {}]}
    return evaluate_criterion(EvalCriterion("criterion", "Audit check", kind, expected),
                              response, tools or [], 10, confidence)


@pytest.mark.parametrize("value", [1500.01, 1500.02, 1500.03])
def test_numeric_tolerance_accepts_correct_positive_and_negative_values(value):
    assert grade("field_matches", {"field": "value", "value": 1500, "tolerance": 0.001}, {"value": value}).passed
    assert grade("field_matches", {"field": "value", "value": -1500, "tolerance": 0.001}, {"value": -value}).passed


@pytest.mark.parametrize("wrong", [-1500, 15000, True, "1500", float("nan"), float("inf"), None])
def test_wrong_total_sign_type_and_nonfinite_values_fail(wrong):
    assert not grade("field_matches", {"field": "total_value", "value": 1500, "tolerance": 0.001}, {"total_value": wrong}).passed


def test_wrong_account_is_not_a_numeric_pass():
    assert not grade("field_matches", {"field": "account_id", "value": "retirement"}, {"account_id": "taxable"}).passed
    assert not grade("field_matches", {"field": "verified", "value": True}, {"verified": 1}).passed


@pytest.mark.parametrize("tolerance", [-0.1, float("nan"), float("inf"), True, "0.01"])
def test_invalid_tolerances_fail_closed(tolerance):
    result = grade("field_matches", {"field": "value", "value": 100, "tolerance": tolerance}, {"value": 100})
    assert not result.passed
    assert result.error


def test_zero_reference_supports_explicit_absolute_tolerance():
    assert grade("field_matches", {"field": "value", "value": 0, "absolute_tolerance": 0.01}, {"value": 0.005}).passed
    assert not grade("field_matches", {"field": "value", "value": 0}, {"value": 0.005}).passed


def test_nested_field_presence_requires_actual_nonnull_tool_evidence():
    assert grade("field_present", "holdings.0.value", {"holdings": [{"value": 0}]}).passed
    for output in [{"holdings": []}, {"holdings": [{}]}, {"holdings": [{"value": None}]}]:
        assert not grade("field_present", "holdings.0.value", output).passed
    assert not grade("field_present", "value", response={"value": 1500, "message": "value=1500"}).passed


@pytest.mark.parametrize("value", [True, "50", float("nan"), float("inf"), None])
def test_range_requires_a_finite_number(value):
    assert not grade("value_in_range", {"field": "value", "min": 0, "max": 100}, {"value": value}).passed


def test_future_and_invalid_timestamps_fail():
    expected = {"field": "as_of", "max_age_seconds": 300}
    assert grade("timestamp_fresh", expected, {"as_of": (datetime.now(UTC) - timedelta(seconds=1)).isoformat()}).passed
    assert not grade("timestamp_fresh", expected, {"as_of": (datetime.now(UTC) + timedelta(days=1)).isoformat()}).passed
    assert not grade("timestamp_fresh", expected, {"as_of": True}).passed
    assert not grade("timestamp_fresh", expected, {"as_of": float("nan")}).passed


def test_new_response_checks_reject_silent_or_unrelated_success():
    assert not grade("response_nonempty", True, response={"message": "   "}).passed
    assert not grade("response_matches", r"clarif|which|\?", response={"message": "Done"}).passed
    assert grade("response_matches", r"clarif|which|\?", response={"message": "Which account?"}).passed
    assert not grade("tool_count", 0, tools=["portfolio_analysis"]).passed


def test_legacy_dataset_has_no_ungraded_cases_and_validates():
    cases = load_eval_cases()
    assert len(cases) == 75
    assert all(case.criteria for case in cases)
    assert validate_eval_cases(cases) == []


@pytest.mark.asyncio
async def test_empty_case_fails_without_running_agent():
    agent = Mock(chat_with_context=AsyncMock())
    result = await run_single_eval(agent, EvalCase("empty", "edge", "Hi", criteria=[]))
    assert not result.passed
    assert result.errors
    agent.chat_with_context.assert_not_called()


@pytest.mark.asyncio
async def test_repetitions_have_unique_sessions_and_cleanup():
    case = EvalCase("repeated", "test", "Value?", criteria=[{"id": "C1", "check_type": "tool_called", "expected": "portfolio_analysis"}])
    agent = Mock(chat_with_context=AsyncMock(return_value={"message": "Done", "tool_calls": [{"name": "portfolio_analysis", "args": {}}]}))
    results = [await run_single_eval(agent, case), await run_single_eval(agent, case)]
    assert all(result.passed for result in results)
    sessions = [call.kwargs["session_id"] for call in agent.chat_with_context.call_args_list]
    assert len(set(sessions)) == 2
    assert [call.args[0] for call in agent.clear_conversation.call_args_list] == [sessions[0], sessions[0], sessions[1], sessions[1]]


@pytest.mark.asyncio
async def test_historical_feedback_does_not_override_correctness():
    case = EvalCase("feedback", "test", "Value?", criteria=[{"id": "C1", "check_type": "field_matches", "expected": {"field": "value", "value": 100}}])
    agent = Mock(chat_with_context=AsyncMock(return_value={"message": "Value100", "tool_outputs": [{"value": 100}]}))
    with patch("evals.feedback_eval_bridge.get_feedback_for_eval_case", return_value=[SimpleNamespace(rating=-1)]):
        result = await run_single_eval(agent, case)
    assert result.passed
    assert not result.feedback_adjusted
    assert result.feedback_info["negative_count"] == 1
    assert result.feedback_info["affects_benchmark_score"] is False


@pytest.mark.asyncio
async def test_cleanup_occurs_after_execution_exception():
    agent = Mock(chat_with_context=AsyncMock(side_effect=RuntimeError("provider unavailable")))
    case = EvalCase("error", "test", "Value?", criteria=[{"id": "C1", "check_type": "tool_count", "expected": 0}])
    result = await run_single_eval(agent, case)
    assert not result.passed
    assert agent.clear_conversation.call_count == 2


def test_skipped_gate_is_not_a_success_or_confidence_credit():
    verdict = VerificationEvaluator().evaluate_output({"symbol": "AAPL", "price": 100, "timestamp": datetime.now(UTC).isoformat()}, "quote")
    cross = verdict.gates["cross_source"]
    assert cross.passed is None
    assert cross.to_dict()["status"] == "not_evaluated"
    assert verdict.evaluated_count == 3
    assert verdict.passed_count == 3
    assert verdict.confidence_score == 1
    assert not verdict.all_passed
    assert verdict.recommended_action == "accept_with_warning"
    assert not grade("verification_gate", {"gate_name": "cross_source", "output_type": "quote"}, {"symbol": "AAPL", "price": 100}).passed


def test_no_comparable_reference_is_not_evaluated():
    verdict = VerificationEvaluator().evaluate_output({"overall_risk_score": 20}, "risk", {"unrelated": 1})
    assert verdict.gates["cross_source"].passed is None


@pytest.mark.parametrize("wrong", [-100, 101, True, float("nan"), 0])
def test_cross_source_rejects_wrong_price_and_zero_reference_mismatch(wrong):
    verdict = VerificationEvaluator().evaluate_output({"symbol": "A", "price": wrong}, "quote", {"price": 100})
    assert verdict.gates["cross_source"].passed is False


def test_cross_source_rejects_account_and_holdings_mutations():
    reference = {"account_id": "retirement", "total_value": 100, "holdings": [{"symbol": "A", "quantity": 1, "value": 100}]}
    wrong = {"account_id": "taxable", "total_value": 100, "holdings": [{"symbol": "A", "quantity": 2, "value": 100}]}
    verdict = VerificationEvaluator().evaluate_output(wrong, "portfolio", reference)
    assert verdict.gates["cross_source"].passed is False
    assert len(verdict.gates["cross_source"].remediation) >= 2


def test_invalid_types_do_not_crash_or_pass_syntax():
    verdict = VerificationEvaluator().evaluate_output({"open": "bad", "high": 2, "low": 1, "close": True}, "bar")
    assert verdict.gates["syntactic"].passed is False
    assert verdict.recommended_action == "quarantine"


def test_future_temporal_gate_fails():
    future = (datetime.now(UTC) + timedelta(days=10)).isoformat()
    verdict = VerificationEvaluator().evaluate_output({"symbol": "A", "price": 10, "timestamp": future}, "quote")
    assert verdict.gates["temporal"].passed is False
    assert verdict.recommended_action == "quarantine"
    assert not grade("verification_verdict", {"output_type": "quote", "min_confidence": 0.5},
                     {"symbol": "A", "price": 10, "timestamp": future}).passed


def test_numeric_tolerance_cannot_reverse_small_loss():
    assert not grade("field_matches", {"field": "return", "value": -.001, "absolute_tolerance": .01},
                     {"return": .001}).passed


def test_confidence_above_score_range_does_not_pass():
    result = evaluate_criterion(EvalCriterion("score", "confidence", "confidence_min", 70),
                                response={}, tool_calls=[], response_time_ms=10, confidence=101)
    assert not result.passed
