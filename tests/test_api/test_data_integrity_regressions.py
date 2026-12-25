"""Offline regressions for live data failures and account-scoped valuations."""

from copy import deepcopy
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import httpx
import pytest

from src.api import coingecko, ghostfolio, yahoo_finance
from src.tools.market_data_lookup import market_data_lookup
from src.tools.portfolio_analysis import portfolio_analysis
from src.tools.price_history import price_history
from src.utils.caching import CacheManager


@pytest.fixture(autouse=True)
def isolated_caches(monkeypatch):
    for module in (coingecko, ghostfolio, yahoo_finance):
        cache = CacheManager()
        monkeypatch.setattr(module, "get_cache", lambda cache=cache: cache)


async def attach_transport(client, handler):
    await client._client.aclose()
    client._client = httpx.AsyncClient(
        base_url="https://offline.invalid", transport=httpx.MockTransport(handler)
    )


@pytest.mark.parametrize("status", [401, 404, 429, 503])
@pytest.mark.parametrize("operation", ["quote", "history"])
async def test_yahoo_live_http_failure_never_returns_mock(status, operation):
    async with yahoo_finance.YahooFinanceClient(use_mock=False) as client:
        await attach_transport(client, lambda request: httpx.Response(status))
        with pytest.raises(yahoo_finance.YahooFinanceError):
            if operation == "quote":
                await client.get_quote(["FAKEAUDIT"])
            else:
                await client.get_historical("FAKEAUDIT")


@pytest.mark.parametrize("operation", ["quote", "history"])
async def test_yahoo_live_transport_failure_never_returns_mock(operation):
    def unavailable(request):
        raise httpx.ConnectError("offline", request=request)

    async with yahoo_finance.YahooFinanceClient(use_mock=False) as client:
        await attach_transport(client, unavailable)
        with pytest.raises(yahoo_finance.YahooFinanceError):
            if operation == "quote":
                await client.get_quote(["AAPL"])
            else:
                await client.get_historical("AAPL")


@pytest.mark.parametrize("operation", ["get_price", "get_market_data", "get_ohlc"])
@pytest.mark.parametrize("transport_failure", [False, True])
async def test_coingecko_live_failure_never_returns_mock(operation, transport_failure):
    def unavailable(request):
        if transport_failure:
            raise httpx.ConnectError("offline", request=request)
        return httpx.Response(503)

    async with coingecko.CoinGeckoClient(use_mock=False) as client:
        await attach_transport(client, unavailable)
        argument = ["bitcoin"] if operation == "get_price" else "bitcoin"
        with pytest.raises(coingecko.CoinGeckoError):
            await getattr(client, operation)(argument)


async def test_yahoo_live_quote_endpoint_cache_and_observation_time():
    requested = []
    observed = int(datetime.now(UTC).timestamp()) - 120

    def quote(request):
        requested.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "chart": {
                    "result": [
                        {
                            "meta": {
                                "symbol": "AAPL",
                                "regularMarketPrice": 185.0,
                                "previousClose": 180.0,
                                "regularMarketTime": observed,
                            }
                        }
                    ]
                }
            },
        )

    async with yahoo_finance.YahooFinanceClient(use_mock=False) as client:
        await attach_transport(client, quote)
        first = await client.get_quote(["AAPL"])
        assert first[0]["data_age_seconds"] >= 120
        assert first[0]["is_mock"] is False
        first[0]["price"] = -999
        second = await client.get_quote(["AAPL"])
        assert second[0]["price"] == 185.0
        assert requested == ["/v8/finance/chart/AAPL"]


async def test_yahoo_live_historical_success_uses_cache():
    observed = int(datetime.now(UTC).timestamp()) - 86400
    body = {
        "chart": {
            "result": [
                {
                    "meta": {"shortName": "Apple"},
                    "timestamp": [observed],
                    "indicators": {
                        "quote": [
                            {
                                "open": [180.0],
                                "high": [185.0],
                                "low": [179.0],
                                "close": [183.0],
                                "volume": [1000],
                            }
                        ]
                    },
                }
            ]
        }
    }
    async with yahoo_finance.YahooFinanceClient(use_mock=False) as client:
        await attach_transport(client, lambda request: httpx.Response(200, json=body))
        first = await client.get_historical("AAPL")
        first["data"][0]["close"] = -1
        cached = await client.get_historical("AAPL")
        assert cached["data"][0]["close"] == 183.0
        assert cached["data_age_seconds"] >= 86400
        assert cached["is_mock"] is False


@pytest.mark.parametrize(
    "body", [{}, {"chart": {"result": None}}, {"chart": {"result": [{"meta": {"symbol": "AAPL"}}]}}]
)
async def test_yahoo_missing_quote_is_unavailable(body):
    async with yahoo_finance.YahooFinanceClient(use_mock=False) as client:
        await attach_transport(client, lambda request: httpx.Response(200, json=body))
        with pytest.raises(yahoo_finance.YahooFinanceError):
            await client.get_quote(["AAPL"])


