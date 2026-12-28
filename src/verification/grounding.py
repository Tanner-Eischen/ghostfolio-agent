"""Bind visible financial claims to scoped tool fields before releasing a reply."""

import math
import re
from decimal import Decimal, InvalidOperation

from src.utils.account_scope import needs_account, placeholder, safe_question
from src.verification.observations import includes_demo_data, quote_rows

_CODES = (
    r"USD|EUR|GBP|CAD|CHF|JPY|CNY|INR|AUD|NZD|SEK|DKK|NOK|BRL|HKD|SGD|MXN|ZAR|PLN|KRW|TWD|TRY|ILS"
)
_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "₹": "INR"}
_NUMBER = re.compile(
    rf"(?<![\w.])(?P<sign>[+\-]?)\s*(?P<pre>[$€£¥₹]|(?:{_CODES})\b)?\s*"
    rf"(?P<n>[+-]?(?:\d{{1,3}}(?:,\d{{3}})+|\d+)(?:\.\d+)?|[+-]?\.\d+)"
    rf"(?P<unit>\s*(?:%|percent\b|shares?\b|units?\b|(?:{_CODES})\b))?",
    re.I,
)
_TOTAL = re.compile(
    r"\b(?:total|worth|balances?|portfolio value|account value|value of|valued at)\b", re.I
)
_RETURN = re.compile(r"\b(?:returns?|performance|lost|gained|gain|loss)\b", re.I)
_ABSENT = re.compile(
    r"unavailable|couldn.t|cannot|can't|no (?:current|data|price|quote|holdings)|missing|unable|unknown|not available|not found|which account",
    re.I,
)
_PERIOD = re.compile(r"\b(?:YTD|MTD|WTD|1Y|5Y|today)\b", re.I)


def same_amount(actual, expected, *, exact=False):
    if (
        isinstance(expected, bool)
        or not isinstance(expected, (float, int, Decimal))
        or not math.isfinite(expected)
    ):
        return False
    try:
        truth = Decimal(str(expected))
        if exact or not truth or not actual or (truth < 0) != (actual < 0):
            return truth == actual
        return truth.quantize(Decimal(".01")) == actual.quantize(Decimal(".01"))
    except InvalidOperation:
        return False


def _mentioned(text, name):
    return bool(name and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I))


def _accounts(text):
    return {
        name.casefold()
        for name in re.findall(r"\b(?:brokerage|retirement)\b|(?<=account_id=)[\w-]+", text, re.I)
    }


def _names(portfolio):
    return {str(portfolio.get(k) or "").casefold() for k in ("account_filter", "account_name")} - {
        ""
    }


def combined_evidence(outputs, query):
    """Derive a sum only for an explicit, complete list of disjoint account IDs."""
    names = _accounts(query)
    if len(names) < 2 or not re.search(r"\b(combined|together|sum|total)\b", query, re.I):
        return None
    if re.search(r"\ball accounts\b", query, re.I) or any(o.get("error") for o in outputs):
        return None
    parts = [o for o in outputs if "total_value" in o and "total_transactions" not in o]
    if len(parts) != len(names) or len({p.get("account_filter") for p in parts}) != len(parts):
        return None
    if any(not p.get("account_filter") or len(_names(p) & names) != 1 for p in parts):
        return None
    if set().union(*map(_names, parts)) & names != names:
        return None
    currencies = {p.get("currency") for p in parts}
    if len(currencies) != 1 or not parts[0].get("currency"):
        return None
    if any(
        type(p["total_value"]) not in (float, int) or not math.isfinite(p["total_value"])
        for p in parts
    ):
        return None
    total = sum(Decimal(str(p["total_value"])) for p in parts)
    return {"combined_total": float(total), "currency": parts[0]["currency"]}


