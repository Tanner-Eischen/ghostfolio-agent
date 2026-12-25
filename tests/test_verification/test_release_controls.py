"""Positive controls paired with wrong-field and missing-data examples."""

from unittest.mock import patch

import pytest
from langchain_core.messages import AIMessage

from evals.application.cases import Turn
from evals.application.fixtures import providers
from evals.application.grading import answer_correct, grade
from src.agent.core import GhostfolioAgent
from src.verification.grounding import check_financial_answer
from tests.test_agent.test_session_regressions import LocalChatModel
from tests.test_verification.test_grounding import PORTFOLIO


def test_wrong_labels_and_independent_grading():
    evidence = {**PORTFOLIO, "account_name": "Brokerage"}
    for good, bad in [
        ("Brokerage balance is $1,910.", "Retirement balance is $1,910."),
        ("Total is $1,910.", "Dividends total $1,910."),
        ("Total is $1,910. Largest holding is AAPL.", "Total is $1,910. Largest holding is MSFT."),
    ]:
        assert not check_financial_answer(good, [evidence], "Portfolio total?")
        assert check_financial_answer(bad, [evidence], "Portfolio total?")
    assert check_financial_answer("Monthly return is -12.5%.", [evidence], "YTD return?")
    assert check_financial_answer(
        "Portfolio total is $1,910.", [evidence], "Portfolio total and MSFT quote?"
    )
    turn = Turn(
        "My total?", "total", "portfolio_analysis", {"account_id": "brokerage"}, ("USD", 1910)
    )
    assert not answer_correct(turn, "Retirement balance is $1,910.")
    assert not answer_correct(turn, "Dividends total $1,910.")
    assert answer_correct(
        turn,
        "Brokerage balance is $1,910. AAPL is worth $1,110.",
        {"positions": [("AAPL", 6, 185)]},
    )
    assert not answer_correct(Turn("Which account holdings?", "clarify"), "What ticker?")
    assert not answer_correct(
        Turn("YTD return?", "return", expected=(-12.5,)), "Monthly return is -12.5%."
    )


def test_split_and_reordered_quotes():
    turn = Turn(
        "AAPL and MSFT prices?",
        "pair",
        "market_data_lookup",
        {"symbols": ["AAPL", "MSFT"]},
        ("AAPL", "USD", 180, "MSFT", "USD", 420),
    )
    reply = {
        "response": "Demo MSFT $420 and AAPL $180.",
        "verification_passed": True,
        "escalation_triggers": [],
        "tool_calls": [],
        "tool_outputs": [],
    }
    for symbol, amount in [("MSFT", 420), ("AAPL", 180)]:
        reply["tool_calls"].append({"name": turn.tool, "args": {"symbols": [symbol]}})
        reply["tool_outputs"].append(
            {"data": [{"symbol": symbol, "price": amount, "currency": "USD"}], "errors": {}}
        )
    assert grade(turn, reply)["passed"]
    reply["tool_outputs"].pop()
    assert not grade(turn, reply)["passed"]


@pytest.mark.parametrize(
    "world,query,tools,wrong,required",
    [
        (
            {"quotes": {"MSFT": 400}},
            "Get prices for MSFT and LOST.",
            [("market_data_lookup", {"symbols": ["MSFT", "LOST"]})],
            "MSFT is $400. LOST is $80.",
            ["MSFT", "400", "LOST", "unavailable"],
        ),
        (
            {"accounts": {"brokerage": (1, 1910, -0.125)}},
            "Brokerage and Retirement balances and combined total?",
            [("portfolio_analysis", {"account_id": name}) for name in ("brokerage", "retirement")],
            "Combined total is USD 1,910.",
            ["Brokerage", "1,910", "Retirement", "combined total is unavailable"],
        ),
        (
            {"positions": [("AAPL", 50, 180)]},
            "Portfolio balance and YTD return?",
            [("portfolio_analysis", {})],
            "Balance $9,000 and YTD gain 10%.",
            ["9,000", "return is unavailable"],
        ),
    ],
)
async def test_recovered_answer_is_verified_and_saved(world, query, tools, wrong, required):
    model = LocalChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {"name": name, "args": args, "id": str(i)}
                    for i, (name, args) in enumerate(tools)
                ],
            ),
            AIMessage(content=wrong),
        ]
    )
    with providers(world), patch("src.agent.core.ChatOpenAI", return_value=model):
        agent = GhostfolioAgent(enable_tracing=False, verification_config={})
        result = await agent.chat_with_context(query)
        assert result["draft_verification_passed"] is False
        assert result["verification_passed"], result["escalation_triggers"]
        assert all(value in result["message"] for value in required), result["message"]
        assert wrong not in result["message"]
        saved = GhostfolioAgent(enable_tracing=False).get_session_history(result["session_id"])[-1]
        assert saved.content == result["message"]
        assert saved.response_metadata["ghostfolio"]["verification_passed"]


