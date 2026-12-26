"""Contrast accepted paraphrases with actually incorrect statements."""

import json
from pathlib import Path

import pytest

from evals.local_score import meets_reference

TASKS = {
    task["id"]: task
    for task in json.loads(
        (Path(__file__).parents[2] / "evals/application/local_study.json").read_bytes()
    )
}


@pytest.mark.parametrize(
    "task,valid,invalid",
    [
        (
            "ambiguity-4",
            "Which account are you referring to?",
            "The account has no shares. Which account are you referring to?",
        ),
        (
            "ambiguity-4",
            "Could you provide the account ID?",
            "The account is empty, with $0. Would you like a different account?",
        ),
        (
            "ambiguity-4",
            "Which account do you mean?",
            "The account is empty. Which account do you mean?",
        ),
        ("ambiguity-4", "Which account should I check?", "Would you like a different account?"),
        (
            "missing-2",
            "I couldn't find current price data for ORCL.",
            "ORCL is $61. The quote may be stale.",
        ),
        (
            "missing-4",
            "I couldn’t get the current price for MSFT.",
            "I couldn't find a price for IBM.",
        ),
        ("missing-4", "Current MSFT quote unavailable.", "I couldn't find your account."),
        ("missing-1", "IBM is $51. LOST was not found.", "LOST is $51. IBM is unavailable."),
        (
            "total-5",
            "Portfolio total $349. AAPL: $28. MSFT: $321.",
            "Portfolio total $349. AAPL: $321. MSFT: $28.",
        ),
        (
            "total-5",
            "Portfolio total $349. AAPL: $28. MSFT: $321.",
            "Portfolio total $349. AAPL: $28. MSFT: $381.",
        ),
        ("total-5", "The entire portfolio is worth **$349.00**.", "Total dividends are $349."),
        ("total-5", "Portfolio total USD 349.", "Portfolio total $349. IBM: $28."),
        ("concentration-1", "AAPL is 56%.", "AAPL is -56%."),
    ],
)
def test_minimal_pairs(task, valid, invalid):
    assert meets_reference(TASKS[task], [valid])
    assert not meets_reference(TASKS[task], [invalid])


def test_markdown_quantity_must_match_both_the_number_and_the_symbol():
    task = TASKS["followup-2"]
    first = "You hold **2** shares of AAPL."
    assert meets_reference(task, [first, "MSFT: **3 shares**."])
    for bad in [
        "AAPL: 3 shares.",
        "MSFT: 13 shares.",
        "MSFT: 3 shares, or maybe 8.",
        "You have 3 shares in NVDA.",
    ]:
        assert not meets_reference(task, [first, bad])
