"""The finalizer must reference a real, current tool observation."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from langchain_core.messages import AIMessage

from evals.application.fixtures import providers
from src.agent.core import GhostfolioAgent
from src.verification.claims import render_claims
from tests.test_agent.test_session_regressions import LocalChatModel

HOLD = {
    "source": "portfolio_analysis",
    "field": "quantity",
    "unit": "shares",
    "value": 3,
    "symbol": "MSFT",
}
DATA = {
    "currency": "USD",
    "total_value": 30000,
    "holdings": [{"symbol": "MSFT", "quantity": 3, "value": 180}],
}


@pytest.mark.parametrize(
    "diff",
    [
        {"field": "total_value"},
        {"source": "market_data_lookup"},
        {"value": 1},
        {"unit": "USD"},
        {"symbol": "AAPL"},
        {"account_id": "other"},
        {"value": True},
        {"value": float("inf")},
        {"value": "3"},
        {"period": "YTD"},
        {"extra": "injected"},
    ],
)
def test_wrong_reference(diff):
    with pytest.raises(ValueError):
        render_claims({"claims": [{**HOLD, **diff}]}, [("portfolio_analysis", DATA)])


def test_freshness_and_ambiguity():
    claim = {
        "source": "market_data_lookup",
        "field": "price",
        "symbol": "MSFT",
        "value": 180,
        "unit": "USD",
    }
    quote = {
        "symbol": "MSFT",
        "price": 180,
        "currency": "USD",
        "last_updated": datetime.now(UTC).isoformat(),
    }
    out = [("market_data_lookup", {"data": [quote]})]
    assert render_claims({"claims": [claim]}, out)[1][0]["field"] == "data.MSFT.price"
    with pytest.raises(ValueError):
        render_claims({"claims": [claim]}, out + out)
    quote["last_updated"] = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    with pytest.raises(ValueError):
        render_claims({"claims": [claim]}, out)


@pytest.mark.parametrize("qty", [3, 99])
async def test_terminal_tool_rechecks_claim_and_restores_history(qty):
    model = LocalChatModel(
        responses=[
            AIMessage(content="", tool_calls=[dict(name="portfolio_analysis", args={}, id="read")]),
            AIMessage(
                content="",
                tool_calls=[
                    dict(
                        name="report_facts", args={"claims": [{**HOLD, "value": qty}]}, id="submit"
                    )
                ],
            ),
        ]
    )
    with (
        patch("src.agent.core.ChatOpenAI", return_value=model),
        providers({"positions": [("MSFT", 3, 60)]}),
    ):
        agent = GhostfolioAgent(enable_tracing=False, verification_config={})
        result = await agent.chat_with_context("How many MSFT shares do I own?")
        assert result["answer_format"] == ("structured" if qty == 3 else "rejected"), result
        assert result["verification_passed"] == (qty == 3)
        assert "99" not in result["message"]
        assert len(result["tool_calls"]) == 1
        if qty == 3:
            assert "3 shares" in result["message"]
            assert result["evidence_refs"][0]["field"] == "holdings.MSFT.quantity"
        saved = agent.get_session_history(result["session_id"])
        assert saved[-1].content == result["message"]
        assert all(
            call["name"] != "report_facts"
            for m in saved
            if isinstance(m, AIMessage)
            for call in m.tool_calls
        )
        assert "claims" not in str([getattr(m, "additional_kwargs", {}) for m in saved])
        trace = saved[-1].response_metadata["ghostfolio"]["execution"]
        assert trace == result["execution"]
        assert trace["model_calls"] == trace["missing_usage"] == 2
        assert trace["estimated_usd"] is None
        assert all("ms" in e and "args" not in e and "content" not in e for e in trace["events"])
        assert [e["name"] for e in trace["events"] if e["kind"] == "tool"] == [
            "portfolio_analysis",
            "report_facts",
        ]
        assert not any("99" in str(m.content) for m in saved if isinstance(m, AIMessage))
