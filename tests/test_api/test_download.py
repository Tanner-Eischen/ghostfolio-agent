"""The guest demo and connection check must work with model and provider calls disabled."""

import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from src.api import ghostfolio, routes, security
from src.utils.config import Settings


@pytest.mark.parametrize(
    "name,verdict",
    [
        ("balance", True),
        ("quote", True),
        ("swapped", False),
        ("invented", False),
    ],
)
async def test_guest_example(name, verdict):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=routes.app), base_url="http://test"
    ) as client:
        with (
            patch.object(routes, "get_agent", side_effect=AssertionError),
            patch.object(ghostfolio, "GhostfolioClient", side_effect=AssertionError),
            patch.object(security, "get_settings", side_effect=AssertionError),
        ):
            response = await client.get("/demo/" + name)
            assert response.json()["accepted"] is verdict
            assert response.json()["total"] == 30000
            assert "session" not in response.text and "token" not in response.text
        for path in ("/setup", "/auth/session", "/demo/custom", "/portfolio"):
            assert (await client.get(path)).status_code in (401, 503)


DETAILS = {
    "holdings": [
        {
            "assetProfile": {"symbol": "AAPL", "name": "Apple", "currency": "USD"},
            "quantity": 2,
            "valueInBaseCurrency": 385,
        }
    ],
    "summary": {
        "currentValueInBaseCurrency": 385,
        "totalValueInBaseCurrency": 420,
        "totalCashInBaseCurrency": 50,
        "liabilitiesInBaseCurrency": 15,
    },
}


@pytest.mark.parametrize(
    "code,payload,status",
    [
        (200, DETAILS, "connected"),
        (200, {"holdings": []}, "empty"),
        (401, {}, "rejected"),
        (403, {}, "limited"),
        (503, {}, "unavailable"),
        (200, {"items": []}, "unsupported"),
        (200, {**DETAILS, "summary": {"currentValueInBaseCurrency": None}}, "limited"),
    ],
)
async def test_only_connection_check_without_model(monkeypatch, code, payload, status, caplog):
    config = Settings.model_construct(
        use_mock_data=False,
        api_access_token="x" * 32,
        openai_api_key="",
        ghostfolio_access_token="test-secret",
        ghostfolio_api_url="http://test",
    )
    monkeypatch.setattr(security, "get_settings", lambda: config)
    monkeypatch.setattr(routes, "get_settings", lambda: config)
    calls = []

    async def handle(self, request):
        calls.append(request.url.path)
        if request.url.path.endswith("/anonymous"):
            return httpx.Response(201, request=request, json={"authToken": "session-secret"})
        assert request.headers["authorization"] == "Bearer session-secret"
        assert request.url.params["withMarkets"] == "true"
        return httpx.Response(code, request=request, json=payload)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=routes.app), base_url="http://test"
    ) as client:
        with patch.object(routes, "get_agent", side_effect=AssertionError):
            assert (await client.post("/ghostfolio/check")).status_code == 401
            client.headers["authorization"] = "Bearer " + config.api_access_token
            for path in (
                "/chat",
                "/portfolio",
                "/portfolio/risk",
                "/sessions",
                "/tools/risk_assessment/execute",
            ):
                assert (
                    await client.request(
                        "POST" if path in ("/chat",) or path.endswith("execute") else "GET", path
                    )
                ).status_code == 403
            for _ in range(2):
                result = await client.post("/ghostfolio/check")
                assert result.status_code == 200 and result.json()["status"] == status
                assert set(result.json()) == {"status", "next_step"}
            assert calls == ["/api/v1/auth/anonymous", "/api/v1/portfolio/details"] * 2
            for private in ("385", "session-secret", "test-secret", "AAPL"):
                assert private not in caplog.text + result.text
            assert (await client.get("/auth/session")).status_code == 200


async def test_forbidden_at_login_is_a_rejected_token(monkeypatch):
    config = Settings.model_construct(
        use_mock_data=False, ghostfolio_access_token="test-secret", ghostfolio_api_url="http://test"
    )

    async def reject(self, request):
        assert request.url.path == "/api/v1/auth/anonymous"
        return httpx.Response(403, request=request, json={"message": "Forbidden"})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reject)
    result = await ghostfolio.check_ghostfolio(config)
    assert result["status"] == "rejected"
    assert "test-secret" not in str(result)


