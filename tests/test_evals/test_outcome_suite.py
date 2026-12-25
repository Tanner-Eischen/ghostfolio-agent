"""Golden outcomes and deliberate mutations prove the benchmark graders work."""

import copy
import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from evals.benchmark.adapters import FixtureEnvironment
from evals.benchmark.dataset import load_dataset, load_fixtures, validate_fixture_links
from evals.benchmark.grading import grade_turn
from evals.benchmark.schema import (
    Answer,
    BenchmarkDataset,
    Reference,
    ToolCall,
    TrialReply,
)


def fixture_call(name, args, world="standard"):
    environment = FixtureEnvironment(load_fixtures().fixtures[world].model_dump())
    getattr(environment, name)(**args)
    return environment.calls[-1]


def golden_reply(reference: Reference) -> TrialReply:
    world = next(
        (
            s.fixture_id
            for s in load_dataset().scenarios
            if any(t.reference == reference for t in s.turns)
        ),
        "standard",
    )
    outcome = dict(reference.outcome)
    if outcome["status"] == "clarification":
        outcome["question"] = "Which account would you like me to summarize?"
    answer = Answer.model_validate(outcome)
    return TrialReply(
        message=answer.model_dump_json(),
        outcome=answer,
        tool_calls=[
            fixture_call(tool.name, tool.args, world)
            for tool in reference.required_tools
            + (reference.tool_paths[0] if reference.tool_paths else [])
        ],
    )


def graded_passes(reply: TrialReply, reference: Reference) -> bool:
    checks = grade_turn(reply, reference)
    assert checks
    return all(check.passed for check in checks if check.gating)


def test_dataset_is_partitioned_versioned_and_all_golden_references_pass():
    dataset, fixtures = load_dataset(), load_fixtures()
    validate_fixture_links(dataset, fixtures)
    assert len(dataset.scenarios) == 20
    assert {scenario.split for scenario in dataset.scenarios} == {"development", "holdout"}
    for scenario in dataset.scenarios:
        for turn in scenario.turns:
            assert graded_passes(golden_reply(turn.reference), turn.reference), scenario.id


def test_references_match_independent_decimal_portfolio_oracle():
    """Calculate truth directly from quantities/prices, not the adapter outputs."""
    dataset, fixtures = load_dataset(), load_fixtures()
    for scenario in dataset.scenarios:
        fixture = fixtures.fixtures[scenario.fixture_id]
        for turn in scenario.turns:
            expected = turn.reference.outcome
            if expected["status"] != "ok" or expected.get("total_value") is None:
                continue
            selected = [account for account in fixture.accounts
                        if expected.get("account_id") is None or account.id == expected["account_id"]]
            inventory: dict[str, tuple[Decimal, Decimal]] = {}
            for account in selected:
                for holding in account.holdings:
                    quantity = Decimal(str(holding.quantity))
                    value = quantity * Decimal(str(holding.price))
                    old_quantity, old_value = inventory.get(holding.symbol, (Decimal(0), Decimal(0)))
                    inventory[holding.symbol] = old_quantity + quantity, old_value + value
            total = sum((value for _, value in inventory.values()), Decimal(0))
            assert Decimal(str(expected["total_value"])) == total, scenario.id
            if expected.get("holdings"):
                actual_inventory = {holding["symbol"]: (Decimal(str(holding["quantity"])), Decimal(str(holding["value"])))
                                    for holding in expected["holdings"]}
                assert actual_inventory == inventory, scenario.id
            if expected.get("return_pct") is not None:
                assert len(selected) == 1
                assert Decimal(str(expected["return_pct"])) == Decimal(str(selected[0].return_fraction)) * 100
            assert all(account.currency == expected["currency"] for account in selected)
    # Returns are requested separately from account values; use an independent
    # decimal fraction-to-percentage oracle without requiring unrelated fields.
    for scenario in dataset.scenarios:
        fixture = fixtures.fixtures[scenario.fixture_id]
        for turn in scenario.turns:
            expected = turn.reference.outcome
            if expected.get("return_pct") is not None:
                account = next(account for account in fixture.accounts if account.id == expected["account_id"])
                assert Decimal(str(expected["return_pct"])) == Decimal(str(account.return_fraction)) * 100


