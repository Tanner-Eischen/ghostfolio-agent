"""Signed claims and configuration behavior, using no external services."""

from unittest.mock import AsyncMock

import pytest

from src.utils.config_store import get_verification_config_store
from src.verification.confidence import ConfidenceAssessment
from src.verification.fact_checker import FactChecker
from src.verification.pipeline import VerificationPipeline


@pytest.mark.asyncio
@pytest.mark.parametrize("claim", ["The return is -10 percent.", "The return is −10%.", "Loss: -$10"])
async def test_signed_loss_does_not_verify_against_positive_value(claim):
    result = await FactChecker().verify_claim(claim, {"return": 10})
    assert result.claimed_value == [-10.0]
    assert not result.is_accurate
    assert (await FactChecker().verify_claim(claim, {"return": -10})).is_accurate


@pytest.mark.asyncio
async def test_disabled_stages_are_not_run_and_confidence_is_unmeasured():
    pipeline = VerificationPipeline(config={"fact_checking": False, "hallucination_detection": False, "confidence_scoring": False})
    pipeline._run_fact_checks = AsyncMock()
    pipeline.fact_checker.extract_and_verify_citations = AsyncMock()
    pipeline.confidence_scorer.calculate_confidence = AsyncMock()
    report = await pipeline.verify("Hello", [{"example": 2}], "Hello")
    pipeline._run_fact_checks.assert_not_called()
    pipeline.fact_checker.extract_and_verify_citations.assert_not_called()
    pipeline.confidence_scorer.calculate_confidence.assert_not_called()
    assert report.confidence_score is None
    assert report.confidence_level == "NOT_SCORED"
    assert not report.passed


@pytest.mark.asyncio
async def test_saved_configuration_changes_apply_to_existing_pipeline():
    store = get_verification_config_store()
    store.update({"confidence_threshold": 10, "hitl_enabled": True})
    pipeline = VerificationPipeline()
    pipeline.confidence_scorer.calculate_confidence = AsyncMock(return_value=ConfidenceAssessment(
        score=50, level="LOW", data_completeness=50, tool_success_rate=50, grounding_score=50,
    ))
    assert not (await pipeline.verify("Hello", [], "Hi")).escalation.requires_escalation
    store.update({"confidence_threshold": 90})
    assert (await pipeline.verify("Hello", [], "Hi")).escalation.requires_escalation
    store.update({"hitl_enabled": False})
    report = await pipeline.verify("Hello", [], "Hi")
    assert not report.escalation.requires_escalation
    assert report.escalation.triggers  # Disabling review must not hide detection.


@pytest.mark.asyncio
async def test_eval_config_is_independent_of_saved_chat_config():
    get_verification_config_store().update({"confidence_scoring": True})
    pipeline = VerificationPipeline(config={"confidence_scoring": False})
    assert (await pipeline.verify("Hello", [], "Hi")).confidence_score is None


@pytest.mark.asyncio
async def test_inaccurate_signed_claim_fails_pipeline():
    report = await VerificationPipeline().verify("The return is -10 percent.", [{"return": 10}], "Return?")
    assert not report.passed


@pytest.mark.asyncio
async def test_decimal_loss_preserves_sign_through_sentence_extraction():
    report = await VerificationPipeline().verify("The return is -0.5 percent.", [{"return": 0.5}], "Return?")
    assert report.fact_check_results[0].claimed_value == [-0.5]
    assert not report.passed