@pytest.mark.parametrize("scope,quantity,cash", [(None, 10, 155), ("a", 6, 125), ("b", 4, 30)])
async def test_pinned_cash_positions_and_global_summary(monkeypatch, scope, quantity, cash):
    """3.107.0 repeats cash in holdings, and currentValue can be global when scoped."""
    async with ghostfolio.GhostfolioClient(access_token="cash-fixture", use_mock=False) as client:
        monkeypatch.setattr(client, "_ensure_authenticated", AsyncMock())
        monkeypatch.setattr(
            client, "get_accounts", AsyncMock(return_value=[{"id": "a"}, {"id": "b"}])
        )
        rows = [
            {
                "assetProfile": {"symbol": "EXAMPLE", "assetClass": "EQUITY", "currency": "EUR"},
                "quantity": quantity,
                "valueInBaseCurrency": quantity * 170,
            },
            {
                "assetProfile": {
                    "symbol": "EUR",
                    "currency": "EUR",
                    "assetClass": "LIQUIDITY",
                    "assetSubClass": "CASH",
                },
                "quantity": cash,
                "valueInBaseCurrency": cash,
            },
        ]
        details = {
            "baseCurrency": "EUR",
            "holdings": rows,
            "summary": {
                "totalCashInBaseCurrency": cash,
                "currentValueInBaseCurrency": 1700,
                "filteredValueInBaseCurrency": quantity * 170 + cash,
                "totalValueInBaseCurrency": 1855,
            },
        }
        request = AsyncMock(return_value=details)
        monkeypatch.setattr(client, "_request_with_retry", request)
        result = await client.get_portfolio(scope)
        assert request.await_args.kwargs["params"]["withMarkets"] == "true"
        assert request.await_args.kwargs["params"].get("accounts") == scope
        assert result["total_value"] == quantity * 170 + cash
        assert result["net_worth"] == (1855 if scope is None else None)
        assert result["cash_balance"] == cash
        assert result["investments"] == quantity * 170
        assert [r["symbol"] for r in result["holdings"]] == ["EXAMPLE"]
        assert result["holdings"][0]["quantity"] == quantity
        client.clear_cache()
        details["summary"]["totalCashInBaseCurrency"] += 1
        with pytest.raises(ghostfolio.GhostfolioAPIError, match="Cash positions"):
            await client.get_portfolio(scope)


async def test_activity_inherits_instrument_currency(monkeypatch):
    async with ghostfolio.GhostfolioClient(access_token="test-activity", use_mock=False) as client:
        monkeypatch.setattr(client, "_ensure_authenticated", AsyncMock())
        monkeypatch.setattr(
            client,
            "_request_with_retry",
            AsyncMock(
                return_value={
                    "count": 1,
                    "activities": [
                        {
                            "accountId": "a",
                            "currency": None,
                            "fee": 2,
                            "assetProfile": {
                                "currency": "EUR",
                                "symbol": "DEMO",
                                "assetClass": "EQUITY",
                            },
                        }
                    ],
                }
            ),
        )
        (item,) = await client.get_orders(account_id="a")
        assert (item["currency"], item["assetClass"], item["symbol"]) == ("EUR", "EQUITY", "DEMO")
        client.clear_cache()


async def test_pinned_ghostfolio_values_and_filters(monkeypatch):
    async with ghostfolio.GhostfolioClient(access_token="test-ledger", use_mock=False) as client:
        monkeypatch.setattr(client, "_ensure_authenticated", AsyncMock())
        request = AsyncMock(
            side_effect=[
                DETAILS,
                {"settings": {"baseCurrency": "EUR"}},
                {
                    "activities": [
                        {
                            "accountId": "a",
                            "date": "2026-02-01",
                            "SymbolProfile": {"symbol": "AAPL"},
                        }
                    ]
                },
                {"hasErrors": True},
            ]
        )
        monkeypatch.setattr(client, "_request_with_retry", request)
        data = await client.get_portfolio()
        assert data["total_value"] == 435 and data["net_worth"] == 420
        assert data["investments"] == 385 and data["currency"] == "EUR"
        assert data["holdings"][0]["symbol"] == "AAPL"
        orders = await client.get_orders(account_id="a", start_date="2026-01-01")
        assert orders[0]["symbol"] == "AAPL"
        request.assert_awaited_with("GET", "/api/v1/activities", params={"accounts": "a"})
        with pytest.raises(ghostfolio.GhostfolioAPIError):
            await client.get_performance()
        assert "test-ledger" not in json.dumps(data)


async def test_redacted_values_never_become_amounts():
    with pytest.raises(ghostfolio.RestrictedPortfolio):
        ghostfolio._inventory({**DETAILS, "summary": {"filteredValueInBaseCurrency": None}})


async def test_cache_separation_after_credential_rotation(monkeypatch):
    from src.utils.caching import CacheManager

    cache = CacheManager()
    monkeypatch.setattr(ghostfolio, "get_cache", lambda: cache)
    async with (
        ghostfolio.GhostfolioClient(use_mock=False, access_token="first") as first,
        ghostfolio.GhostfolioClient(use_mock=False, access_token="second") as second,
    ):
        for client, value in ((first, 10), (second, 20)):
            monkeypatch.setattr(client, "_ensure_authenticated", AsyncMock())
            response = {
                "baseCurrency": "USD",
                "holdings": {
                    "TEST": {
                        "quantity": 1,
                        "valueInBaseCurrency": value,
                    }
                },
            }
            monkeypatch.setattr(client, "_request_with_retry", AsyncMock(return_value=response))
            assert (await client.get_portfolio())["total_value"] == value
        first.clear_cache()
        assert first.get_stats()["cache"]["size"] == 0
        assert second.get_stats()["cache"]["size"] == 1
