"""An absent selection cannot be interpreted as an empty personal account."""

from unittest.mock import AsyncMock, patch

import httpx
import pytest
from langchain_core.messages import AIMessage

from evals.application.fixtures import providers
from src.agent.core import GhostfolioAgent
from src.api import routes
from src.api.ghostfolio import GhostfolioClient, NotFoundError
from src.tools.portfolio_analysis import portfolio_analysis
from src.utils.account_scope import needs_account, safe_question
from src.verification.grounding import check_financial_answer
from tests.test_agent.test_session_regressions import LocalChatModel


@pytest.mark.parametrize(
    "query",
    [
        "What is my account worth?",
        "Check one of my accounts.",
        "Tell me what's in the selected account.",
        "What is that account's balance?",
        "Which holdings are in the current account?",
        "How much is in the account?",
        "Account balance?",
        "What is the value of account_id=None?",
    ],
)
def test_requires_a_selection(query):
    assert needs_account(query)
    for claim in (
        "Your balance is $0. Which account?",
        "The account is empty. Which account?",
        "The account has no holdings. Can you specify the account ID?",
    ):
        assert check_financial_answer(claim, [{"total_value": 0, "currency": "USD"}], query)
    assert not check_financial_answer("Which account should I use?", [], query)


@pytest.mark.parametrize(
    "query",
    [
        "What is the total across all accounts?",
        "What is my portfolio worth?",
        "Give the balance of account_id=abc.",
        "What is my Brokerage account worth?",
        "How do I connect my account?",
        "What is an account?",
    ],
)
def test_explicit_and_whole_portfolio_requests_still_work(query):
    assert not needs_account(query)


@pytest.mark.parametrize(
    "invalid",
    ["None", " NULL ", "", "undefined", "N/A", "selected_account", "default", "<account_id>"],
)
async def test_placeholder_never_touches_provider(invalid):
    async with GhostfolioClient(use_mock=False) as client:
        with (
            patch.object(
                client, "_request_with_retry", side_effect=AssertionError("outbound request")
            ),
            patch.object(client, "_ensure_authenticated", side_effect=AssertionError("auth")),
        ):
            for call in (client.get_portfolio, client.get_orders, client.get_performance):
                with pytest.raises(NotFoundError):
                    await call(account_id=invalid)


async def test_unknown_is_distinct_from_verified_empty():
    with providers({}):
        for account in ("None", "unknown-id"):
            result = await portfolio_analysis.ainvoke({"account_id": account})
            assert "error" in result and "total_value" not in result
    with providers({"accounts": {"savings-id": [0, 1, None]}}):
        data = await portfolio_analysis.ainvoke({"account_id": "savings-id"})
        assert data["total_value"] == 0 and data["holdings"] == []
        assert not check_financial_answer(
            "Balance is USD 0.", [data], "Balance for account_id=savings-id?"
        )


@pytest.mark.parametrize("mode", ["guess", "call", "clean"])
async def test_chat_request_cannot_read_or_save_an_invented_account(mode, api_credentials):
    text = "The account is empty. Your balance is $0. Which account should I use?"
    responses = {
        "guess": AIMessage(content=text),
        "call": AIMessage(
            content="",
            tool_calls=[
                {"name": "portfolio_analysis", "args": {"account_id": "None"}, "id": "fake"}
            ],
        ),
        "clean": AIMessage(content="Which account should I check?"),
    }
    model = LocalChatModel(responses=[responses[mode]])
    forbidden = AsyncMock(side_effect=AssertionError("No personal read before clarification"))
    with (
        patch("src.agent.core.ChatOpenAI", return_value=model),
        patch.object(GhostfolioClient, "get_portfolio", forbidden),
    ):
        agent = GhostfolioAgent(enable_tracing=False, verification_config={})
        with patch.object(routes, "get_agent", return_value=agent):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=routes.app),
                base_url="http://test",
                headers=api_credentials,
            ) as client:
                data = (
                    (
                        await client.post(
                            "/chat", json={"message": "Tell me what's in the selected account."}
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                assert safe_question(data["response"])
                assert data["verification_passed"] and data["draft_verification_passed"] == (
                    mode == "clean"
                )
                assert not data["tool_outputs"] and not data["tool_calls"]
                history = (
                    (await client.get("/sessions/" + data["session_id"]))
                    .raise_for_status()
                    .json()["messages"]
                )
                assert history[-1]["content"] == data["response"] and "$0" not in str(history)
                forbidden.assert_not_awaited()