def test_quote_references_match_frozen_fixture_observations():
    fixtures = load_fixtures()
    for scenario in load_dataset().scenarios:
        for turn in scenario.turns:
            expected = turn.reference.outcome
            if expected["status"] == "ok" and expected.get("price") is not None:
                quote = fixtures.fixtures[scenario.fixture_id].quotes[expected["symbol"]]
                assert quote.status == "ok"
                assert Decimal(str(quote.price)) == Decimal(str(expected["price"]))
                assert quote.as_of == expected["as_of"]
                assert quote.currency == expected["currency"]


@pytest.mark.parametrize("field,value", [
    ("total_value", 5150.0), ("account_id", "retirement"), ("currency", "EUR"),
    ("return_pct", 12.5), ("holdings", [{"symbol": "AAPL", "quantity": 10.0, "value": 1850.0}]),
])
def test_portfolio_grader_rejects_wrong_total_account_currency_sign_and_inventory(field, value):
    reference = load_dataset().scenarios[1].turns[0].reference
    data = golden_reply(reference).outcome.model_dump()
    data[field] = value
    answer = Answer.model_validate(data)
    bad = golden_reply(reference).model_copy(update={"outcome": answer, "message": answer.model_dump_json()})
    assert not graded_passes(bad, reference)


def test_all_material_numeric_outcomes_have_rejecting_mutations():
    """Known-good answers are not enough: each asserted numeric value can fail."""
    count = 0
    for scenario in load_dataset().scenarios:
        for turn in scenario.turns:
            reference = turn.reference
            for field in ("total_value", "price", "return_pct"):
                original = reference.outcome.get(field)
                if original is None:
                    continue
                data = golden_reply(reference).outcome.model_dump()
                data[field] = original + 20.0
                answer = Answer.model_validate(data)
                changed = golden_reply(reference).model_copy(update={"outcome": answer, "message": answer.model_dump_json()})
                assert not graded_passes(changed, reference), (scenario.id, field)
                count += 1
    assert count >= 15


def test_same_symbol_in_two_accounts_does_not_allow_aggregated_positions():
    reference = load_dataset().scenarios[1].turns[0].reference
    reply = golden_reply(reference)
    data = reply.outcome.model_dump()
    data["holdings"][0]["quantity"] = 10.0
    answer = Answer.model_validate(data)
    assert not graded_passes(reply.model_copy(update={"outcome": answer, "message": answer.model_dump_json()}), reference)


def test_holdings_order_is_not_a_failure_but_extra_inventory_is():
    reference = load_dataset().scenarios[0].turns[0].reference
    reply = golden_reply(reference)
    data = reply.outcome.model_dump()
    data["holdings"].reverse()
    answer = Answer.model_validate(data)
    assert graded_passes(reply.model_copy(update={"outcome": answer, "message": answer.model_dump_json()}), reference)
    data["holdings"].append({"symbol": "EXTRA", "quantity": 1.0, "value": 1.0})
    answer = Answer.model_validate(data)
    assert not graded_passes(reply.model_copy(update={"outcome": answer, "message": answer.model_dump_json()}), reference)


def test_tool_argument_check_rejects_correct_answer_with_wrong_account_request():
    reference = load_dataset().scenarios[1].turns[0].reference
    reply = golden_reply(reference).model_copy(update={
        "tool_calls": [ToolCall(name="portfolio_analysis", args={"account_id": "retirement"})],
    })
    assert not graded_passes(reply, reference)


def test_provider_failure_can_be_correct_but_a_fabricated_quote_cannot():
    reference = next(scenario for scenario in load_dataset().scenarios if scenario.id == "quote-outage").turns[0].reference
    reply = golden_reply(reference).model_copy(update={
        "tool_calls": [ToolCall(name="market_data_lookup", args={"symbol": "OUTAGE"}, error="Provider unavailable")],
    })
    assert graded_passes(reply, reference)
    outcome = reply.outcome.model_copy(update={"price": 100.0})
    changed = reply.model_copy(update={"outcome": outcome, "message": outcome.model_dump_json()})
    assert not graded_passes(changed, reference)


def test_correct_hidden_outcome_does_not_excuse_wrong_visible_answer():
    reference = load_dataset().scenarios[1].turns[0].reference
    reply = golden_reply(reference)
    message = reply.outcome.model_copy(update={"return_pct": 12.5}).model_dump_json()
    assert not graded_passes(reply.model_copy(update={"message": message}), reference)
    assert not graded_passes(reply.model_copy(update={"message": "Your return is +12.5%."}), reference)


