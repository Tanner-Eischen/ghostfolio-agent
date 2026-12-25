"""Minimal pairs for claims that can all occur in the same tool payload."""

from datetime import UTC, datetime

import pytest

from src.verification.grounding import check_financial_answer
from src.verification.observations import quote_age

PORTFOLIO = {
    "total_value": 1910,
    "currency": "USD",
    "account_filter": "abc",
    "performance": {"relative_change": -0.125, "timeframe": "YTD"},
    "holdings": [
        {"symbol": "AAPL", "quantity": 6, "value": 1110},
        {"symbol": "MSFT", "quantity": 2, "value": 800},
    ],
}


@pytest.mark.parametrize(
    "query,good,bad",
    [
        (
            "Give the value of MSFT in my holdings.",
            "MSFT is worth USD 800.",
            "MSFT is worth USD 1,910.",
        ),
        ("How many MSFT shares?", "2 shares of MSFT.", "AAPL has 6 shares."),
        ("How many AAPL shares?", "AAPL 6 shares.", "AAPL 6.009 shares."),
        ("Portfolio worth for account_id=abc?", "USD 1,910.", "account_id=xyz. USD 1,910."),
        ("YTD performance?", "YTD return was −12.5%.", "MTD return was −12.5%."),
        ("YTD performance?", "YTD return was -12.50%.", "YTD return was 12.5%."),
        ("Portfolio total?", "Your total is USD 1,910.", "Your total is 1,910."),
        (
            "Portfolio total?",
            "The total is $1,910.",
            "The total is $1,910. Yes. A. B. C. D. Total is $1,110.",
        ),
        ("Portfolio total?", "USD 1,910.", "USD 1,910 million."),
    ],
)
def test_bind_amounts_to_metric_subject_and_scope(query, good, bad):
    assert not check_financial_answer(good, [PORTFOLIO], query)
    assert check_financial_answer(bad, [PORTFOLIO], query)


def test_wrong_tool_symbol_cannot_verify_its_own_answer():
    result = {"data": [{"symbol": "AAPL", "price": 185, "currency": "USD"}]}
    assert check_financial_answer("AAPL is USD 185.", [result], "What is the MSFT price?")
    assert check_financial_answer("AAPL is USD 185.", [result], "Give prices for AAPL and MSFT.")
    assert not check_financial_answer("AAPL is USD 185.", [result], "What is the AAPL price?")


def test_time_validation_uses_utc_including_offsets():
    now = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
    assert quote_age("2026-01-05T05:00:00-06:00", now) == 3600
    assert quote_age("2026-01-05T11:00:00Z", now) == 3600
    assert quote_age("2026-01-05T12:00:01Z", now) == -1
    assert quote_age(True, now) is None
    assert quote_age("not a timestamp", now) is None


@pytest.mark.parametrize(
    "answer,outputs,query",
    [
        (
            "AAPL gained 5%.",
            [{"histories": [{"symbol": "AAPL", "period_return_pct": -5, "period_days": 7}]}],
            "AAPL return this week?",
        ),
        (
            "Fees are EUR 10.",
            [{"categories": [], "total_fees": 10, "currency": "USD"}],
            "Transaction fees?",
        ),
        ("The top trending coin is XYZ.", [{"coins": []}], "What is trending?"),
        ("Risk level is low.", [{"error": "unavailable"}], "How risky is my portfolio?"),
        ("Total is USD 1910.", [PORTFOLIO], "What is my total across all accounts?"),
        ("Your portfolio is worth a million.", [], "What is my portfolio worth?"),
        ("AAPL is USD 185.", [{"errors": {"AAPL": "unavailable"}}], "AAPL price?"),
        (
            "Your portfolio is worth $1910.",
            [{"total_value": 1910, "currency": None}],
            "Portfolio value?",
        ),
    ],
)
def test_missing_or_contradictory_evidence_fails(answer, outputs, query):
    assert check_financial_answer(answer, outputs, query)


@pytest.mark.parametrize(
    "query,reply",
    [
        ("Show my fees.", "Fees were USD 25."),
        ("Does AAPL exceed my limit?", "AAPL is within the limit."),
        ("Top trending coin?", "BTC is trending first."),
        ("How risky is my portfolio?", "Low risk."),
        ("My total?", "Your total is USD 150."),
        ("AAPL weekly return?", "AAPL returned 2%."),
        ("AAPL price?", "AAPL is USD 185."),
    ],
)
def test_provider_error_does_not_support_claims(query, reply):
    assert check_financial_answer(reply, [{"error": "unavailable"}], query)
