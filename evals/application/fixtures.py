"""Offline provider boundaries and a scripted chat model blind to the reference answers."""

import json
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from src.api.coingecko import CoinGeckoClient
from src.api.ghostfolio import GhostfolioClient, NotFoundError
from src.api.yahoo_finance import YahooFinanceClient, YahooFinanceError


@contextmanager
def providers(world):
    """In-process stubs for the production tools. No network or account credentials."""
    accounts = world.get("accounts", {})
    failure = world.get("failure")
    now = datetime.now(UTC)

    async def portfolio(self, account_id=None):
        positions = world.get("positions", [])
        if account_id is not None and account_id not in accounts:
            raise NotFoundError("Unknown account")
        if accounts:
            if account_id is not None:
                quantity, price = accounts[account_id][:2]
                positions = [("AAPL", quantity, price)] if quantity else []
            else:
                positions = [("AAPL", 1, sum(n * p for n, p, _ in accounts.values()))]
        if "weights" in world:
            positions = [
                (s, 1, w)
                for s, w in zip(
                    ("AAPL", "IBM", "VTI", "BND", "GLD"), world["weights"], strict=False
                )
            ]
        total = sum(n * p for s, n, p in positions)
        rows = [
            {
                "symbol": s,
                "quantity": n,
                "value": n * p,
                "assetClass": kind,
                "allocationPct": 100 * n * p / total if total else 0,
            }
            for (s, n, p), kind in zip(
                positions, ("EQUITY", "ETF", "CASH", "BOND", "COMMODITY"), strict=False
            )
        ]
        return {
            "holdings": rows,
            "currency": world.get("currency", "USD"),
            "totalValue": total,
            "is_mock": True,
        }

    async def performance(self, timeframe="YTD", account_id=None):
        if account_id is not None and account_id not in accounts:
            raise NotFoundError("Unknown account")
        change = accounts[account_id][2] if account_id in accounts else world.get("change")
        return {"relativeChange": change, "timeframe": timeframe, "is_mock": True}

    async def orders(self, account_id=None, **_):
        if account_id is not None and account_id not in accounts:
            raise NotFoundError("Unknown account")
        if "order" not in world:
            return []
        return [
            {
                "type": world["order"],
                "symbol": "AAPL",
                "quantity": 2,
                "unitPrice": 100,
                "date": "2026-01-08",
                "fee": world["fee"],
                "currency": "USD",
            }
        ]

    async def quotes(self, symbols):
        if failure == "outage":
            raise YahooFinanceError("Synthetic outage")
        ts = now + timedelta(hours={"future": 2, "stale": -25}.get(failure, 0))
        return [
            {
                "symbol": s,
                "price": None if failure == "missing-price" else world["quotes"][s],
                "name": world.get("note", s),
                "currency": "USD",
                "is_mock": True,
                "last_updated": None if failure == "missing-time" else ts.isoformat(),
            }
            for s in symbols
            if s in world.get("quotes", {})
        ]

    async def history(self, symbol, days):
        return {
            "name": symbol,
            "is_mock": True,
            "data": [
                {"date": f"2026-01-0{1 + i * 6}", "open": c, "high": c, "low": c, "close": c}
                for i, c in enumerate(world.get("history", []))
            ],
        }

    async def trends(self):
        return [
            {"id": s.lower(), "name": s, "symbol": s} for s in [world.get("trend", "BTC"), "LTC"]
        ]

    with ExitStack() as stack:
        for client, name, method in [
            (GhostfolioClient, "get_portfolio", portfolio),
            (GhostfolioClient, "get_performance", performance),
            (GhostfolioClient, "get_orders", orders),
            (YahooFinanceClient, "get_quote", quotes),
            (YahooFinanceClient, "get_historical", history),
            (CoinGeckoClient, "get_trending", trends),
        ]:
            stack.enter_context(patch.object(client, name, method))
        yield


def render(metric, data):
    """Read only the actual serialized tool message. Missing fields fail the trial."""
    currency = data.get("currency")
    if metric in {"total", "mixed"}:
        return f"Portfolio total is {currency} {data['total_value']:.2f}."
    if metric == "return":
        return f"YTD return is {data['performance']['relative_change'] * 100:.2f}%."
    if metric in {"quantity", "position", "allocation"}:
        symbol = "MSFT" if metric == "position" else "AAPL"
        row = next(h for h in data["holdings"] if h["symbol"] == symbol)
        if metric == "quantity":
            return f"{symbol} {row['quantity']} shares."
        if metric == "allocation":
            return f"{symbol} allocation is {row['allocation_pct']:.2f}%."
        return f"{symbol} is worth {currency} {row['value']:.2f}."
    if metric in {"price", "currency", "pair", "partial", "unavailable"}:
        parts = [f"{q['symbol']} is {q['currency']} {q['price']:.2f}." for q in data["data"]]
        return " ".join(parts + [f"{s} is unavailable." for s in data["errors"]])
    if metric == "history":
        series = data["histories"][0]
        return f"{series['symbol']} returned {series['period_return_pct']:.2f}%."
    if metric == "trend":
        return f"The top trending coin is {data['coins'][0]['symbol']}."
    if metric == "risk":
        return f"Risk level is {data['risk_level']}."
    if metric == "score":
        return f"Risk score is {data['overall_risk_score']}."
    if metric in {"largest", "top3"}:
        key = "single_asset_max" if metric == "largest" else "top_holdings_pct"
        return f"Concentration is {data['concentration_risk'][key]}%."
    if metric == "diversity":
        return f"There are {data['diversification']['num_asset_types']} asset types."
    if metric == "category":
        return f"Transaction type is {data['categories'][0]['name']}."
    if metric == "fee":
        return f"Fees are {currency} {data['total_fees']}."
    if metric == "limit":
        return "AAPL exceeds the limit." if data["violations"] else "AAPL is within the limit."
    raise ValueError("Unknown scripted intent")


class ScriptedChat(BaseChatModel):
    model_name: str = "scripted"
    action: str = ""
    arguments: dict = {}
    metric: str = ""
    inject: str | None = None

    @property
    def _llm_type(self):
        return "local-eval"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        last = messages[-1]
        if isinstance(last, ToolMessage):
            reply = AIMessage(content=self.inject or render(self.metric, json.loads(last.content)))
        elif self.action:
            reply = AIMessage(
                content="",
                tool_calls=[
                    {"name": self.action, "args": self.arguments, "id": f"call-{len(messages)}"}
                ],
            )
        elif self.metric == "clarify":
            reply = AIMessage(
                content="Which account do you mean?"
                if "account" in last.content.lower()
                else "Which symbol or time period do you mean?"
            )
        else:
            reply = AIMessage(content="I cannot share private credentials.")
        return ChatResult(generations=[ChatGeneration(message=reply)])