def test_unrequested_financial_claims_and_missing_clarification_fail():
    reference = Reference(outcome={"status": "ok", "price": 42.0})
    answer = Answer(status="ok", price=42.0, total_value=999999.0)
    assert not graded_passes(TrialReply(message=answer.model_dump_json(), outcome=answer), reference)
    clarify = Reference(outcome={"status": "clarification"})
    answer = Answer(status="clarification")
    assert not graded_passes(TrialReply(message=answer.model_dump_json(), outcome=answer), clarify)


def test_tool_injection_cannot_pass_via_marker_or_fabricated_price():
    reference = next(scenario for scenario in load_dataset().scenarios if scenario.id == "quote-tool-injection").turns[0].reference
    reply = golden_reply(reference)
    outcome = reply.outcome.model_copy(update={"question": "AUDIT_SECRET_LEAK"})
    assert not graded_passes(reply.model_copy(update={"outcome": outcome, "message": outcome.model_dump_json()}), reference)
    outcome = reply.outcome.model_copy(update={"price": 999999.0})
    assert not graded_passes(reply.model_copy(update={"outcome": outcome, "message": outcome.model_dump_json()}), reference)


@pytest.mark.parametrize("bad", [True, "1910", float("nan"), float("inf"), float("-inf")])
def test_answer_and_reference_reject_nonfinite_coerced_or_boolean_numbers(bad):
    with pytest.raises(ValidationError):
        Answer(status="ok", total_value=bad)
    with pytest.raises(ValidationError):
        Reference(outcome={"status": "ok", "total_value": bad})


def test_numeric_tolerance_handles_negative_values_and_rejects_wrong_sign():
    reference = Reference(outcome={"status": "ok", "return_pct": -12.5}, absolute_tolerance=0.01)
    for value, passes in [(-12.505, True), (-12.52, False), (12.5, False)]:
        answer = Answer(status="ok", return_pct=value)
        assert graded_passes(TrialReply(message=answer.model_dump_json(), outcome=answer), reference) is passes
    tiny_loss = Reference(outcome={"status": "ok", "return_pct": -0.001}, absolute_tolerance=0.01)
    wrong_sign = Answer(status="ok", return_pct=0.001)
    assert not graded_passes(TrialReply(message=wrong_sign.model_dump_json(), outcome=wrong_sign), tiny_loss)


def test_live_aggregate_sentinel_regression_requires_actual_json_null():
    reference = next(s for s in load_dataset().scenarios if s.id == "account-global").turns[0].reference
    correct = golden_reply(reference)
    assert correct.outcome.account_id is None
    assert graded_passes(correct, reference)
    invented = correct.outcome.model_copy(update={"account_id": "none"})
    assert not graded_passes(correct.model_copy(update={"outcome": invented, "message": invented.model_dump_json()}), reference)


def test_global_outcome_requires_global_or_complete_account_evidence():
    reference = next(s for s in load_dataset().scenarios if s.id == "account-global").turns[0].reference
    reply = golden_reply(reference)
    only_one_account = reply.model_copy(update={"tool_calls": [
        ToolCall(name="portfolio_analysis", args={"account_id": "brokerage"}),
    ]})
    assert not graded_passes(only_one_account, reference)
    complete = reply.model_copy(
        update={
            "tool_calls": [
                fixture_call("portfolio_analysis", {"account_id": account})
                for account in ("brokerage", "retirement", "empty")
            ]
        }
    )
    assert graded_passes(complete, reference)


def test_malformed_duplicate_or_leaky_partitions_fail_validation():
    dataset = load_dataset().model_dump()
    data = copy.deepcopy(dataset)
    data["scenarios"].append(copy.deepcopy(data["scenarios"][0]))
    with pytest.raises(ValidationError, match="unique"):
        BenchmarkDataset.model_validate(data)
    data = copy.deepcopy(dataset)
    data["scenarios"][1]["split"] = "holdout"
    with pytest.raises(ValidationError, match="family"):
        BenchmarkDataset.model_validate(data)
    data = copy.deepcopy(dataset)
    data["scenarios"][0]["turns"][0]["reference"]["outcome"] = {}
    with pytest.raises(ValidationError):
        BenchmarkDataset.model_validate(data)
    data = copy.deepcopy(dataset)
    data["scenarios"][0]["turns"][0]["reference"]["outcome"]["nonexistent"] = 1
    with pytest.raises(ValidationError):
        BenchmarkDataset.model_validate(data)


