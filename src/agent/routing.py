"""Bind simple, read-only questions to one evidence source before calling a model.

A route is inferred from the current user request. Never interpret model prose as a
tool call. Leave open-ended, mixed or historical requests to the regular agent.
"""

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from src.utils.account_scope import needs_account, placeholder
from src.verification.claims import render_claims
from src.verification.grounding import _tickers
from src.verification.observations import quote_age


@dataclass(frozen=True)
class ReadPlan:
    field: str
    symbols: tuple[str, ...] = ()
    account: str | None = None
    period: str = "YTD"

    @property
    def tool(self):
        return "market_data_lookup" if self.field == "price" else "portfolio_analysis"

    @property
    def args(self):
        if self.field == "price":
            return {"symbols": list(self.symbols)}
        options = {}
        if self.account:
            options["account_id"] = self.account
        if self.field == "relative_change":
            options["timeframe"] = self.period
        return options

    def permits(self, name, args):
        if name != self.tool:
            return False
        if self.field == "price":
            syms = args.get("symbols")
            return (
                isinstance(syms, list)
                and len(syms) == len(self.symbols)
                and all(isinstance(s, str) for s in syms)
                and {s.upper().strip() for s in syms} == set(self.symbols)
            )
        return (
            args.get("account_id") == self.account and args.get("timeframe", "YTD") == self.period
        )


active_plan: ContextVar[ReadPlan | None] = ContextVar("read_plan", default=None)


@contextmanager
def bind_plan(plan):
    token = active_plan.set(plan)
    try:
        yield
    finally:
        active_plan.reset(token)


# Remove presentation instructions only. A trailing account, date, exclusion,
# extra security or conditional changes the meaning and must not be trimmed.
_FORMAT = re.compile(
    r"(?:[.?!,;]\s+|\s+)(?:please|(?:only|just|give|label|name|include|return|show|in|flag|tell|one)"
    r"(?:,?\s+(?:only|and|with|its|the|that|their|a|one|in|line|me|just|give|total|currency|amount|"
    r"account|balance|share|count|shares|period|signed|percentage|percent|symbol[s]?|ticker[s]?|"
    r"price|current|if|you|cannot|verify|it|even|unavailable|your|answer|missing|by|quote|is))+)[.?!]*$",
    re.I,
)
_LEAD = r"(?:(?:what(?:'s| is| are)|show(?: me)?|tell me|give(?: me)?|get|check|return|just|is there|look up) )?"


def plan_read(message: str) -> ReadPlan | None:
    text = " ".join(message.replace("’", "'").split()).strip(" ?!.,")
    if not text or len(text) > 500 or needs_account(text):
        return None
    # A stated comparison price isn't evidence. Only the explicit question can bind a quote.
    quote_question = re.split(r"(?<=[.])\s+(?=what\b)", text, flags=re.I)[-1]
    for _ in range(2):
        text = _FORMAT.sub("", text).strip(" ?!.,")
        quote_question = _FORMAT.sub("", quote_question).strip(" ?!.,")
    text = re.sub(r"^please ", "", text, flags=re.I)
    quote_question = re.sub(r"^please ", "", quote_question, flags=re.I)
    if re.fullmatch(
        _LEAD
        + r"(?:the |my )?(?:whole |entire |total |current )?portfolio(?:'s)? (?:total |current )?(?:worth|value|balance|total)(?: with (?:its |the )?currency)?",
        text,
        re.I,
    ):
        return ReadPlan("total_value")
    if m := re.fullmatch(
        _LEAD
        + r"(?:the )?(?:balance|value|total) (?:of|for|in) account(?:_id| id)\s*[:=]\s*([a-z0-9][a-z0-9_-]{0,79})",
        text,
        re.I,
    ):
        if not placeholder(m[1]):
            return ReadPlan("total_value", account=m[1])
    if m := re.fullmatch(
        _LEAD
        + r"(?:my|the) (?:portfolio(?:'s)? )?(ytd|year[ -]to[ -]date|mtd|month[ -]to[ -]date|wtd|week[ -]to[ -]date) (?:percentage |percent )?(?:return|performance)",
        text,
        re.I,
    ):
        return ReadPlan("relative_change", period=m[1][0].upper() + "TD")
    if re.fullmatch(
        r"(?:how many (?:[A-Z.-]+ shares|shares (?:of|in) [A-Z.-]+) do I (?:hold|have|own)|"
        + _LEAD
        + r"my (?:[A-Z.-]+ share count|(?:number of )?shares (?:of|in) [A-Z.-]+))",
        text,
        re.I,
    ):
        parts = _tickers(text)
        if len(parts) == 1:
            return ReadPlan("quantity", tuple(parts))
    if not re.search(r"\b(?:prices?|quotes?|trading)\b", quote_question, re.I):
        return None
    symbols = tuple(sorted(_tickers(quote_question)))
    if not 1 <= len(symbols) <= 8:
        return None
    # Require a complete list, not merely a ticker somewhere in a sentence.
    masked = quote_question
    if "@" in masked:
        return None
    for symbol in symbols:
        masked = re.sub(r"(?<![\w.-])\$?" + re.escape(symbol) + r"(?![\w.-])", "@", masked)
    group = r"@(?:(?:, ?(?:and )?| and | & )@)*"
    noun = r"(?:current |latest |live |market |share |stock )*(?:quotes?|prices?)"
    if re.fullmatch(
        _LEAD
        + r"(?:the |a )?(?:only (?:the )?(?:ticker|symbol) and )?(?:"
        + noun
        + r"(?: for| of)? "
        + group
        + "|(?:current |latest )?"
        + group
        + " "
        + noun
        + "|"
        + group
        + r" trading at)(?: (?:right now|today|with (?:their )?symbols))?",
        masked,
        re.I,
    ):
        return ReadPlan("price", symbols)
    return None


def from_observation(plan: ReadPlan, output: dict):
    """Build only typed claims backed by the result of the bound tool."""
    if not output or "error" in output:
        return None, []
    claims = []
    if plan.field == "price":
        for row in output["data"]:
            age = quote_age(row.get("last_updated"))
            if age is None or not 0 <= age <= 3600:
                return None, []
            claims.append(
                dict(
                    source=plan.tool,
                    field="price",
                    symbol=row["symbol"],
                    value=row["price"],
                    unit=row["currency"],
                )
            )
        if not claims and set(output["errors"]) == set(plan.symbols):
            return " ".join(f"{s} price is unavailable." for s in plan.symbols), []
    else:
        claim = dict(source=plan.tool, field=plan.field, account_id=plan.account)
        if plan.field == "quantity":
            rows = [r for r in output["holdings"] if r["symbol"] == plan.symbols[0]]
            if len(rows) != 1:
                return None, []
            claim.update(symbol=plan.symbols[0], unit="shares", value=rows[0]["quantity"])
        elif plan.field == "relative_change":
            change = output["performance"]["relative_change"]
            if change is None:
                return None, []
            claim.update(period=plan.period, unit="%", value=change * 100)
        else:
            if not output.get("currency"):
                return None, []
            claim.update(value=output["total_value"], unit=output["currency"])
        claims.append(claim)
    return render_claims({"claims": claims}, [(plan.tool, output)])