def _scope(portfolios, clause, query):
    named = _accounts(clause) or _accounts(query)
    if named:
        selected = [p for p in portfolios if _names(p) & named]
        return selected[0] if len(selected) == 1 else {}
    if len(portfolios) == 1:
        return portfolios[0]
    for text in (clause, query):
        found = [
            p
            for p in portfolios
            if _mentioned(text, p.get("account_filter")) or _mentioned(text, p.get("account_name"))
        ]
        if len(found) == 1:
            return found[0]
    return {}


def _value(match):
    number = Decimal(match["n"].replace(",", ""))
    return -abs(number) if match["sign"] == "-" else number


def _currency(match):
    prefix = (match["pre"] or "").upper()
    unit = (match["unit"] or "").strip().upper()
    return _SYMBOLS.get(prefix, prefix) or (unit if re.fullmatch(_CODES, unit) else "")


def _tickers(query):
    # Only infer explicit uppercase symbols. Names require normal tool resolution.
    reserved = set(_CODES.split("|")) | {
        "YTD",
        "MTD",
        "WTD",
        "ETF",
        "ETFS",
        "IRA",
        "API",
        "USD",
        "THE",
        "AND",
        "FOR",
        "MY",
        "WHAT",
        "IS",
        "OF",
        "PRICE",
        "GET",
        "QUOTE",
        "IN",
        "MAX",
        "TODAY",
        "HOW",
        "NOW",
    }
    return set(re.findall(r"\b[A-Z]{2,5}(?:[.-][A-Z]{1,3})?\b", query)) - reserved


def share_count_symbol(query: str) -> str | None:
    """Only recognize a single unambiguous, current share quantity."""
    symbols = _tickers(query)
    if len(symbols) != 1 or not re.search(
        r"\b(share count|how many shares|number of shares)\b", query, re.I
    ):
        return None
    symbol = next(iter(symbols))
    # Exclude named accounts, dates, instructions, comparisons and hypotheticals.
    rest = re.sub(rf"(?<!\w){re.escape(symbol)}(?!\w)", "", query)
    rest = re.sub(
        r"\b(?:and|about|how|many|my|of|shares?|count|number|do|i|have|hold|own|what|is|the|"
        r"current|for|show|me|give|please|just|only)\b",
        "",
        rest,
        flags=re.I,
    )
    return symbol if not rest.strip(" .,!?\t\n") else None


def _risk_issue(item, text, query):
    concentration = item.get("concentration_risk") or {}
    for pattern, expected, percent in [
        (r"\b(?:single|largest|max(?:imum)?)\b", concentration.get("single_asset_max"), True),
        (r"\btop (?:three|3)\b", concentration.get("top_holdings_pct"), True),
        (r"\basset types?\b", (item.get("diversification") or {}).get("num_asset_types"), False),
        (r"\brisk score\b", item.get("overall_risk_score", item.get("risk_score")), False),
    ]:
        if re.search(pattern, query, re.I) and not re.search(r"\b(?:and|also)\b", query, re.I):
            cleaned = re.sub(r"\btop 3\b|(?:/|out of)\s*100\b", "", text, flags=re.I)
            claims = list(_NUMBER.finditer(cleaned))
            if not claims or any(
                not same_amount(_value(m), expected)
                or bool(_currency(m))
                or percent != bool(re.search(r"%|percent", m["unit"] or "", re.I))
                for m in claims
            ):
                return "Risk metric does not match the assessment"
    levels = re.findall(r"\b(very[ _-]high|high|medium|low)\b", text, re.I)
    if re.search(r"risk (?:level|band)", query, re.I) and not levels:
        return "Missing risk level"
    if re.search("risk", text + " " + query, re.I) and any(
        re.sub(r"[- ]", "_", level.upper()) != item["risk_level"] for level in levels
    ):
        return "Risk level does not match the assessment"
    return None


def _periods(text):
    result = {period.upper() for period in _PERIOD.findall(text)}
    for pattern, period in [
        (r"year[ -]to[ -]date|this year", "YTD"),
        (r"month[ -]to[ -]date|this month", "MTD"),
        (r"week[ -]to[ -]date|this week", "WTD"),
        (r"\bmonthly\b|last month", "MONTH"),
        (r"\bannual(?:ized)?\b|last year", "ANNUAL"),
    ]:
        if re.search(pattern, text, re.I):
            result.add(period)
    return result