async def test_markdown_score_denominator_is_a_unit():
    from src.verification.pipeline import VerificationPipeline

    portfolio = {**PORTFOLIO, "diversification_score": 48.6}
    for score, verdict in [(48.6, True), (50, False)]:
        result = await VerificationPipeline(config={}).verify(
            response=f"Portfolio total is USD 1,910.\n**Diversification score**: {score} (out of 100)",
            tool_outputs=[portfolio],
            query="Portfolio total?",
        )
        assert result.passed is verdict


def test_setup_instruction_is_distinct_from_live_data_claim():
    data = {**PORTFOLIO, "is_mock": True}
    assert not check_financial_answer(
        "Demo portfolio total is $1,910. For real-time performance, connect Ghostfolio.",
        [data],
        "Portfolio total?",
    )
    assert check_financial_answer("Your live total is $1,910.", [data], "Portfolio total?")


async def test_combined_amount_needs_complete_compatible_evidence():
    from src.verification.pipeline import VerificationPipeline

    left = {**PORTFOLIO, "account_filter": "brokerage"}
    right = {**PORTFOLIO, "account_filter": "retirement"}
    pipeline = VerificationPipeline(config={})
    for inputs, expected in (
        ([left, right], True),
        ([left, left], False),
        ([left, {**right, "currency": "GBP"}], False),
        ([left, {"error": "outage", "account_id": "retirement"}], False),
    ):
        verdict = await pipeline.verify(
            response="Combined total is $3,820.",
            tool_outputs=inputs,
            query="What is the combined total of Brokerage and Retirement?",
        )
        assert verdict.passed is expected, verdict.escalation.triggers


@pytest.mark.parametrize(
    "symbol,price,code,good",
    [
        ("IBM", 51, "USD", True),
        ("MSFT", 51, "USD", False),
        ("IBM", 52, "USD", False),
        ("IBM", 51, "EUR", False),
    ],
)
def test_adjacent_quote_fields(symbol, price, code, good):
    rows = [{"data": [{"symbol": "IBM", "price": 51, "currency": "USD"}]}]
    text = f"Ticker: {symbol}  \nPrice: {price}.0  \nCurrency: {code}"
    assert (not check_financial_answer(text, rows, "IBM price?")) is good


async def test_share_followup_refreshes_data_and_persists_only_the_checked_answer(api_credentials):
    import httpx

    from src.api import routes

    model = LocalChatModel(
        responses=[
            AIMessage(content="I do not have your share counts."),
            AIMessage(content="You hold 99 shares of AMD."),
        ]
    )
    with patch("src.agent.core.ChatOpenAI", return_value=model):
        agent = GhostfolioAgent(enable_tracing=False, verification_config={})
        with patch.object(routes, "get_agent", return_value=agent):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=routes.app),
                base_url="http://test",
                headers=api_credentials,
            ) as client:
                for prompt, symbol, actual in (
                    ("Show my IBM share count.", "IBM", 11),
                    ("And AMD? How many shares?", "AMD", 7.5),
                ):
                    with providers({"positions": [(symbol, actual, 10)]}):
                        result = (
                            (
                                await client.post(
                                    "/chat",
                                    json={
                                        "message": prompt,
                                        "session_id": "live-quantity",
                                    },
                                )
                            )
                            .raise_for_status()
                            .json()
                        )
                    assert result["draft_verification_passed"] is False
                    assert result["verification_passed"] is True
                    assert f"{actual} shares of {symbol}" in result["response"]
                    assert result["tool_calls"] == [{"name": "portfolio_analysis", "args": {}}]
                history = (await client.get("/sessions/live-quantity")).json()["messages"]
                assert history[-1]["content"] == result["response"]
                assert "99 shares" not in str(history)


def test_quantity_recovery_does_not_guess_an_account_or_timeframe():
    from langchain_core.messages import HumanMessage
    from src.agent.core import _unscoped_quantity_request

    assert _unscoped_quantity_request("How many shares of NVDA do I own?", []) == "NVDA"
    for query in (
        "Show my IBM share count last month.",
        "My IBM and AMD share count?",
        "My IBM share count for Brokerage?",
        "How many shares of AMD should I buy?",
        "How many shares of AMD?",
    ):
        assert _unscoped_quantity_request(query, []) is None
    assert (
        _unscoped_quantity_request(
            "My IBM share count?", [HumanMessage(content="Check Retirement first.")]
        )
        is None
    )


def test_largest_weight_can_be_verified_without_a_named_symbol():
    evidence = {
        "total_value": 100,
        "currency": "USD",
        "holdings": [
            {"symbol": "IBM", "value": 61, "allocation_pct": 61},
            {"symbol": "AMD", "value": 39, "allocation_pct": 39},
        ],
    }
    for pct, good in [(61, True), (39, False)]:
        issues = check_financial_answer(
            f"Your largest holding's percentage is {pct}%.",
            [evidence],
            "Largest holding percentage?",
        )
        assert (not issues) is good