async def test_coingecko_live_prices_success_and_cache():
    stamp = int(datetime.now(UTC).timestamp()) - 90
    async with coingecko.CoinGeckoClient(use_mock=False) as client:
        await attach_transport(
            client,
            lambda request: httpx.Response(
                200, json={"bitcoin": {"usd": 100.0, "last_updated_at": stamp}}
            ),
        )
        result = await client.get_price(["bitcoin"])
        assert result["data_age_seconds"] >= 90
        assert result["is_mock"] is False
        result["data"]["bitcoin"]["usd"] = -1
        assert (await client.get_price(["bitcoin"]))["data"]["bitcoin"]["usd"] == 100


async def test_mock_market_tools_preserve_provenance():
    quotes = await market_data_lookup.ainvoke({"symbols": ["AAPL", "BTC"]})
    assert len(quotes.data) == 2
    assert all(point.is_mock for point in quotes.data)
    histories = await price_history.ainvoke({"symbols": ["AAPL", "BTC"]})
    assert all(history["is_mock"] for history in histories["histories"])


async def test_market_tools_report_unavailable_symbols(monkeypatch):
    monkeypatch.setattr(
        yahoo_finance.YahooFinanceClient,
        "get_quote",
        AsyncMock(side_effect=yahoo_finance.YahooFinanceError("unavailable")),
    )
    monkeypatch.setattr(
        yahoo_finance.YahooFinanceClient,
        "get_historical",
        AsyncMock(side_effect=yahoo_finance.YahooFinanceError("unavailable")),
    )
    quotes = await market_data_lookup.ainvoke({"symbols": ["AAPL"]})
    assert quotes.data == []
    assert "AAPL" in quotes.errors
    history = await price_history.ainvoke({"symbols": ["AAPL"]})
    assert history["histories"] == []
    assert "AAPL" in history["errors"]


async def test_crypto_absolute_change_is_not_a_percentage(monkeypatch):
    monkeypatch.setattr(
        coingecko.CoinGeckoClient,
        "get_price",
        AsyncMock(
            return_value={
                "data": {"bitcoin": {"usd": 100, "usd_24h_change": 25}},
                "last_updated": datetime.now(UTC).isoformat(),
                "is_mock": False,
            }
        ),
    )
    quotes = await market_data_lookup.ainvoke({"symbols": ["BTC"]})
    assert quotes.data[0].change_percent == 25
    assert quotes.data[0].change_24h == 20


async def test_cached_crypto_age_advances(monkeypatch):
    async with coingecko.CoinGeckoClient(use_mock=False) as client:
        cache_key = "coingecko:prices:bitcoin:usd:True:True:True"
        client._cache.set(
            cache_key,
            {
                "data": {"bitcoin": {"usd": 100}},
                "is_mock": False,
                "data_age_seconds": 0,
                "last_updated": "2020-01-01T00:00:00+00:00",
            },
        )
        quote = await client.get_price(["bitcoin"])
        assert quote["data_age_seconds"] > 86400


async def test_account_query_does_not_mutate_global_holdings():
    fixture_before = deepcopy(ghostfolio.MOCK_PORTFOLIO)
    before = await portfolio_analysis.ainvoke({})
    account = await portfolio_analysis.ainvoke({"account_id": "acc1"})
    after = await portfolio_analysis.ainvoke({})
    assert before["holdings"] == after["holdings"]
    assert fixture_before == ghostfolio.MOCK_PORTFOLIO
    assert sum(h["allocation_pct"] for h in after["holdings"]) == pytest.approx(100)
    assert sum(h["allocation_pct"] for h in account["holdings"]) == pytest.approx(100)


async def test_shared_ticker_account_quantities_add_to_full_position():
    a = await portfolio_analysis.ainvoke({"account_id": "acc1"})
    b = await portfolio_analysis.ainvoke({"account_id": "acc2"})
    positions = [next(h for h in result["holdings"] if h["symbol"] == "AAPL") for result in (a, b)]
    assert positions[0]["quantity"] == 60
    assert positions[1]["quantity"] == 40
    assert sum(h["value"] for h in positions) == 18500


async def test_empty_and_invalid_accounts_are_distinct(monkeypatch):
    monkeypatch.setattr(
        ghostfolio, "MOCK_ACCOUNTS", [*ghostfolio.MOCK_ACCOUNTS, {"id": "empty", "name": "Empty"}]
    )
    empty = await portfolio_analysis.ainvoke({"account_id": "empty"})
    assert empty["holdings"] == []
    assert empty["total_value"] == 0
    invalid = await portfolio_analysis.ainvoke({"account_id": "does-not-exist"})
    assert invalid["error"] == "account_not_found"
    assert "total_value" not in invalid