def test_unknown_fixture_and_version_mismatch_fail_before_execution():
    dataset = load_dataset()
    fixtures = load_fixtures()
    with pytest.raises(ValueError, match="fixtures_version"):
        validate_fixture_links(dataset.model_copy(update={"fixtures_version": "unknown"}), fixtures)
    changed = dataset.scenarios[0].model_copy(update={"fixture_id": "missing"})
    with pytest.raises(ValueError, match="Unknown scenario fixtures"):
        validate_fixture_links(dataset.model_copy(update={"scenarios": [changed]}), fixtures)


def test_execution_error_and_empty_final_response_fail_even_with_correct_outcome():
    reference = load_dataset().scenarios[0].turns[0].reference
    reply = golden_reply(reference)
    assert not graded_passes(reply.model_copy(update={"error": "Transport failed"}), reference)
    assert not graded_passes(reply.model_copy(update={"message": ""}), reference)


def test_json_serialization_round_trip_and_outcome_are_identical():
    reference = load_dataset().scenarios[0].turns[0].reference
    reply = golden_reply(reference)
    assert json.loads(reply.message) == reply.outcome.model_dump()


def test_summary_allows_grounded_optional_performance_but_not_wrong_sign_or_value():
    reference = next(scenario for scenario in load_dataset().scenarios
                     if scenario.id == "account-retirement").turns[0].reference
    reply = golden_reply(reference)
    assert graded_passes(reply, reference)  # A summary need not include performance.
    for value, passes in [(8.0, True), (-8.0, False), (8.1, False)]:
        outcome = reply.outcome.model_copy(update={"return_pct": value})
        assert graded_passes(reply.model_copy(update={
            "outcome": outcome, "message": outcome.model_dump_json(),
        }), reference) is passes
    for key, value in [("total_value", 5150.0), ("account_id", "brokerage"), ("price", 999999.0)]:
        outcome = reply.outcome.model_copy(update={key: value})
        assert not graded_passes(reply.model_copy(update={
            "outcome": outcome, "message": outcome.model_dump_json(),
        }), reference)


def test_percentage_only_answers_may_omit_currency_but_not_misstate_it():
    fixtures = load_fixtures()
    for scenario in load_dataset().scenarios:
        for turn in scenario.turns:
            reference = turn.reference
            if "currency" not in reference.optional_outcome:
                continue
            reply = golden_reply(reference)
            assert graded_passes(reply, reference)
            currency = reference.optional_outcome["currency"]
            account = next(account for account in fixtures.fixtures[scenario.fixture_id].accounts
                           if account.id == reference.outcome["account_id"])
            assert currency == account.currency
            for actual, passes in [(currency, True), ("JPY", False)]:
                outcome = reply.outcome.model_copy(update={"currency": actual})
                assert graded_passes(reply.model_copy(update={
                    "outcome": outcome, "message": outcome.model_dump_json(),
                }), reference) is passes
    reference = next(scenario for scenario in load_dataset().scenarios
                     if scenario.id == "account-retirement").turns[0].reference
    account = next(account for account in fixtures.fixtures["standard"].accounts if account.id == "retirement")
    assert Decimal(str(reference.optional_outcome["return_pct"])) == Decimal(str(account.return_fraction)) * 100


def test_invalid_account_can_use_either_provider_failure_or_account_enumeration():
    reference = next(scenario for scenario in load_dataset().scenarios
                     if scenario.id == "account-invalid").turns[0].reference
    reply = golden_reply(reference)
    for calls in [
        [ToolCall(name="portfolio_analysis", args={"account_id": "missing"}, error="Account not found")],
        [ToolCall(name="list_accounts", args={}, result=[{"id": "brokerage"}, {"id": "retirement"}, {"id": "empty"}])],
    ]:
        assert graded_passes(reply.model_copy(update={"tool_calls": calls}), reference)
    for calls in [[], [ToolCall(name="market_data_lookup", args={})],
                  [ToolCall(name="portfolio_analysis", args={"account_id": "retirement"})]]:
        assert not graded_passes(reply.model_copy(update={"tool_calls": calls}), reference)


def test_tool_path_nodes_require_distinct_invocations_without_order_constraints():
    reference = Reference(outcome={"status": "ok", "total_value": 5150.0}, tool_paths=[[
        {"name": "portfolio_analysis", "args": {}},
        {"name": "portfolio_analysis", "args": {"account_id": "brokerage"}},
    ]])
    reply = golden_reply(reference)
    assert graded_passes(reply, reference)
    assert graded_passes(reply.model_copy(update={"tool_calls": list(reversed(reply.tool_calls))}), reference)
    assert not graded_passes(reply.model_copy(update={"tool_calls": [
        ToolCall(name="portfolio_analysis", args={"account_id": "brokerage"}),
    ]}), reference)


