"""Numeric claim units must follow the source field's documented representation."""

import pytest

from src.verification.fact_checker import FactChecker
from src.verification.pipeline import VerificationPipeline


@pytest.mark.parametrize("field", ["relative_change", "relativeChange", "annualizedReturn"])
@pytest.mark.parametrize("text", ["The return is 10%.", "The return is 10 percent."])
async def test_fractional_returns_are_compared_as_percentages(field, text):
    result = await FactChecker().verify_claim(text, {"performance": {field: 0.1}})
    assert result.is_accurate
    assert result.claimed_value == [10.0]


@pytest.mark.parametrize("text", ["Return is -10%.", "Return is −10 percent."])
async def test_wrong_sign_is_not_hidden_by_unit_conversion(text):
    result = await FactChecker().verify_claim(text, {"relative_change": 0.1})
    assert not result.is_accurate
    assert result.claimed_value == [-10.0]


async def test_negative_fraction_matches_negative_percentage():
    result = await FactChecker().verify_claim("Return is -10%.", {"relative_change": -0.1})
    assert result.is_accurate


@pytest.mark.parametrize("text", ["The value is $10.", "You own 10 shares."])
async def test_fraction_to_percent_conversion_cannot_verify_amount_or_quantity(text):
    result = await FactChecker().verify_claim(text, {"relative_change": 0.1})
    assert not result.is_accurate


@pytest.mark.parametrize("field", ["value", "price", "quantity"])
async def test_ordinary_fields_cannot_be_scaled_into_percentages(field):
    result = await FactChecker().verify_claim("Return is 10%.", {field: 0.1})
    assert not result.is_accurate


@pytest.mark.parametrize(
    "field", ["allocation_pct", "allocationPct", "change_percent", "percentage"]
)
async def test_percentage_point_fields_are_not_scaled_twice(field):
    checker = FactChecker()
    assert (await checker.verify_claim("Allocation is 10%.", {field: 10})).is_accurate
    assert not (await checker.verify_claim("Allocation is 1,000%.", {field: 10})).is_accurate


async def test_fraction_is_not_also_treated_as_percentage_points():
    result = await FactChecker().verify_claim("Return is 0.1%.", {"relative_change": 0.1})
    assert not result.is_accurate


@pytest.mark.parametrize("text", ["The risk score is 45 out of 100.", "The risk score is 45/100."])
async def test_known_score_scale_is_not_a_second_portfolio_claim(text):
    result = await FactChecker().verify_claim(text, {"risk_score": 45})
    assert result.is_accurate
    assert result.claimed_value == [45.0]


async def test_other_hundred_values_are_still_checked():
    result = await FactChecker().verify_claim(
        "The risk score is 45 and cash is $100.", {"risk_score": 45}
    )
    assert not result.is_accurate
    assert result.claimed_value == [45.0, 100.0]


async def test_explanatory_parentheses_do_not_make_positive_amount_negative():
    result = await FactChecker().verify_claim(
        "Allocation is 60% ($60,000).", {"allocation_pct": 60, "value": 60000}
    )
    assert result.is_accurate
    assert result.claimed_value == [60.0, 60000.0]


@pytest.mark.parametrize("text", ["Loss: -$10", "Loss: $-10", "Loss: −€10", "Loss: -£10"])
async def test_explicit_currency_sign_is_preserved(text):
    result = await FactChecker().verify_claim(text, {"value": 10})
    assert not result.is_accurate
    assert result.claimed_value == [-10.0]


async def test_citation_check_uses_same_percentage_conversion():
    result = await FactChecker().extract_and_verify_citations(
        "According to the data, return is 150%.", [{"relative_change": 1.5}]
    )
    assert result.verified_citations == 1
    assert result.unverified_claims == []


async def test_valid_percentage_survives_full_pipeline():
    report = await VerificationPipeline(config={"confidence_scoring": False}).verify(
        "Your return is 10%.", [{"relative_change": 0.1}], "What is my return?"
    )
    assert report.passed
    assert all(check.is_accurate for check in report.fact_check_results)


async def test_wrong_percentage_sign_fails_full_pipeline():
    report = await VerificationPipeline(config={"confidence_scoring": False}).verify(
        "Your return is -10%.", [{"relative_change": 0.1}], "What is my return?"
    )
    assert not report.passed


async def test_other_correct_numbers_do_not_hide_one_signed_contradiction():
    result = await FactChecker().verify_claim(
        "Values are 1, 2, 3, 4, and the return is -10%.",
        {"values": [1, 2, 3, 4], "relative_change": 0.1},
    )
    assert not result.is_accurate
    assert result.confidence == 80
