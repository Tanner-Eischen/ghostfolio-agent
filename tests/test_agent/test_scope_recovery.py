"""An explicit missing account and a model's spurious null must remain distinct."""

from unittest.mock import patch, AsyncMock

import pytest
from langchain_core.messages import AIMessage

from evals.application.fixtures import providers
from src.agent.core import GhostfolioAgent
from src.api.ghostfolio import GhostfolioClient
from src.utils import usage_tracker
from tests.test_agent.test_session_regressions import LocalChatModel


def null_model():
    return LocalChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "portfolio_analysis",
                        "args": {"account_id": "null", "timeframe": "YTD"},
                        "id": "read",
                    }
                ],
            ),
            AIMessage(content="I have no connection."),
        ]
    )


@pytest.mark.parametrize(
    "message,answer",
    [
        ("What is my total portfolio value? Give the total and its currency only.", "USD 240.00"),
        ("How many shares of MSFT do I own?", "6 shares of MSFT"),
    ],
)
async def test_explicit_portfolio_is_recovered(message, answer):
    with (
        patch("src.agent.core.ChatOpenAI", return_value=null_model()),
        providers({"positions": [("MSFT", 6, 40)], "change": 0.01}),
    ):
        agent = GhostfolioAgent(enable_tracing=False, verification_config={})
        response = await agent.chat_with_context(message)
        assert response["answer_format"] == "recovered", response
        assert answer in response["message"] and response["verification_passed"]
        assert response["tool_outputs"][0]["error"] == "account_required"
        assert response["tool_calls"][-1]["input"] == {}
        assert response["evidence_refs"][0]["result_index"] == 1
        assert agent.get_session_history(response["session_id"])[-1].content == response["message"]


@pytest.mark.parametrize(
    "message",
    [
        "What is my retirement portfolio worth?",
        "How many shares of MSFT do I own in my IRA?",
        "What is my portfolio worth as of last December?",
        "Give the balance of account_id=abc.",
    ],
)
async def test_never_broaden_a_scoped_request(message):
    read = AsyncMock(side_effect=AssertionError("scope was widened"))
    with (
        patch("src.agent.core.ChatOpenAI", return_value=null_model()),
        patch.object(GhostfolioClient, "get_portfolio", read),
    ):
        agent = GhostfolioAgent(enable_tracing=False, verification_config={})
        response = await agent.chat_with_context(message)
        read.assert_not_awaited()
        assert response["answer_format"] != "recovered"


def test_trace_cost_sums_calls_and_marks_missing_usage():
    for _ in range(2):
        usage_tracker.log_usage(100, 25, run_id="turn")
    assert usage_tracker.get_cost_by_run_id("turn") == pytest.approx(0.00006)
    usage_tracker.log_usage(0, 0, run_id="turn", metadata={"token_usage_missing": True})
    assert usage_tracker.get_cost_by_run_id("turn") is None