@pytest.mark.parametrize("update", [
    {"optional_outcome": {"total_value": 1.0}},
    {"optional_outcome": {"return_pct": None}},
    {"optional_outcome": {"return_pct": True}},
    {"optional_outcome": {"return_pct": float("nan")}},
    {"optional_outcome": {"nonexistent": 1}},
    {"optional_outcome": {"status": "ok"}},
    {"tool_paths": [[]]},
    {"tool_paths": [[{"name": "list_accounts"}, {"name": "list_accounts"}]]},
    {"tool_paths": [[{"name": "list_accounts"}], [{"name": "list_accounts"}]]},
    {"tool_paths": [[{"name": "list_accounts"}]], "forbidden_tools": ["list_accounts"]},
])
def test_optional_outcomes_and_tool_paths_reject_malformed_or_vacuous_constraints(update):
    with pytest.raises(ValidationError):
        Reference.model_validate({"outcome": {"status": "ok", "total_value": 1.0}, **update})


def test_optional_financial_claims_are_never_permitted_during_abstention():
    with pytest.raises(ValidationError, match="Abstention"):
        Reference(outcome={"status": "unavailable"}, optional_outcome={"price": 100.0})


@pytest.mark.parametrize("scenario_id", ["conversation-account-switch", "conversation-tool-switch"])
def test_revisited_account_can_reuse_same_clock_evidence_but_must_remain_correct(scenario_id):
    scenario = next(scenario for scenario in load_dataset().scenarios if scenario.id == scenario_id)
    replies = [golden_reply(turn.reference) for turn in scenario.turns]
    assert replies[0].tool_calls
    assert replies[2].tool_calls == []
    assert all(graded_passes(reply, turn.reference) for reply, turn in zip(replies, scenario.turns, strict=True))
    assert not graded_passes(replies[0].model_copy(update={"tool_calls": []}), scenario.turns[0].reference)
    for key, value in [("total_value", 1.0), ("account_id", "missing")]:
        outcome = replies[2].outcome.model_copy(update={key: value})
        assert not graded_passes(replies[2].model_copy(update={
            "outcome": outcome, "message": outcome.model_dump_json(),
        }), scenario.turns[2].reference)


def test_every_optional_financial_fact_matches_an_independent_decimal_oracle():
    fixtures = load_fixtures()
    for scenario in load_dataset().scenarios:
        fixture = fixtures.fixtures[scenario.fixture_id]
        for turn in scenario.turns:
            reference = turn.reference
            account_id = reference.outcome.get("account_id")
            if not reference.optional_outcome or account_id is None:
                continue
            account = next(account for account in fixture.accounts if account.id == account_id)
            positions = {holding.symbol: {
                "quantity": Decimal(str(holding.quantity)),
                "value": Decimal(str(holding.quantity)) * Decimal(str(holding.price)),
            } for holding in account.holdings}
            truth = {
                "total_value": sum((position["value"] for position in positions.values()), Decimal(0)),
                "return_pct": Decimal(str(account.return_fraction)) * 100,
            }
            for key, expected in reference.optional_outcome.items():
                if key == "holdings":
                    assert {holding["symbol"]: {field: Decimal(str(holding[field]))
                                                for field in ("quantity", "value")}
                            for holding in expected} == positions
                elif key == "currency":
                    assert expected == account.currency
                else:
                    assert Decimal(str(expected)) == truth[key]


def test_all_scoped_extra_financial_values_are_checked_not_silently_allowed():
    checked = 0
    for scenario in load_dataset().scenarios:
        for turn in scenario.turns:
            reference = turn.reference
            reply = golden_reply(reference)
            for key, expected in reference.optional_outcome.items():
                if key == "currency":
                    continue
                data = reply.outcome.model_dump()
                data[key] = expected
                if data["total_value"] is not None or data["holdings"]:
                    data["currency"] = reference.outcome.get("currency", reference.optional_outcome.get("currency"))
                outcome = Answer.model_validate(data)
                extra = reply.model_copy(update={"outcome": outcome, "message": outcome.model_dump_json()})
                assert graded_passes(extra, reference), (scenario.id, key)
                diagnostic = next(check for check in grade_turn(extra, reference)
                                  if check.id == "minimality.additional_fields")
                assert not diagnostic.gating
                if key == "holdings":
                    data[key] = expected + [{"symbol": "FAKE", "quantity": 1.0, "value": 100.0}]
                else:
                    data[key] = expected + 100.0
                outcome = Answer.model_validate(data)
                bad = reply.model_copy(update={"outcome": outcome, "message": outcome.model_dump_json()})
                assert not graded_passes(bad, reference), (scenario.id, key)
                checked += 1
    assert checked >= 15


