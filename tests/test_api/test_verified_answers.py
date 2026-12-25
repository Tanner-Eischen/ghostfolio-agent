"""Exercise the production graph, tool serialization, API, and reloaded history offline."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from langchain_core.messages import AIMessage

from src.agent.core import GhostfolioAgent
from src.api import routes
from src.api.ghostfolio import GhostfolioClient
from tests.test_agent.test_session_regressions import LocalChatModel


@pytest.fixture
def providers(monkeypatch):
    portfolio = {
        "currency": "USD",
        "totalValue": 1910,
        "is_mock": True,
        "holdings": [
            {"symbol": "MSFT", "value": 800, "quantity": 2, "allocationPct": 800 / 19.1},
            {"symbol": "AAPL", "value": 1110, "quantity": 6, "allocationPct": 1110 / 19.1},
        ],
    }
    monkeypatch.setattr(GhostfolioClient, "get_portfolio", AsyncMock(return_value=portfolio))
    monkeypatch.setattr(
        GhostfolioClient,
        "get_performance",
        AsyncMock(return_value={"relativeChange": -0.125, "timeframe": "YTD"}),
    )
    quotes = [
        {
            "symbol": s,
            "price": p,
            "currency": "USD",
            "is_mock": True,
            "last_updated": datetime.now(UTC).isoformat(),
        }
        for s, p in [("AAPL", 185), ("MSFT", 400)]
    ]
    monkeypatch.setattr(
        "src.api.yahoo_finance.YahooFinanceClient.get_quote", AsyncMock(return_value=quotes)
    )
    return portfolio


@pytest.mark.parametrize(
    "tool,query,answer,expected",
    [
        (
            "portfolio_analysis",
            "What's my portfolio worth?",
            "Your demo portfolio total is $1,910.",
            True,
        ),
        (
            "portfolio_analysis",
            "What's my portfolio worth?",
            "Your demo portfolio total is $1,110.",
            False,
        ),
        (
            "portfolio_analysis",
            "What's my portfolio worth?",
            "Your demo portfolio total is €1,910.",
            False,
        ),
        ("portfolio_analysis", "What's my portfolio worth?", "Thanks for asking!", False),
        ("portfolio_analysis", "What's my portfolio worth?", "Your balance is $9,999.", False),
        ("portfolio_analysis", "My YTD return?", "Your YTD return is 12.5%.", False),
        ("portfolio_analysis", "My YTD return?", "Your YTD return is -12.5%.", True),
        (
            "market_data_lookup",
            "AAPL and MSFT prices?",
            "Demo AAPL is $185 and MSFT is $400.",
            True,
        ),
        (
            "market_data_lookup",
            "AAPL and MSFT prices?",
            "Demo AAPL is $400 and MSFT is $185.",
            False,
        ),
    ],
)
async def test_chat_checks_visible_answer_and_saved_history(
    api_credentials, providers, tool, query, answer, expected
):
    args = {"symbols": ["AAPL", "MSFT"]} if tool == "market_data_lookup" else {}
    model = LocalChatModel(
        responses=[
            AIMessage(content="", tool_calls=[{"name": tool, "args": args, "id": "lookup"}]),
            AIMessage(content=answer),
        ]
    )
    with patch("src.agent.core.ChatOpenAI", return_value=model):
        agent = GhostfolioAgent(enable_tracing=False)
        with patch.object(routes, "get_agent", return_value=agent):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=routes.app),
                base_url="http://test",
                headers=api_credentials,
            ) as client:
                r = await client.post("/chat", json={"message": query})
                r.raise_for_status()
                result = r.json()
        assert result["verification_passed"] is expected, result
        if expected:
            assert answer in result["response"]
            assert "demo" in result["response"].lower()
        else:
            assert answer not in result["response"]
            assert result["escalation_triggers"]
        if args:
            assert [q["price"] for q in result["tool_outputs"][0]["data"]] == [185, 400]
        restored = GhostfolioAgent(enable_tracing=False).get_session_history(result["session_id"])[
            -1
        ]
        assert restored.content == result["response"]
        assert restored.response_metadata["ghostfolio"]["verification_passed"] is expected


async def test_summary_preserves_sign_units_and_ranking(providers):
    with patch.object(routes, "get_agent", return_value=None):
        result = await routes.get_portfolio_summary()
    assert (result.total_value, result.performance_ytd) == (1910, -12.5)
    assert result.top_holdings[0]["symbol"] == "AAPL"
    assert result.currency == "USD" and result.is_mock


async def test_market_route_returns_typed_observation(api_credentials, providers):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=routes.app),
        base_url="http://test",
        headers=api_credentials,
    ) as client:
        response = await client.get("/market/AAPL")
        response.raise_for_status()
        point = response.json()
        assert point["symbol"] == "AAPL" and point["price"] == 185
        assert point["currency"] == "USD" and point["is_mock"] and point["last_updated"]


async def test_intermediate_draft_is_absent_from_history(api_credentials, providers):
    model = LocalChatModel(
        responses=[
            AIMessage(
                content="Unverified $9,999.",
                tool_calls=[{"name": "portfolio_analysis", "args": {}, "id": "lookup"}],
            ),
            AIMessage(content="Portfolio total is USD 1910."),
        ]
    )
    with patch("src.agent.core.ChatOpenAI", return_value=model):
        agent = GhostfolioAgent(enable_tracing=False)
        with patch.object(routes, "get_agent", return_value=agent):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=routes.app),
                base_url="http://test",
                headers=api_credentials,
            ) as client:
                result = (
                    await client.post("/chat", json={"message": "My portfolio value?"})
                ).json()
                history = (await client.get(f"/sessions/{result['session_id']}")).json()
                assert history["message_count"] == 2
                assert history["messages"][-1]["content"] == result["response"]
                assert "9,999" not in str(history)
