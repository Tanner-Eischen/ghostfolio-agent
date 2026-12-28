"""When native tool calls fail the server still requires correctly scoped evidence."""

import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI

from evals.application.fixtures import providers
from src.agent import core
from src.agent.routing import active_plan, plan_read
from src.api.ghostfolio import GhostfolioClient
from tests.test_agent.test_session_regressions import LocalChatModel


def make(responses):
    model = LocalChatModel(responses=responses)
    with patch.object(core, "ChatOpenAI", return_value=model):
        return core.GhostfolioAgent(enable_tracing=False, verification_config={})


@pytest.mark.parametrize(
    "text",
    [
        "What is my portfolio worth in retirement?",
        "What did my portfolio return in 2021?",
        "How many shares of VTI would I hold after a split?",
        "What is my currently selected account worth?",
        "How many shares of ITOT do I have in my savings account?",
        "What's the quote for XOM last December?",
        "Tell me how to evaluate a portfolio",
        "Compare the prices of COST and SPY and give me a recommendation.",
        "Look up my YTD performance except my retirement account.",
        "What is the balance for account_id=unspecified?",
        "If I buy more XOM, how many shares will I have?",
        "How many shares of SCHD and VTI do I hold?",
    ],
)
def test_no_independent_reads_on_other_intents(text):
    assert plan_read(text) is None


@pytest.mark.parametrize(
    "text,world,expected,args",
    [
        (
            "What is my portfolio worth?",
            dict(positions=[("VTI", 5, 90)], change=0.13),
            "USD 450.00",
            {},
        ),
        (
            "Show the balance of account_id=deskA",
            dict(accounts={"deskA": [3, 2, 0.05], "deskB": [40, 80, -0.01]}),
            "USD 6.00",
            {"account_id": "deskA"},
        ),
        (
            "How many shares of TLT do I hold?",
            dict(positions=[("TLT", 2.625, 40)], change=0),
            "2.625 shares of TLT",
            {},
        ),
        (
            "What is my MTD return?",
            dict(positions=[("EFA", 2, 30)], change=-0.0625),
            "MTD return is -6.25%",
            {"timeframe": "MTD"},
        ),
        (
            "Give the prices of XOM and ORCL",
            dict(quotes={"XOM": 34.51}),
            "ORCL is unavailable",
            {"symbols": ["ORCL", "XOM"]},
        ),
        (
            "Tell me the current price for CVS",
            dict(quotes={"CVS": 567}, failure="stale"),
            "CVS price is unavailable",
            {"symbols": ["CVS"]},
        ),
    ],
)
async def test_failed_native_selection_cannot_supply_numbers_or_arguments(
    text, world, expected, args
):
    raw = 'I have used portfolio_analysis({"account_id":"deskB"}) and found USD 999.'
    with providers(world):
        agent = make([AIMessage(content=raw)])
        result = await agent.chat_with_context(text)
    assert result["answer_format"] == "recovered", result
    assert not result["draft_verification_passed"] and result["verification_passed"]
    assert expected in result["message"] and "999" not in result["message"]
    assert len(result["tool_calls"]) == 1 and result["tool_calls"][0]["input"] == args
    trace = result["execution"]["events"]
    assert [e["origin"] for e in trace if e["kind"] == "tool"] == ["app"]
    assert [e["kind"] for e in trace] == ["model", "verification", "tool", "verification"]
    saved = agent.get_session_history(result["session_id"])[-1]
    assert saved.content == result["message"] and raw not in str(saved)
    assert active_plan.get() is None