async def test_live_account_uses_provider_filter_and_separate_cache(monkeypatch):
    async with ghostfolio.GhostfolioClient(use_mock=False) as client:
        monkeypatch.setattr(
            client, "get_accounts", AsyncMock(return_value=[{"id": "a"}, {"id": "b"}])
        )
        monkeypatch.setattr(client, "_ensure_authenticated", AsyncMock())

        async def response(method, path, params):
            assert path == "/api/v1/portfolio/details"
            assert "accountId" not in params
            quantity = {"a": 2, "b": 3, None: 5}[params.get("accounts")]
            return {
                "summary": {"currentValueInBaseCurrency": 500},
                "holdings": {"AAPL": {"quantity": quantity, "valueInBaseCurrency": quantity * 100}},
            }

        request = AsyncMock(side_effect=response)
        monkeypatch.setattr(client, "_request_with_retry", request)
        all_data = await client.get_portfolio()
        a = await client.get_portfolio(account_id="a")
        b = await client.get_portfolio(account_id="b")
        assert (a["total_value"], b["total_value"], all_data["total_value"]) == (200, 300, 500)
        a["holdings"][0]["quantity"] = -1
        assert (await client.get_portfolio(account_id="a"))["holdings"][0]["quantity"] == 2
        assert (await client.get_portfolio())["holdings"][0]["quantity"] == 5
        assert request.await_count == 3


@pytest.mark.parametrize("fraction", [-0.125, 0, None])
async def test_details_and_v2_performance_keep_base_units(monkeypatch, fraction):
    # The instrument is priced in USD. Values below are already converted to EUR.
    async def response(method, path, params):
        if path == "/api/v1/portfolio/details":
            assert params == {"range": "max", "withMarkets": "true"}
            return {
                "baseCurrency": "EUR",
                "summary": {"currentValueInBaseCurrency": 489.5, "cashBalanceInBaseCurrency": 0.50},
                "holdings": {
                    "ACME": {"quantity": 0.25, "currency": "USD", "valueInBaseCurrency": 489}
                },
            }
        assert path == "/api/v2/portfolio/performance" and params == {"range": "ytd"}
        perf = {} if fraction is None else {"netPerformancePercentageWithCurrencyEffect": fraction}
        return {"performance": perf}

    monkeypatch.setattr(ghostfolio.GhostfolioClient, "_ensure_authenticated", AsyncMock())
    monkeypatch.setattr(
        ghostfolio.GhostfolioClient, "_request_with_retry", AsyncMock(side_effect=response)
    )
    from importlib import import_module

    monkeypatch.setattr(
        import_module("src.tools.portfolio_analysis"),
        "GhostfolioClient",
        lambda: ghostfolio.GhostfolioClient(use_mock=False),
    )
    result = await portfolio_analysis.ainvoke({})
    assert result["total_value"] == 489.5 and result["cash_balance"] == 0.5
    assert result["currency"] == "EUR"
    assert result["holdings"][0]["quantity"] == 0.25
    assert result["performance"]["relative_change"] == fraction
    assert result["performance"]["absolute_change"] is None


async def test_unknown_base_currency_does_not_default_to_instrument_or_usd(monkeypatch):
    async with ghostfolio.GhostfolioClient(use_mock=False) as client:
        client._base_currency = None
        monkeypatch.setattr(client, "_ensure_authenticated", AsyncMock())
        monkeypatch.setattr(
            client,
            "_request_with_retry",
            AsyncMock(
                return_value={
                    "holdings": {
                        "ACME": {"quantity": 0.25, "currency": "USD", "valueInBaseCurrency": 489}
                    }
                }
            ),
        )
        assert (await client.get_portfolio())["currency"] is None


async def test_partial_quote_failure_does_not_erase_valid_observation_or_invent_returns():
    def handler(req):
        if req.url.path.endswith("MISSING"):
            return httpx.Response(404)
        return httpx.Response(
            200,
            json={
                "chart": {
                    "result": [
                        {
                            "meta": {
                                "symbol": "ACME",
                                "currency": "GBP",
                                "regularMarketPrice": 11.50,
                                "regularMarketTime": int(datetime.now(UTC).timestamp()),
                            }
                        }
                    ]
                }
            },
        )

    async with yahoo_finance.YahooFinanceClient(use_mock=False) as client:
        await attach_transport(client, handler)
        (row,) = await client.get_quote(["MISSING", "ACME"])
        assert row["currency"] == "GBP" and row["price"] == 11.50
        assert row["change_percent"] is None and row["change"] is None


@pytest.mark.parametrize(
    "payload",
    [
        {"holdings": {}, "hasError": True},
        {"summary": {"currentValueInBaseCurrency": 0}},
        {"holdings": {"AAPL": {"quantity": 1}}},
        {"holdings": {"AAPL": {"quantity": False, "valueInBaseCurrency": 12}}},
    ],
)
async def test_bad_inventory_is_not_an_empty_portfolio(payload, monkeypatch):
    async with ghostfolio.GhostfolioClient(use_mock=False) as client:
        monkeypatch.setattr(client, "_ensure_authenticated", AsyncMock())
        monkeypatch.setattr(client, "_request_with_retry", AsyncMock(return_value=payload))
        with pytest.raises(ghostfolio.GhostfolioAPIError):
            await client.get_portfolio()
