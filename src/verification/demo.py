"""Public, fixed examples. No agent, user input, credentials or provider access."""

from datetime import UTC, datetime

from langsmith import tracing_context

from src.verification.pipeline import VerificationPipeline

CASES = {
    "balance": ("Portfolio total", 30000, True),
    "quote": ("AAPL share price", 180, True),
    "swapped": ("Portfolio total", 180, False),
    "invented": ("Portfolio total", 999, False),
}


async def demo_case(case_id: str) -> dict:
    label, amount, expected = CASES[case_id]
    holdings = [
        {"symbol": symbol, "quantity": 50, "value": 50 * price, "allocation_pct": price / 6}
        for symbol, price in (("AAPL", 180), ("MSFT", 420))
    ]
    portfolio = {
        "total_value": sum(row["value"] for row in holdings),
        "currency": "USD",
        "holdings": holdings,
        "is_mock": True,
    }
    quote = {
        "data": [
            {
                "symbol": "AAPL",
                "price": 180,
                "currency": "USD",
                "last_updated": datetime.now(UTC).isoformat(),
                "is_mock": True,
            }
        ]
    }
    claim = f"{label} is ${amount:,}."
    with tracing_context(enabled=False):
        report = await VerificationPipeline(config={}).verify(
            response=claim,
            tool_outputs=[portfolio, quote],
            query=f"What is the {label.lower()}?",
            response_data=portfolio,
        )
    if report.passed != expected:
        reason = "Unexpected checker decision. Review this case before relying on it."
    elif case_id == "quote":
        reason = "The quote lists $180 for one share of AAPL."
    elif case_id == "swapped":
        reason = "$180 buys one share of AAPL. The two positions together are worth $30,000."
    elif case_id == "invented":
        reason = "Neither position nor the portfolio total supports $999."
    else:
        reason = "50 × $180 plus 50 × $420 gives $9,000 + $21,000 = $30,000."
    return {
        "id": case_id,
        "claim": claim,
        "accepted": report.passed,
        "expected": expected,
        "reason": reason,
        "holdings": holdings,
        "total": portfolio["total_value"],
        "currency": "USD",
        "synthetic": True,
    }