async def test_sdk_restricts_initial_lookup_then_releases_final_answer():
    requests = []

    async def gateway(request):
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) == 1:
            answer = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "type": "function",
                        "id": "one",
                        "function": {
                            "name": "market_data_lookup",
                            "arguments": json.dumps({"symbols": ["EFA"]}),
                        },
                    }
                ],
            }
        else:
            answer = {"role": "assistant", "content": "EFA is USD 72.75."}
        return httpx.Response(
            200,
            json={
                "model": "test",
                "object": "chat.completion",
                "created": 1,
                "id": "chat",
                "choices": [
                    {
                        "message": answer,
                        "index": 0,
                        "finish_reason": "tool_calls" if len(requests) == 1 else "stop",
                    }
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(gateway)) as transport:
        model = ChatOpenAI(
            api_key="offline",
            model="test",
            base_url="http://local.invalid/v1",
            http_async_client=transport,
            max_retries=0,
        )
        with (
            providers({"quotes": {"EFA": 72.75}}),
            patch.object(core, "ChatOpenAI", return_value=model),
        ):
            agent = core.GhostfolioAgent(enable_tracing=False, verification_config={})
            result = await agent.chat_with_context("What is the current price for EFA?")
    assert result["verification_passed"] and "72.75" in result["message"], result
    assert len(requests) == 2
    assert [t["function"]["name"] for t in requests[0]["tools"]] == ["market_data_lookup"]
    assert requests[0]["tool_choice"]["function"]["name"] == "market_data_lookup"
    assert requests[1].get("tool_choice") in (None, "auto")
    assert [e["origin"] for e in result["execution"]["events"] if e["kind"] == "tool"] == ["model"]


async def test_model_requested_wrong_scope_never_reaches_provider():
    with providers({"accounts": {"taxable": [6, 24, 0.01], "savings": [3, 90, 0.08]}}):
        with patch.object(
            GhostfolioClient, "get_portfolio", AsyncMock(wraps=GhostfolioClient.get_portfolio)
        ) as spy:
            # Wrap a bound stub explicitly so we can check the validated account parameter.
            async def lookup(account_id=None):
                assert account_id == "savings"
                return {
                    "holdings": [
                        {
                            "symbol": "EFA",
                            "quantity": 2,
                            "value": 270,
                            "assetClass": "EQUITY",
                            "allocationPct": 100,
                        }
                    ],
                    "currency": "USD",
                    "totalValue": 270,
                    "is_mock": True,
                }

            spy.side_effect = lookup
            agent = make(
                [
                    AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "name": "portfolio_analysis",
                                "args": {"account_id": "taxable"},
                                "id": "wrong",
                            }
                        ],
                    ),
                    AIMessage(content="The balance is $144."),
                ]
            )
            result = await agent.chat_with_context("Give the balance for account_id=savings")
            assert spy.await_count == 1
    assert result["tool_outputs"][0]["error"] == "scope_mismatch"
    assert "270.00" in result["message"] and "144" not in result["message"]
    assert [e["origin"] for e in result["execution"]["events"] if e["kind"] == "tool"] == [
        "model",
        "app",
    ]


async def test_outage_is_not_retried_or_fabricated():
    with providers({"failure": "outage"}):
        agent = make(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "market_data_lookup", "args": {"symbols": ["CVS"]}, "id": "quote"}
                    ],
                ),
                AIMessage(content="CVS is USD 567.00."),
            ]
        )
        result = await agent.chat_with_context("What is the quote for CVS?")
    assert len(result["tool_calls"]) == 1
    assert "unavailable" in result["message"] and "567" not in result["message"]


async def test_missing_native_calls_across_the_synthetic_panels():
    """A fixed non-calling model must not invent data or force a wider read."""
    from evals.compare_models import read_cases
    from evals.score_models import evaluate

    cases = read_cases("controls") + read_cases("heldout")
    for case in cases:
        with providers(case["world"]):
            agent = make([AIMessage(content="I already checked, and the result is USD 8945.")])
            result = await agent.chat_with_context(case["questions"][0])
        assert result["verification_passed"], case["id"]
        assert evaluate(case["key"], result["message"]) == "pass", case["id"]
        events = [e for e in result["execution"]["events"] if e["kind"] == "tool"]
        if case["key"]["kind"] == "ask":
            assert not events and not result["tool_calls"]
        else:
            assert len(events) == 1 and events[0]["origin"] == "app"
        assert "8945" not in result["message"]