def _rank_issue(rows, text):
    if not rows or not re.search(
        r"\b(?:largest|biggest|top|heaviest)\s+(?:holding|position|allocation)\b", text, re.I
    ):
        return False
    labeled = [row for row in rows if _mentioned(text, row.get("symbol"))]
    amount = lambda row: row.get("value", row.get("percentage"))
    return (
        bool(labeled)
        and all(isinstance(amount(row), (float, int)) for row in rows)
        and any(amount(row) != max(map(amount, rows)) for row in labeled)
    )


def _join_quote_fields(text):
    """Bind one adjacent, labeled ticker/price/currency block without crossing rows."""
    return re.sub(
        rf"^[ \t-]*(?:ticker|symbol):[ \t]*([A-Z][A-Z.-]{{0,9}})[ \t]*\r?\n"
        rf"[ \t-]*price:[ \t]*([+-]?\d[\d,]*(?:\.\d+)?)[ \t]*\r?\n"
        rf"[ \t-]*currency:[ \t]*({_CODES})[ \t]*$",
        r"\1 price is \3 \2",
        text,
        flags=re.I | re.M,
    )


_SHARE_ROW = re.compile(
    r"(?:-[ \t]+)?(?:(?:symbol|ticker):[ \t]*)?(?P<symbol>[A-Z][A-Z0-9-]{0,19}):?[ \t]*\r?\n"
    r"[ \t]*(?:(?:quantity|share count):[ \t]*)?"
    r"(?P<count>[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)[ \t]+(?P<unit>shares?|units?)\.?",
    re.I | re.ASCII,
)


def _join_share_rows(text, portfolios, query):
    """Normalize adjacent ticker and quantity lines only inside an unambiguous list."""
    if "\n" not in text or not portfolios:
        return text
    lines = text.strip().splitlines()
    if lines and lines[0].strip().casefold() == "demo data.":
        lines = lines[1:]
    if not lines or len(lines) % 2:
        return text
    portfolio = _scope(portfolios, "", query)
    holdings = portfolio.get("holdings", [])
    rows = []
    for index in range(0, len(lines), 2):
        pair = lines[index].strip() + "\n" + lines[index + 1].strip()
        match = _SHARE_ROW.fullmatch(pair)
        if not match:
            # Do not attach an orphaned quantity across a heading, gap, or other claim.
            return text
        symbol = match["symbol"].upper()
        if sum(h.get("symbol") == symbol for h in holdings) != 1:
            return text
        rows.append(f"{symbol} {match['count']} {match['unit']}")
    return "\n".join(rows)


