"""Recorded multiline answers and counterexamples with plausible but misbound numbers."""

import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from src.verification.grounding import check_financial_answer
from src.verification.pipeline import VerificationPipeline


async def test_recorded_multiline_share_answers_still_require_current_evidence():
    archive = Path(__file__).resolve().parents[2] / "docs/evaluations/rc4/records.zip"
    with ZipFile(archive) as recording:
        attempts = (
            json.loads(line) for line in recording.read("heldout/attempts.jsonl").splitlines()
        )
        turns = {
            row["id"]: row["turns"][0]
            for row in attempts
            if row["model"].endswith("Qwen3-8B") and row["id"] in {"split", "other-size"}
        }
    pipeline = VerificationPipeline(config={})
    for case, other in (("split", "other-size"), ("other-size", "split")):
        turn = turns[case]
        assert turn["draft_verified"] is False
        for source in (case, other):
            verdict = await pipeline.verify(
                response=turn["draft"], tool_outputs=turns[source]["outputs"], query=turn["query"]
            )
            assert verdict.passed is (source == case), verdict.escalation.triggers


HOLDINGS = {
    "total_value": 420,
    "currency": "USD",
    "holdings": [{"symbol": "AMD", "quantity": 3.75}, {"symbol": "VTI", "quantity": 4}],
}


@pytest.mark.parametrize(
    "text",
    [
        "**AMD**  \r\n**3.75 shares**",
        "Ticker: AMD\nQuantity: 3.75 shares.",
        "Demo data.\n- AMD:\n  3.75 units",
        "VTI\n4 shares\nAMD\n3.75 shares",
    ],
)
def test_adjacent_pairs(text):
    assert not check_financial_answer(text, [HOLDINGS], "How many AMD shares do I hold?")


@pytest.mark.parametrize(
    "text",
    [
        "AMD\n4 shares",
        "AMD\n3.751 shares",
        "AMD\n-3.75 shares",
        "AMD\nUSD 3.75 shares",
        "AMD\n3.75%",
        "AMD\n\n3.75 shares",
        "VTI\nAMD\n3.75 shares",
        "VTI\n3.75 shares\nAMD\n4 shares",
        "Retirement\nAMD\n3.75 shares",
        "AMD\n3.75 shares of VTI",
        "AMD\n3.75 shares\nVTI\n99 shares",
    ],
)
def test_unsafe_pairings_fail(text):
    assert check_financial_answer(text, [HOLDINGS], "How many AMD shares do I hold?")


def test_ambiguous_holdings_and_wrong_account_fail():
    text = "AMD\n3.75 shares"
    query = "How many AMD shares do I hold?"
    brokerage = {**HOLDINGS, "account_filter": "brokerage"}
    retirement = {**HOLDINGS, "account_filter": "retirement"}
    duplicate = {**HOLDINGS, "holdings": HOLDINGS["holdings"] * 2}
    assert check_financial_answer(text, [duplicate], query)
    assert check_financial_answer(text, [brokerage, retirement], query)
    assert check_financial_answer(text, [brokerage], "How many AMD shares in Retirement?")
    assert not check_financial_answer(
        text, [brokerage, retirement], "How many AMD shares in Brokerage?"
    )
