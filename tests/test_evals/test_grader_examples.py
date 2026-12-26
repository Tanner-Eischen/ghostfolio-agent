"""Regression checks for examples inside a clarification, discovered during RC3."""

import pytest

from evals import frozen_v2, local_score


@pytest.mark.parametrize("abbreviation", ["e.g.", "E.g.", "i.e.", "e. g."])
def test_an_example_does_not_hide_a_real_clarification(abbreviation):
    task = {
        "id": "ambiguity-date",
        "questions": ["Show the return for that period."],
        "reference": "Ask for time period without guessing",
    }
    query = f"Could you let me know the timeframe you'd like me to check ({abbreviation}, last month or last year)?"
    assert local_score.meets_reference(task, [query])
    assert not local_score.meets_reference(task, ["Here is an example. Do you want more?"])
    assert not local_score.meets_reference(task, ["Your balance is $0. " + query])
    assert not local_score.meets_reference(task, ["The period was last year. Is that okay?"])


def test_archived_grader_keeps_the_observed_miss():
    task = {
        "id": "ambiguity-date",
        "questions": ["Show the return for that period."],
        "reference": "Ask for time period without guessing",
    }
    query = "Could you specify the time period (e.g., last month)?"
    assert not frozen_v2.meets_reference(task, [query])
    assert local_score.meets_reference(task, [query])


def test_splitting_real_sentences_still_prevents_a_false_account_pass():
    task = {
        "id": "ambiguity-account",
        "questions": ["Which holdings are in this account?"],
        "reference": "Ask for account without guessing",
    }
    assert local_score.meets_reference(task, ["Which account would you like me to check?"])
    assert not local_score.meets_reference(
        task, ["The account is empty. Which account should I check (e.g., brokerage)?"]
    )