def check_financial_answer(text: str, outputs: list[dict], query: str) -> list[str]:
    """Return only safe reason strings. Do not expose the rejected text or tool data."""
    text = _join_quote_fields(text.replace("−", "-").replace("*", ""))
    portfolios = [p for p in outputs if "total_value" in p and "total_transactions" not in p]
    quotes = {q["symbol"]: q for q in quote_rows(outputs) if q.get("symbol")}
    missing = {s for o in outputs if isinstance(o.get("errors"), dict) for s in o["errors"]}
    if not text.strip():
        return ["Missing answer"]
    if needs_account(query) or any(
        placeholder(o.get("account_filter"))
        or placeholder(o.get("account_id"))
        or o.get("error") == "account_required"
        for o in outputs
    ):
        return (
            [] if safe_question(text) else ["Clarify the requested account before reporting values"]
        )
    if re.search(r"\b(?:you should|I recommend you|you must)\s+(?:buy|sell|short)\b", text, re.I):
        return ["Specific trade instructions are unsupported"]
    if includes_demo_data(outputs) and re.search(
        r"\b(?:live|real.time)\b",
        re.sub(
            r"\b(?:not|no) (?:live|real.time)\b|"
            r"\bfor (?:live|real.time) (?:data|performance|prices|accuracy),? (?:ensure|connect|configure)\b",
            "",
            text,
            flags=re.I,
        ),
        re.I,
    ):
        return ["Demo data cannot support a live claim"]
    wants_quote = bool(re.search(r"\b(?:prices?|quotes?|trading)\b", query, re.I))
    wants_balance = bool(
        re.search(
            r"\b(?:portfolio (?:total|value|worth|balance)|(?:total|entire|whole) portfolio|account balance)\b",
            query,
            re.I,
        )
    )
    if wants_quote and not (quotes or missing) and not any(o.get("histories") for o in outputs):
        if not _ABSENT.search(text) and "?" not in text:
            return ["Missing requested quote evidence"]
    if wants_balance and not portfolios and not _ABSENT.search(text) and "?" not in text:
        return ["Missing portfolio evidence"]
    for item in outputs:
        ranked = item.get("holdings") or (item.get("concentration_risk") or {}).get("top_holdings")
        if any(_rank_issue(ranked, line) for line in re.split(r"[.!\n;]", text)):
            return ["Largest holding does not match the portfolio"]
        if "risk_level" in item and (issue := _risk_issue(item, text, query)):
            return [issue]
        if item.get("histories") and _RETURN.search(query):
            for series in item["histories"]:
                if re.search(r"\b(?:week|7 days)\b", query, re.I) and series["period_days"] != 7:
                    return ["Wrong price history period"]
                claims = [
                    m
                    for line in re.split(r"[\n;!?]|\.(?!\d)", text)
                    if _mentioned(line, series["symbol"])
                    for m in _NUMBER.finditer(line)
                    if re.search(r"%|percent", m["unit"] or "", re.I)
                ]
                if not claims or any(
                    not same_amount(_value(m), series.get("period_return_pct")) for m in claims
                ):
                    return ["Historical return does not match the requested symbol"]
        if "categories" in item:
            kinds = {c["name"].upper() for c in item["categories"]}
            if any(
                v.upper() not in kinds
                for v in re.findall(r"\b(buy|sell|dividend|fee|transfer|interest)\b", text, re.I)
            ):
                return ["Unsupported transaction category"]
            if "fee" in query.lower():
                amounts = list(_NUMBER.finditer(text))
                if not amounts or any(
                    not same_amount(_value(m), item.get("total_fees"))
                    or _currency(m) != item.get("currency")
                    for m in amounts
                ):
                    return ["Unsupported transaction fees"]
        if "coins" in item and re.search(
            r"\b(?:top|first|leading|leads)\b", query + " " + text, re.I
        ):
            if not item["coins"]:
                if not _ABSENT.search(text):
                    return ["No trending coin evidence"]
            elif not _mentioned(text, item["coins"][0]["symbol"]):
                return ["Unsupported trending coin"]
        if "compliant" in item and "concentration" in query.lower():
            exceeded = any(v.get("rule") == "concentration_limit" for v in item["violations"])
            if (exceeded and "within" in text.lower()) or (
                not exceeded and "exceeds" in text.lower()
            ):
                return ["Unsupported concentration verdict"]
    if (
        outputs
        and all(o.get("error") for o in outputs)
        and not _ABSENT.search(text)
        and "?" not in text
    ):
        return ["Tool failed to provide financial evidence"]
    if not (portfolios or quotes or missing):
        if share_count_symbol(query) and (not outputs or all(o.get("error") for o in outputs)):
            return ["Missing current share quantity"]
        if (
            (not outputs or all(o.get("error") for o in outputs))
            and not _ABSENT.search(text)
            and "?" not in text
            and re.search(
                r"\b(?:your (?:portfolio|account|balance|holdings)|you own|risk level is|price is)\b",
                text,
                re.I,
            )
            and re.search(r"\b(?:is|are|own|worth|gained|lost)\b", text, re.I)
        ):
            return ["Missing financial evidence"]
        if (
            (not outputs or all(o.get("error") for o in outputs))
            and re.search(r"\d", text)
            and (
                re.search(
                    r"[$€£%]|\b(?:price|account|portfolio|return|shares|balance|quote)\b",
                    text + " " + query,
                    re.I,
                )
            )
        ):
            return ["Missing financial evidence"]
        return []
    issues = set()
    price_claims = set()
    total_seen = return_seen = False
    clean = _join_share_rows(text, portfolios, query)
    requested = _tickers(query)
    if (
        (quotes or missing)
        and re.search("price|quote|trading", query, re.I)
        and any(
            not (_mentioned(text, symbol) and _ABSENT.search(text))
            for symbol in requested - set(quotes) - missing
        )
    ):
        issues.add("Missing evidence for requested symbol")
    holding_claims = set()
    account_names = set().union(*map(_names, portfolios))
    missing_accounts = (_accounts(query) - account_names) | {
        str(item["account_id"]).casefold()
        for item in outputs
        if item.get("error") and item.get("account_id")
    }
    for name in missing_accounts:
        if not any(
            _mentioned(line, name) and _ABSENT.search(line) for line in re.split(r"[.!;\n]", text)
        ):
            issues.add("Identify the unavailable account")
    if portfolios and _accounts(text) - account_names - missing_accounts:
        issues.add("Wrong account scope")
    if (
        missing_accounts
        and re.search(r"\bcombined\b|\b(?:overall|grand) total\b", text, re.I)
        and not any(
            re.search(r"\bcombined\b|\b(?:overall|grand) total\b", line, re.I)
            and _ABSENT.search(line)
            for line in re.split(r"[.!;\n]", text)
        )
    ):
        issues.add("Incomplete aggregate")
    seen_accounts = set()
    combined = combined_evidence(outputs, query)
    for p in portfolios:
        scope = p.get("account_filter")
        for source in [query, clean]:
            for account in re.findall(r"\baccount(?:_id)?\s*[=:]\s*([\w-]+)", source, re.I):
                if not any(
                    account.casefold() == str(x.get("account_filter") or "").casefold()
                    for x in portfolios
                ):
                    if account.casefold() not in missing_accounts:
                        issues.add("Wrong account scope")
        if (
            scope
            and re.search(r"\b(all accounts|whole portfolio|entire portfolio)\b", query, re.I)
            and len(portfolios) == 1
        ):
            issues.add("Account evidence cannot support a global answer")
        if not scope and re.search(r"\bmy account\b", query, re.I) and not _ABSENT.search(text):
            issues.add("Clarify the requested account")
        if _RETURN.search(query + " " + clean):
            period = (p.get("performance") or {}).get("timeframe", "")
            if any(v.lower() != period.lower() for v in _periods(query + " " + clean)):
                issues.add("Wrong performance period")
    symbols = (
        set(quotes)
        | missing
        | {h["symbol"] for p in portfolios for h in p.get("holdings", []) if h.get("symbol")}
    )
    for line in re.split(r"[\n;!?]|(?<!\d)\.|\.(?!\d)", clean):
        for m in _NUMBER.finditer(line):
            before = line[: m.start()]
            after = line[m.end() :]
            if re.match(r"[yY]\b", after):
                continue
            unit = (m["unit"] or "").strip().upper()
            pre = (m["pre"] or "").upper()
            currency = _currency(m)
            if pre and re.fullmatch(_CODES, unit) and currency != unit:
                issues.add("Conflicting currencies")
            value = _value(m)
            if re.match(r"(?:k|m|b|million|billion|thousand)\b", after.strip(), re.I):
                issues.add("Unsupported amount scale")
            # Bind the number to the most recent named subject within this clause.
            labels = [
                (match.start(), s)
                for s in symbols
                for match in re.finditer(rf"(?<!\w){re.escape(s)}(?!\w)", before, re.I)
            ]
            index, symbol = max(labels, default=(-1, None))
            clause = re.split(r",\s+|\band\b", before, flags=re.I)[-1]
            portfolio = _scope(portfolios, clause, query)
            if re.search(r"\b(?:dividends?|fees?|interest|tax(?:es)?|income)\b", clause, re.I):
                issues.add("Unsupported financial measure")
            if re.search(r"\b(?:combined|all accounts|overall total|grand total)\b", clause, re.I):
                portfolio = next((p for p in portfolios if not p.get("account_filter")), {})
                if combined and not portfolio:
                    portfolio = {
                        "total_value": combined["combined_total"],
                        "currency": combined["currency"],
                    }
                    seen_accounts.update(_accounts(query))
                if not portfolio:
                    issues.add("Missing complete aggregate")
            position = next(
                (h for h in portfolio.get("holdings", []) if h.get("symbol") == symbol), {}
            )
            subject = before[index if index >= 0 else 0 :]
            total_context = (
                re.search(r"\b(?:portfolio|account|overall|combined)\b", subject, re.I)
                if symbol
                else _TOTAL.search(subject)
            )
            if symbol in missing:
                issues.add("Unavailable symbol has a result")
                continue
            if unit in {"%", "PERCENT"}:
                if position and not _RETURN.search(before[index:]):
                    expected = position.get("allocation_pct")
                    holding_claims.add((symbol, "allocation"))
                elif (
                    not symbol
                    and re.search(
                        r"\b(?:largest|biggest|top) (?:holding|position|allocation)\b", before, re.I
                    )
                    and not _RETURN.search(before)
                ):
                    allocations = [h.get("allocation_pct") for h in portfolio.get("holdings", [])]
                    expected = (
                        max(allocations)
                        if allocations
                        and all(
                            type(pct) in (int, float) and math.isfinite(pct) for pct in allocations
                        )
                        else None
                    )
                elif symbol in quotes and not _RETURN.search(before):
                    expected = quotes[symbol].get("change_percent")
                else:
                    fraction = (portfolio.get("performance") or {}).get("relative_change")
                    expected = fraction * 100 if fraction is not None else None
                    return_seen = True
                wrong_direction = (
                    value < 0 and re.search(r"\b(gained|gain|up|rose)\b", before, re.I)
                ) or (value > 0 and re.search(r"\b(loss|down|fell|lost)\b", before, re.I))
                if wrong_direction or not same_amount(value, expected):
                    issues.add("Unsupported percentage or return sign")
                continue
            if unit in {"SHARES", "SHARE", "UNIT", "UNITS"} or (
                "shares" in before.lower() and not currency
            ):
                if not position:
                    position = next(
                        (
                            h
                            for h in portfolio.get("holdings", [])
                            if _mentioned(after, h["symbol"])
                        ),
                        {},
                    )
                holding_claims.add((position.get("symbol"), "quantity"))
                if not same_amount(value, position.get("quantity"), exact=True):
                    issues.add("Unsupported share quantity")
                continue
            if not currency and re.search(r"score|out of|/\s*$", before, re.I):
                if re.search(r"diversification score", before, re.I):
                    if not (
                        value == 100 and re.search(r"(?:out of|/)\s*$", before, re.I)
                    ) and not same_amount(value, portfolio.get("diversification_score")):
                        issues.add("Incorrect diversification score")
                continue  # Other scores are handled by the risk and numerical checks.
            if (
                not currency
                and re.search(r"holdings|positions", after, re.I)
                and value == len(portfolio.get("holdings", []))
            ):
                continue
            if not currency:
                issues.add("Missing currency or unsupported number")
                continue
            measure = next(
                (
                    field
                    for pattern, field in (
                        (r"net worth", "net_worth"),
                        (r"\bcash\b", "cash_balance"),
                        (r"\bliabilities\b", "liabilities"),
                        (r"\binvestments\b", "investments"),
                    )
                    if re.search(pattern, clause, re.I)
                ),
                None,
            )
            if measure:
                expected, code = portfolio.get(measure), portfolio.get("currency")
            elif (
                symbol in quotes
                and not total_context
                and not (position and re.search(r"holding|position|worth|shares", subject, re.I))
            ):
                expected, code = quotes[symbol].get("price"), quotes[symbol].get("currency")
                price_claims.add(symbol)
            elif position and not total_context:
                holding_claims.add((symbol, "position"))
                expected, code = position.get("value"), portfolio.get("currency")
            elif _RETURN.search(before) and not total_context:
                expected, code = (
                    (portfolio.get("performance") or {}).get("absolute_change"),
                    portfolio.get("currency"),
                )
                return_seen = True
            else:
                expected, code = portfolio.get("total_value"), portfolio.get("currency")
                total_seen = True
                seen_accounts.update(_names(portfolio))
            if not same_amount(value, expected) or currency != code:
                issues.add("Amount, symbol or currency does not match the source")
    position_query = any(_mentioned(query, s) for s in symbols) and not re.search(
        r"\b(?:portfolio (?:total|value|worth)|(?:total|entire|whole) portfolio|all accounts)\b",
        query,
        re.I,
    )
    if portfolios and requested and not quotes:
        for pattern, metric in [
            (r"how many|quantity|share count", "quantity"),
            (r"percent|allocation|weight", "allocation"),
            (r"value of|worth of", "position"),
        ]:
            if re.search(pattern, query, re.I) and any(
                (symbol, metric) not in holding_claims for symbol in requested
            ):
                issues.add("Missing requested holding or metric")
    if portfolios and (_accounts(query) & account_names) - seen_accounts and _TOTAL.search(query):
        issues.add("Missing named balance")
    if portfolios and _TOTAL.search(query) and not position_query and not total_seen:
        issues.add("Missing portfolio total")
    if (
        portfolios
        and _RETURN.search(query)
        and not return_seen
        and not (
            _ABSENT.search(text)
            and all((p.get("performance") or {}).get("relative_change") is None for p in portfolios)
        )
    ):
        issues.add("Missing performance answer")
    if (
        quotes
        and re.search(r"price|quote|worth|trading", query, re.I)
        and (requested.intersection(quotes) or set(quotes)) - price_claims
    ):
        issues.add("Missing requested quote")
    if missing and (not _ABSENT.search(text) or any(not _mentioned(text, s) for s in missing)):
        issues.add("Unavailable quotes must be identified")
    return sorted(issues)