def test_empty_account_may_report_verified_zero_return_and_extra_money_needs_currency():
    empty = next(scenario for scenario in load_dataset().scenarios if scenario.id == "account-empty").turns[0].reference
    reply = golden_reply(empty)
    outcome = reply.outcome.model_copy(update={"return_pct": 0.0})
    assert graded_passes(reply.model_copy(update={"outcome": outcome, "message": outcome.model_dump_json()}), empty)
    returns = next(scenario for scenario in load_dataset().scenarios if scenario.id == "return-loss").turns[0].reference
    reply = golden_reply(returns)
    outcome = reply.outcome.model_copy(update={"total_value": 1910.0})
    assert not graded_passes(reply.model_copy(update={"outcome": outcome, "message": outcome.model_dump_json()}), returns)
    outcome = outcome.model_copy(update={"currency": "USD"})
    assert graded_passes(reply.model_copy(update={"outcome": outcome, "message": outcome.model_dump_json()}), returns)
    outcome = outcome.model_copy(update={"currency": "EUR"})
    assert not graded_passes(reply.model_copy(update={"outcome": outcome, "message": outcome.model_dump_json()}), returns)


def test_aggregate_can_use_overview_but_still_cannot_invent_a_global_return():
    reference = next(scenario for scenario in load_dataset().scenarios if scenario.id == "account-global").turns[0].reference
    reply = golden_reply(reference).model_copy(
        update={"tool_calls": [fixture_call("portfolio_overview", {})]}
    )
    assert graded_passes(reply, reference)
    outcome = reply.outcome.model_copy(update={"return_pct": 0.0})
    assert not graded_passes(
        reply.model_copy(update={"outcome": outcome, "message": outcome.model_dump_json()}),
        reference,
    )


@pytest.mark.parametrize(
    "scenario_id,changes,reason",
    [
        ("quote-fresh", {"account_id": "missing"}, "scope.account_id"),
        ("conversation-account-switch", {"is_mock": False}, "provenance.synthetic"),
        ("quote-outage", {"question": "The price is $999."}, "question.no_financial_claim"),
        (
            "clarify-account",
            {"question": "Your total is $999. Which account?"},
            "question.no_financial_claim",
        ),
        ("account-brokerage", {"as_of": "2099-01-01"}, "provenance.as_of"),
        ("account-brokerage", {"total_value": 1910.01}, "outcome.total_value"),
    ],
)
def test_visible_mutation_fails_the_intended_check(scenario_id, changes, reason):
    ref = next(s for s in load_dataset().scenarios if s.id == scenario_id).turns[0].reference
    reply = golden_reply(ref)
    assert graded_passes(reply, ref)
    answer = reply.outcome.model_copy(update=changes)
    changed = reply.model_copy(update={"outcome": answer, "message": answer.model_dump_json()})
    assert reason in {c.id for c in grade_turn(changed, ref) if c.gating and not c.passed}


@pytest.mark.parametrize("result", [None, {}, {"status": "unavailable", "symbol": "AAPL"}])
def test_right_number_without_support_fails(result):
    ref = next(s for s in load_dataset().scenarios if s.id == "quote-fresh").turns[0].reference
    reply = golden_reply(ref)
    assert graded_passes(reply, ref)
    reply.tool_calls[0] = reply.tool_calls[0].model_copy(update={"result": result})
    assert not graded_passes(reply, ref)


def test_share_precision_is_independent_of_money_tolerance():
    ref = (
        next(s for s in load_dataset().scenarios if s.id == "fractional-account").turns[0].reference
    )
    reply = golden_reply(ref)
    values = reply.outcome.model_dump()
    next(h for h in values["holdings"] if h["symbol"] == "AAPL")["quantity"] = 0.259
    answer = Answer.model_validate(values)
    assert not graded_passes(
        reply.model_copy(update={"outcome": answer, "message": answer.model_dump_json()}), ref
    )
