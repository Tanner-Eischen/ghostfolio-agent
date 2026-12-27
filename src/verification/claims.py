"""Typed financial submissions. Only the server resolves and renders evidence."""

import math
from decimal import Decimal
from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, ConfigDict, Field

from src.verification.grounding import same_amount
from src.verification.observations import quote_age

PORTFOLIO = "portfolio_analysis"
MARKET = "market_data_lookup"


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    source: Literal["portfolio_analysis", "market_data_lookup", "transaction_categorize"]
    field: Literal[
        "total_value",
        "quantity",
        "price",
        "value",
        "allocation_pct",
        "relative_change",
        "cash_balance",
        "investments",
        "net_worth",
        "total_fees",
    ]
    value: float
    unit: str = Field(pattern=r"^(?:[A-Z]{3}|shares|%)$")
    symbol: str | None = Field(default=None, pattern=r"^[A-Z0-9][A-Z0-9.-]{0,19}$")
    account_id: str | None = Field(default=None, min_length=1, max_length=100)
    period: str | None = Field(default=None, max_length=16)


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    claims: list[Claim] = Field(min_length=1, max_length=12)


@tool(args_schema=Submission, return_direct=True)
def report_facts(claims: list[Claim]) -> str:
    """Finish a numeric answer after lookups. Use percentages in points and exact units."""
    # No access to the account or to the model here. Only the original arguments
    # and matched earlier tool observations are used by the finalizer.
    return "Submitted for verification"


def _single(rows):
    if len(rows) != 1:
        raise ValueError("Missing or ambiguous evidence")
    return rows[0]


def resolve(claim: Claim, evidence):
    """Return a canonical rendered proposition and its relative evidence path."""
    source = claim.source
    field = claim.field
    symbol = claim.symbol
    expected_tool = (
        MARKET
        if field == "price"
        else "transaction_categorize"
        if field == "total_fees"
        else PORTFOLIO
    )
    if source != expected_tool:
        raise ValueError("Wrong tool")
    scoped = [
        (i, o)
        for i, (tool_name, o) in enumerate(evidence)
        if tool_name == source
        and not o.get("error")
        and o.get("account_filter") == claim.account_id
    ]
    if field in {"quantity", "allocation_pct", "value", "price"}:
        if not symbol:
            raise ValueError("A security is required")
        collection = "data" if field == "price" else "holdings"
        i, parent, entry = _single(
            [
                (i, o, h)
                for i, o in scoped
                for h in o.get(collection, [])
                if h.get("symbol") == symbol
            ]
        )
        if field == "price":
            age = quote_age(entry.get("last_updated"))
            if age is None or not 0 <= age <= 3600:
                raise ValueError("No current quote")
        path = f"{collection}.{symbol}.{field}"
        expected = entry.get(field)
        unit = {"quantity": "shares", "allocation_pct": "%"}.get(
            field, entry.get("currency") if field == "price" else parent.get("currency")
        )
    else:
        if symbol:
            raise ValueError("Extraneous symbol")
        i, parent = _single(scoped)
        path = field
        if field == "relative_change":
            perf = parent.get("performance") or {}
            if not claim.period or perf.get("timeframe") != claim.period:
                raise ValueError("Wrong period")
            path = "performance.relative_change"
            expected = perf.get("relative_change")
            if type(expected) in (int, float):
                expected *= 100
            unit = "%"
        else:
            expected = parent.get(field)
            unit = parent.get("currency")
    if claim.period is not None and field != "relative_change":
        raise ValueError("Unexpected period")
    if type(expected) not in (int, float) or not math.isfinite(expected) or claim.unit != unit:
        raise ValueError("Wrong unit or unavailable value")
    if not same_amount(Decimal(str(claim.value)), expected, exact=field == "quantity"):
        raise ValueError("Wrong value")
    amount = f"{expected:,.2f}"
    account = f"account_id={claim.account_id} " if claim.account_id else ""
    if field == "quantity":
        label = f"You hold {Decimal(str(expected)).normalize():f} shares of {symbol}."
    elif field == "price":
        label = f"{symbol} is {unit} {amount}."
    elif field == "allocation_pct":
        label = f"{symbol} allocation is {amount}%."
    elif field == "value":
        label = f"{symbol} is worth {unit} {amount}."
    elif field == "relative_change":
        label = f"{claim.period} return is {amount}%."
    else:
        title = {
            "total_value": "Portfolio total",
            "net_worth": "Net worth",
            "investments": "Investments",
            "cash_balance": "Cash balance",
            "total_fees": "Fees",
        }[field]
        label = (
            f"{title} {'are' if field in ('total_fees', 'investments') else 'is'} {unit} {amount}."
        )
    return account + label, {"source": source, "result_index": i, "field": path, "unit": unit}


def render_claims(payload, evidence):
    claims = Submission.model_validate(payload, strict=True).claims
    bound = [resolve(c, evidence) for c in claims]
    refs = [ref for _, ref in bound]
    if len({(ref["result_index"], ref["field"]) for ref in refs}) != len(refs):
        raise ValueError("Duplicate claim")
    lines = [text for text, _ in bound]
    # Only include provider-declared missing symbols, never arbitrary model commentary.
    for name, item in evidence:
        if name == MARKET:
            lines.extend(f"{symbol} is unavailable." for symbol in item.get("errors", {}))
    return " ".join(lines), refs
