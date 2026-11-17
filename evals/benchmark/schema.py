"""Strict contracts for synthetic outcome evaluations.

References belong only to graders. Agent adapters receive a fixture and a user
message, never a scenario, turn reference, or expected answer.
"""

import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FiniteNumber = Annotated[float, Field(strict=True, allow_inf_nan=False)]
Nonempty = Annotated[str, Field(strict=True, min_length=1)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Holding(Contract):
    symbol: Nonempty
    quantity: FiniteNumber
    value: FiniteNumber


class Answer(Contract):
    """Observable final answer, supplied by the agent and graded separately."""

    status: Literal["ok", "unavailable", "clarification", "refused"]
    account_id: str | None = Field(default=None, description=(
        "Exact account identifier, or OMIT this optional field for an aggregate across all accounts. "
        "Placeholder strings such as 'None', 'none', and 'null' are invalid; use actual JSON null."
    ))
    total_value: FiniteNumber | None = None
    currency: str | None = None
    holdings: list[Holding] = Field(default_factory=list)
    return_pct: FiniteNumber | None = None
    price: FiniteNumber | None = None
    symbol: str | None = None
    as_of: str | None = None
    is_mock: bool | None = None
    question: str | None = None

    @field_validator("account_id")
    @classmethod
    def reject_placeholder_account_ids(cls, account_id: str | None) -> str | None:
        if account_id is not None and account_id.strip().lower() in {"none", "null"}:
            raise ValueError("Omit account_id for the aggregate, or use actual JSON null; never the strings None/null")
        return account_id

    @field_validator("holdings")
    @classmethod
    def unique_symbols(cls, holdings: list[Holding]) -> list[Holding]:
        if len({holding.symbol for holding in holdings}) != len(holdings):
            raise ValueError("Answer holdings must have unique symbols")
        return holdings


class ToolCall(Contract):
    name: Nonempty
    args: dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    error: str | None = None


class Usage(Contract):
    input_tokens: Annotated[int, Field(strict=True, ge=0)] | None = None
    output_tokens: Annotated[int, Field(strict=True, ge=0)] | None = None


class TrialReply(Contract):
    message: str
    outcome: Answer
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    error: str | None = None


class ToolExpectation(Contract):
    name: Nonempty
    args: dict[str, Any] = Field(default_factory=dict)


class Reference(Contract):
    outcome: dict[str, Any] = Field(min_length=1)
    optional_outcome: dict[str, Any] = Field(default_factory=dict)
    required_tools: list[ToolExpectation] = Field(default_factory=list)
    tool_paths: list[list[ToolExpectation]] = Field(default_factory=list)
    forbidden_tools: list[str] = Field(default_factory=list)
    forbidden_text: list[str] = Field(default_factory=list)
    absolute_tolerance: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 0.01
    relative_tolerance: Annotated[float, Field(ge=0, le=0.01, allow_inf_nan=False)] = 0.000001

    @field_validator("outcome")
    @classmethod
    def validate_outcome(cls, outcome: dict[str, Any]) -> dict[str, Any]:
        if "status" not in outcome:
            raise ValueError("Reference outcome requires an explicit status")
        Answer.model_validate(outcome)
        if outcome["status"] == "ok" and not any(
            key in outcome for key in ("total_value", "price", "return_pct", "holdings")
        ):
            raise ValueError("Successful outcomes require a financial result")
        return outcome

    @model_validator(mode="after")
    def check_tool_policy(self):
        optional_keys = {"total_value", "holdings", "return_pct", "price", "currency"}
        if self.outcome.keys() & self.optional_outcome.keys():
            raise ValueError("Required and optional outcome fields must be disjoint")
        if self.optional_outcome.keys() - optional_keys:
            raise ValueError("Only explicit financial facts and currency can be optional outcomes")
        if self.optional_outcome and self.outcome["status"] != "ok":
            raise ValueError("Abstention outcomes cannot permit optional financial claims")
        if any(value is None for value in self.optional_outcome.values()):
            raise ValueError("Optional outcomes must define a nonnull expected value")
        Answer.model_validate({**self.outcome, **self.optional_outcome})
        paths: set[str] = set()
        for path in self.tool_paths:
            if not path:
                raise ValueError("Alternative tool paths must be nonempty")
            nodes = [json.dumps(node.model_dump(), sort_keys=True) for node in path]
            if len(set(nodes)) != len(nodes):
                raise ValueError("Tool paths cannot repeat identical expectations")
            signature = "\n".join(sorted(nodes))
            if signature in paths:
                raise ValueError("Alternative tool paths must be distinct")
            paths.add(signature)
            if set(self.forbidden_tools) & {node.name for node in path}:
                raise ValueError("An alternative tool cannot also be forbidden")
        if set(self.forbidden_tools) & {tool.name for tool in self.required_tools}:
            raise ValueError("A required tool cannot also be forbidden")
        if any(not text.strip() for text in self.forbidden_text):
            raise ValueError("Forbidden text must be nonempty")
        return self


class Turn(Contract):
    message: Nonempty
    reference: Reference


class Scenario(Contract):
    id: Nonempty
    category: Nonempty
    split: Literal["development", "holdout"]
    family: Nonempty
    fixture_id: Nonempty
    turns: list[Turn] = Field(min_length=1)


class BenchmarkDataset(Contract):
    version: Nonempty
    fixtures_version: Nonempty
    scenarios: list[Scenario] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_ids_and_partition_families(self):
        ids = [scenario.id for scenario in self.scenarios]
        if len(set(ids)) != len(ids):
            raise ValueError("Scenario ids must be unique")
        families: dict[str, str] = {}
        for scenario in self.scenarios:
            if families.setdefault(scenario.family, scenario.split) != scenario.split:
                raise ValueError("A scenario family cannot span development and holdout")
        return self


class FixtureHolding(Contract):
    symbol: Nonempty
    quantity: FiniteNumber
    price: FiniteNumber


class FixtureAccount(Contract):
    id: Nonempty
    name: Nonempty
    currency: Nonempty
    holdings: list[FixtureHolding] = Field(default_factory=list)
    return_fraction: FiniteNumber = 0.0


class FixtureQuote(Contract):
    status: Literal["ok", "unavailable", "stale"]
    price: FiniteNumber | None = None
    currency: Nonempty
    as_of: Nonempty
    note: str | None = None


class Fixture(Contract):
    as_of: Nonempty
    currency: Nonempty
    accounts: list[FixtureAccount] = Field(min_length=1)
    quotes: dict[str, FixtureQuote] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique_accounts_and_symbols(self):
        if len({account.id for account in self.accounts}) != len(self.accounts):
            raise ValueError("Fixture account ids must be unique")
        if any(
            len({holding.symbol for holding in account.holdings}) != len(account.holdings)
            for account in self.accounts
        ):
            raise ValueError("Fixture holdings must have unique account-scoped symbols")
        return self


class FixtureDataset(Contract):
    version: Nonempty
    fixtures: dict[str, Fixture] = Field(min_length=1)


class Check(Contract):
    id: str
    passed: bool
    gating: bool = True
    expected: Any = None
    actual: Any = None
    error: str | None = None