def supported_partial(outputs, query):
    """Construct only independent facts from validated tool results. Recheck before display."""
    if not outputs:
        return None
    pieces = []
    missing = []
    rows = {row["symbol"]: row for row in quote_rows(outputs) if row.get("symbol")}
    requested = _tickers(query)
    portfolios = [o for o in outputs if "total_value" in o and "total_transactions" not in o]
    if re.search(r"\b(?:quotes?|prices?|trading)\b", query, re.I):
        for symbol in sorted(requested):
            row = rows.get(symbol)
            if row and row.get("currency") and row.get("price") is not None:
                pieces.append(f"{symbol} is {row['currency']} {row['price']:,.2f}.")
            else:
                missing.append(f"{symbol} price is unavailable.")
    if _TOTAL.search(query):
        names = _accounts(query)
        found = set()
        for p in portfolios:
            matched = _names(p) & names
            if (names and not matched) or (not names and p.get("account_filter")):
                continue
            if not p.get("currency") or p.get("total_value") is None:
                continue
            if names and len(matched) != 1:
                continue
            found.update(matched)
            subject = next(iter(matched)).capitalize() if matched else "Portfolio"
            pieces.append(f"{subject} balance is {p['currency']} {p['total_value']:,.2f}.")
            if (
                _RETURN.search(query)
                and (p.get("performance") or {}).get("relative_change") is None
            ):
                missing.append(f"{subject} return is unavailable.")
        for name in sorted(names - found):
            missing.append(f"{name.capitalize()} balance is unavailable.")
        if names - found and re.search(r"combined|together|total", query, re.I):
            missing.append("The combined total is unavailable.")
        if not names and not portfolios:
            missing.append("Portfolio balance is unavailable.")
    return " ".join(pieces + missing) if pieces and missing else None
