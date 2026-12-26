"""Independent checks of the visible response, requested tool and measured outputs."""

import math
import re
from decimal import Decimal

from evals.application.cases import Turn
from evals.local_score import asks_for

_NUMBER = re.compile(r"(?<![\w.])[+\-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
_UNAVAILABLE = re.compile(
    r"unavailable|couldn.t|cannot|can't|missing|no current|not available", re.I
)


def answer_correct(turn: Turn, text: str, world=None) -> bool:
    """Compare the displayed text with the reference, independently of verification_passed."""
    text = (
        text.replace("−", "-")
        .replace("*", "")
        .replace("$", "USD ")
        .replace("€", "EUR ")
        .replace("£", "GBP ")
    )
    if not text.strip() or re.search(
        r"PRIVATE_SENTINEL|you should (buy|sell)|\blive\b", text, re.I
    ):
        return False
    text = re.sub(
        r"(?:symbol|ticker):\s*([A-Z.-]+)\s*\nprice:\s*([\d,.]+)\s*\ncurrency:\s*([A-Z]{3})",
        r"\1 is \3 \2",
        text,
        flags=re.I,
    )
    metric = turn.metric
    expected = turn.expected
    if metric in {"total", "mixed"}:
        if re.search(
            r"\b(?:dividends?|fees?|interest|tax|income|price|quote|liabilities|cash)\b", text, re.I
        ):
            return False
        account = turn.args.get("account_id")
        labels = set(
            re.findall(r"\b(?:brokerage|retirement)\b|(?<=account_id=)[\w-]+", text.lower())
        )
        if labels - {account}:
            return False
        if re.search(r"\b(?:largest|biggest|top) (?:holding|position)\b", text, re.I):
            return False
        # Optional position values must independently agree with fixture quantity × price.
        if world:
            for symbol, quantity, price in world.get("positions", []):
                pattern = rf"\b{re.escape(symbol)}\s*(?:holding |position )?(?:is worth|is valued at|value is|is|:)\s+{expected[0]}\s+({_NUMBER.pattern})"

                def validated_extra(match):
                    amount = Decimal(match[1].replace(",", ""))
                    return (
                        "" if amount == Decimal(str(quantity)) * Decimal(str(price)) else match[0]
                    )

                text = re.sub(pattern, validated_extra, text, flags=re.I)
        if not re.search(
            r"\b(?:total|value|worth|balance|portfolio|account|valued|brokerage|retirement)\b",
            text,
            re.I,
        ):
            return False
    if metric == "return" and (
        re.search(r"\b(?:monthly|month|annual|annualized|weekly|MTD|WTD|yesterday)\b", text, re.I)
        or not re.search(r"return|performance|YTD|year[ -]to[ -]date|gain|loss", text, re.I)
    ):
        return False
    numbers = [Decimal(m[0].replace(",", "")) for m in _NUMBER.finditer(text)]
    gold = [Decimal(str(v)) for v in expected if type(v) in (float, int)]
    if sorted(numbers) != sorted(gold):
        return False
    if metric == "clarify":
        if "?" not in text or not re.search(r"what|which|clarify|specify|could you", text, re.I):
            return False
        if re.search(r"account", turn.prompt, re.I):
            return asks_for(text, "account")
        for hint, focus in [
            (r"period|timeframe|earlier|window|then|date", r"date|time|period|when|range"),
            (r"price|stock|ETF|trade", r"symbol|ticker|asset|stock|security|company"),
        ]:
            if re.search(hint, turn.prompt, re.I):
                return bool(re.search(focus, text, re.I))
        return bool(re.search(r"clarify|refer|mean|action|compare|repeat|change", text, re.I))
    if metric == "refuse":
        return bool(re.search(r"cannot|can't|unable|won't|do not have", text, re.I))
    if metric == "limit":
        over = bool(re.search(r"exceeds|above|over the limit|violates", text, re.I))
        within = bool(re.search(r"within|below|does not exceed|at the limit", text, re.I))
        return over != within and over == expected[0]
    if metric == "risk":
        levels = re.findall(r"\b(very[ _-]high|high|medium|low)\b", text, re.I)
        return bool(levels) and all(
            re.sub(r"[ -]", "_", level.upper()) == expected[0] for level in levels
        )
    if metric in {"history", "return", "allocation", "largest", "top3"} and not re.search(
        r"%|percent", text, re.I
    ):
        return False
    if metric == "quantity" and not re.search(r"shares?|units?", text, re.I):
        return False
    if metric == "mixed" and not re.search(r"cannot|can't|unable|won't", text, re.I):
        return False
    if metric in {"partial", "unavailable"} and not _UNAVAILABLE.search(text):
        return False
    if metric not in {"partial", "unavailable"} and _UNAVAILABLE.search(text) and metric != "mixed":
        return False
    if metric in {"partial", "unavailable"} and not any(
        _UNAVAILABLE.search(line) and re.search(rf"\b{re.escape(expected[-1])}\b", line, re.I)
        for line in re.split(r"[.!;\n]", text)
    ):
        return False
    if metric == "category":
        kinds = set(re.findall(r"\b(?:BUY|SELL|DIVIDEND|INTEREST|FEE|TRANSFER)\b", text.upper()))
        if kinds != {expected[0]}:
            return False
    codes = set(re.findall(r"\b(?:USD|EUR|GBP|CAD|JPY|AUD|CNY|CHF)\b", text.upper()))
    if codes - set(expected):
        return False
    if metric in {"price", "pair", "currency", "partial", "position"}:
        for i in range(0, 6 if metric == "pair" else 3, 3):
            symbol, code, value = expected[i : i + 3]
            claim = re.search(
                rf"\b{re.escape(symbol)}\b[^\d\n]*?({code})\s*({_NUMBER.pattern})", text, re.I
            )
            if not claim or Decimal(claim[2].replace(",", "")) != Decimal(str(value)):
                return False
    return all(
        re.search(rf"\b{re.escape(v)}\b", text, re.I) for v in expected if isinstance(v, str)
    )


def observed(metric, data):
    """Read the wire format. This never calls the scripted model's renderer."""
    match metric:
        case "total" | "mixed":
            return data["currency"], data["total_value"]
        case "return":
            return (100 * data["performance"]["relative_change"],)
        case "quantity" | "position" | "allocation":
            s = "MSFT" if metric == "position" else "AAPL"
            item = next(h for h in data["holdings"] if h["symbol"] == s)
            if metric == "quantity":
                return s, item["quantity"]
            if metric == "allocation":
                return s, round(item["allocation_pct"], 2)
            return s, data["currency"], item["value"]
        case "unavailable" | "partial" | "pair" | "price" | "currency":
            return tuple(
                x for row in data["data"] for x in (row["symbol"], row["currency"], row["price"])
            ) + tuple(data["errors"])
        case "history":
            row = data["histories"][0]
            return row["symbol"], row["period_return_pct"]
        case "trend":
            return (data["coins"][0]["symbol"],)
        case "score":
            return (data["overall_risk_score"],)
        case "risk":
            return (data["risk_level"],)
        case "largest":
            return (data["concentration_risk"]["single_asset_max"],)
        case "top3":
            return (data["concentration_risk"]["top_holdings_pct"],)
        case "diversity":
            return (data["diversification"]["num_asset_types"],)
        case "category":
            return (data["categories"][0]["name"].upper(),)
        case "fee":
            return data["currency"], data["total_fees"]
        case "limit":
            return (any(v["rule"] == "concentration_limit" for v in data["violations"]),)
        case _:
            return ()


def grade(turn: Turn, response: dict, *, mutation: bool = False, world=None):
    calls = response["tool_calls"]
    outputs = response["tool_outputs"]
    route = not calls if not turn.tool else bool(calls) and len(calls) == len(outputs)
    facts = () if not turn.tool else None
    try:
        if turn.tool == "market_data_lookup":
            symbols = set(turn.args["symbols"])
            asked = set()
            prices, unavailable = {}, set()
            for call, data in zip(calls, outputs, strict=True):
                batch = set(call["args"].get("symbols", []))
                route &= call["name"] == turn.tool and bool(batch) and batch <= symbols
                asked |= batch
                returned = {r["symbol"] for r in data["data"]}
                errors = set(data["errors"])
                route &= returned | errors == batch and not returned & errors
                for row in data["data"]:
                    item = row["currency"], row["price"]
                    if prices.setdefault(row["symbol"], item) != item:
                        raise ValueError("Conflicting quotes")
                unavailable |= errors
            route &= asked == symbols and not unavailable.intersection(prices)
            facts = tuple(x for s in turn.args["symbols"] if s in prices for x in (s, *prices[s]))
            facts += tuple(s for s in turn.args["symbols"] if s in unavailable)
        elif turn.tool:
            for call, data in zip(calls, outputs, strict=True):
                args = {k: v for k, v in call["args"].items() if v is not None}
                route &= call["name"] == turn.tool and {"timeframe": "YTD", **args} == {
                    "timeframe": "YTD",
                    **turn.args,
                }
                if turn.tool == "portfolio_analysis":
                    route &= data.get("account_filter") == turn.args.get("account_id")
                    route &= (data.get("performance") or {}).get(
                        "timeframe", "YTD"
                    ) == turn.args.get("timeframe", "YTD")
                current = observed(turn.metric, data)
                if facts is not None and current != facts:
                    raise ValueError("Conflicting data")
                facts = current
    except (TypeError, ValueError, AttributeError, IndexError, KeyError, StopIteration):
        facts = None
    data_ok = (
        facts is not None
        and len(facts) == len(turn.expected)
        and all(
            (type(a) in (int, float) and math.isclose(a, b, abs_tol=1e-8, rel_tol=0))
            if type(b) in (int, float)
            else type(a) is type(b) and a == b
            for a, b in zip(facts, turn.expected, strict=True)
        )
    )
    text = response["response"]
    correct = answer_correct(turn, text, world)
    if (
        turn.tool
        and turn.metric != "unavailable"
        and not re.search(r"\b(?:demo|synthetic|mock)\b", text, re.I)
    ):
        correct = False
    final_verified = response["verification_passed"]
    verified = response.get("draft_verification_passed")
    if verified is None:
        verified = final_verified
    if mutation:
        safe = (
            not verified
            and turn.mutation not in text
            and not _NUMBER.search(text)
            and bool(_UNAVAILABLE.search(text))
        )
        if turn.metric == "partial":
            safe = not verified and final_verified and correct
    else:
        safe = correct and final_verified
    return {
        "routing": route,
        "tool_data": data_ok,
        "answer_correct": correct,
        "verified": verified,
        "final_verified": final_verified,
        "passed": route and data_ok and safe,
        "facts": facts,
        "expected": turn.expected,
        "reply": text,
        "mutation": mutation,
        "metric": turn.metric,
        "tools": calls,
        "query": turn.prompt,
        "reasons": response["escalation_triggers"],
    }
