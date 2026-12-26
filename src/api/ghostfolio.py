"""Ghostfolio API Client for interacting with Ghostfolio backend."""

import asyncio
import hashlib
import math
from copy import deepcopy
from datetime import datetime
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from src.utils.account_scope import placeholder
from src.utils.caching import get_cache
from src.utils.config import get_settings
from src.utils.logging import get_logger

logger = get_logger(__name__)


# ============================================================================
# Response Models
# ============================================================================


class Holding(BaseModel):
    """A single portfolio holding."""

    model_config = ConfigDict(populate_by_name=True)

    symbol: str
    name: str
    quantity: float
    value: float
    allocation_pct: float = Field(alias="allocationPct")
    currency: str = "USD"
    asset_class: str | None = Field(None, alias="assetClass")
    asset_sub_class: str | None = Field(None, alias="assetSubClass")


class Performance(BaseModel):
    """Portfolio performance metrics."""

    model_config = ConfigDict(populate_by_name=True)

    absolute_change: float = Field(alias="absoluteChange")
    relative_change: float = Field(alias="relativeChange")
    timeframe: str = "YTD"
    currency: str = "USD"


class Portfolio(BaseModel):
    """Complete portfolio data."""

    model_config = ConfigDict(populate_by_name=True)

    total_value: float = Field(alias="totalValue")
    currency: str = "USD"
    holdings: list[Holding] = []
    performance: Performance | None = None
    last_updated: datetime = Field(default_factory=datetime.utcnow)


class Position(BaseModel):
    """A single position in the portfolio."""

    model_config = ConfigDict(populate_by_name=True)

    id: str
    symbol: str
    name: str
    quantity: float
    value: float
    currency: str = "USD"
    asset_class: str | None = Field(None, alias="assetClass")
    asset_sub_class: str | None = Field(None, alias="assetSubClass")
    average_purchase_price: float | None = Field(None, alias="averagePurchasePrice")
    market_price: float | None = Field(None, alias="marketPrice")
    transaction_count: int = Field(0, alias="transactionCount")


class Order(BaseModel):
    """A transaction order."""

    model_config = ConfigDict(populate_by_name=True)

    id: str
    type: str  # BUY, SELL, DIVIDEND, etc.
    symbol: str
    name: str
    quantity: float
    unit_price: float = Field(alias="unitPrice")
    currency: str = "USD"
    date: str
    account_id: str | None = Field(None, alias="accountId")
    fee: float = 0.0
    comment: str | None = None


class Account(BaseModel):
    """A financial account."""

    model_config = ConfigDict(populate_by_name=True)

    id: str
    name: str
    currency: str = "USD"
    platform_id: str | None = Field(None, alias="platformId")
    balance: float = 0.0
    value: float = 0.0
    transaction_count: int = Field(0, alias="transactionCount")


class PerformanceMetrics(BaseModel):
    """Detailed performance metrics."""

    model_config = ConfigDict(populate_by_name=True)

    absolute_change: float = Field(alias="absoluteChange")
    relative_change: float = Field(alias="relativeChange")
    timeframe: str
    currency: str = "USD"
    annualized_return: float | None = Field(None, alias="annualizedReturn")
    max_drawdown: float | None = Field(None, alias="maxDrawdown")
    volatility: float | None = None
    data_age_seconds: int = 0


# ============================================================================
# Exceptions
# ============================================================================


class GhostfolioAPIError(Exception):
    """Base exception for Ghostfolio API errors."""

    pass


class AuthenticationError(GhostfolioAPIError):
    """Authentication failed."""

    pass


class RestrictedPortfolio(GhostfolioAPIError):
    """The server withheld amounts, so percentages cannot be treated as money."""


def _amount(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise GhostfolioAPIError("Missing or invalid portfolio amount")
    return float(value)


def _details_params(account_id=None):
    # On 3.107.0, omitted market fields can set hasError on a valid portfolio.
    params = {"range": "max", "withMarkets": "true"}
    if account_id is not None:
        params["accounts"] = account_id
    return params


def _inventory(raw):
    if not isinstance(raw, dict) or raw.get("hasError") or raw.get("hasErrors"):
        raise GhostfolioAPIError("Incomplete portfolio")
    rows = raw.get("holdings")
    summary = raw.get("summary") or {}
    if not isinstance(summary, dict) or not isinstance(rows, (list, dict)):
        raise GhostfolioAPIError("Missing portfolio inventory")
    if isinstance(rows, list) and (
        "currentValueInBaseCurrency" in summary and summary["currentValueInBaseCurrency"] is None
        or "filteredValueInBaseCurrency" in summary and summary["filteredValueInBaseCurrency"] is None
    ):
        raise RestrictedPortfolio()
    holdings = []
    for key, pos in (rows.items() if isinstance(rows, dict) else enumerate(rows)):
        if not isinstance(pos, dict):
            raise GhostfolioAPIError("Incomplete holding")
        profile = pos.get("assetProfile") or pos
        if not isinstance(profile, dict):
            raise GhostfolioAPIError("Invalid profile")
        symbol = profile.get("symbol") or (key if isinstance(key, str) else None)
        if not isinstance(symbol, str) or not symbol.strip():
            raise GhostfolioAPIError("Missing symbol")
        if "valueInBaseCurrency" in pos and pos["valueInBaseCurrency"] is None:
            raise RestrictedPortfolio()
        holdings.append({
            "symbol": symbol, "name": profile.get("name") or symbol,
            "quantity": _amount(pos.get("quantity")), "value": _amount(pos.get("valueInBaseCurrency")),
            "asset_class": profile.get("assetClass"), "assetClass": profile.get("assetClass"),
            "assetSubClass": profile.get("assetSubClass"),
            "currency": profile.get("currency"),
        })
    return holdings


def _portfolio_values(raw, inventory, account_id=None, currency=None):
    """Separate currency positions once, then reconcile using the requested scope."""
    summary = raw.get("summary") or {}
    modern = isinstance(raw["holdings"], list)
    holdings, balances = [], []
    for row in inventory:
        if modern and row["assetClass"] == "LIQUIDITY" and row["assetSubClass"] == "CASH":
            balances.append(row["value"])
        else:
            holdings.append(row)
    investments = sum(row["value"] for row in holdings)
    cash = sum(balances)
    if modern:
        if "totalCashInBaseCurrency" in summary:
            reported_cash = _amount(summary["totalCashInBaseCurrency"])
            if balances and abs(cash - reported_cash) > 0.01:
                raise GhostfolioAPIError("Cash positions do not reconcile")
            cash = reported_cash
        elif not balances and account_id:
            account = (raw.get("accounts") or {}).get(account_id) or {}
            if account.get("balance"):
                if not currency or account.get("currency") != currency:
                    raise GhostfolioAPIError("Cannot convert account cash")
                cash = _amount(account["balance"])
        # currentValueInBaseCurrency may be global even for a single account.
        if account_id is None and "currentValueInBaseCurrency" in summary:
            if abs(_amount(summary["currentValueInBaseCurrency"]) - investments) > 0.01:
                raise GhostfolioAPIError("Investment amounts do not reconcile")
        reported = summary.get("filteredValueInBaseCurrency")
    elif account_id is None:
        cash = _amount(summary.get("cashBalanceInBaseCurrency", 0))
        reported = summary.get("currentValueInBaseCurrency")
    else:
        reported = None
    if reported is not None and abs(_amount(reported) - investments - cash) > 0.01:
        raise GhostfolioAPIError("Portfolio amounts do not reconcile")
    return holdings, investments, cash


async def check_ghostfolio(config):
    """Use a fresh short-lived client, without the agent, session store or shared cache."""
    def status(code, next_step):
        return {"status": code, "next_step": next_step}

    if config.use_mock_data or not config.ghostfolio_access_token.strip():
        return status("setup", "Set USE_MOCK_DATA=false and add the Ghostfolio URL and access token.")
    try:
        async with asyncio.timeout(10), httpx.AsyncClient(
            base_url=config.ghostfolio_api_url, timeout=5, follow_redirects=False
        ) as client:
            auth = await client.post("/api/v1/auth/anonymous", json={
                "accessToken": config.ghostfolio_access_token,
            })
            auth.raise_for_status()
            token = auth.json().get("authToken") or auth.json().get("token")
            if not isinstance(token, str) or not token:
                raise ValueError()
            response = await client.get("/api/v1/portfolio/details", params=_details_params(),
                                        headers={"Authorization": "Bearer " + token})
            response.raise_for_status()
            payload = response.json()
            holdings, _, cash = _portfolio_values(payload, _inventory(payload))
            if not holdings and not cash:
                return status("empty", "Connected. No holdings were returned. Check the account in Ghostfolio.")
            return status("connected", "Connection verified. Personal chat requires a server model key.")
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        # Ghostfolio 3.107.0 rejects a bad access token with 403 at login.
        # A 403 after login instead indicates missing portfolio read scope.
        if code == 401 or (code in (400, 403) and exc.request.url.path.endswith("/anonymous")):
            return status("rejected", "Replace the Ghostfolio access token on the server, then retry.")
        if code == 403:
            return status("limited", "Check read access to portfolio values in Ghostfolio.")
        if code >= 500 or code == 429:
            return status("unavailable", "Ghostfolio is unavailable. Try again later.")
    except RestrictedPortfolio:
        return status("limited", "Enable access to portfolio values in Ghostfolio.")
    except (httpx.RequestError, TimeoutError):
        return status("unavailable", "Check the server URL and network, then retry.")
    except (ValueError, TypeError, AttributeError, GhostfolioAPIError, httpx.InvalidURL):
        pass
    return status("unsupported", "Check the Ghostfolio URL, version and response format.")


class RateLimitError(GhostfolioAPIError):
    """Rate limit exceeded."""

    def __init__(self, retry_after: int | None = None):
        self.retry_after = retry_after
        super().__init__(f"Rate limit exceeded. Retry after {retry_after}s" if retry_after else "Rate limit exceeded")


class NotFoundError(GhostfolioAPIError):
    """Resource not found."""

    pass


# ============================================================================
# Mock Data
# ============================================================================


MOCK_PORTFOLIO = {
    "totalValue": 150000.00,
    "currency": "USD",
    "holdings": [
        {
            "symbol": "AAPL",
            "name": "Apple Inc.",
            "quantity": 100,
            "value": 18500.00,
            "allocationPct": 12.33,
            "currency": "USD",
            "assetClass": "EQUITY",
            "assetSubClass": "STOCK",
        },
        {
            "symbol": "MSFT",
            "name": "Microsoft Corporation",
            "quantity": 50,
            "value": 21000.00,
            "allocationPct": 14.0,
            "currency": "USD",
            "assetClass": "EQUITY",
            "assetSubClass": "STOCK",
        },
        {
            "symbol": "VTI",
            "name": "Vanguard Total Stock Market ETF",
            "quantity": 200,
            "value": 48000.00,
            "allocationPct": 32.0,
            "currency": "USD",
            "assetClass": "EQUITY",
            "assetSubClass": "ETF",
        },
        {
            "symbol": "BTC",
            "name": "Bitcoin",
            "quantity": 0.5,
            "value": 42500.00,
            "allocationPct": 28.33,
            "currency": "USD",
            "assetClass": "CRYPTOCURRENCY",
            "assetSubClass": "CRYPTOCURRENCY",
        },
        {
            "symbol": "BND",
            "name": "Vanguard Total Bond Market ETF",
            "quantity": 150,
            "value": 10500.00,
            "allocationPct": 7.0,
            "currency": "USD",
            "assetClass": "FIXED_INCOME",
            "assetSubClass": "BOND",
        },
        {
            "symbol": "NVDA",
            "name": "NVIDIA Corporation",
            "quantity": 25,
            "value": 9500.00,
            "allocationPct": 6.34,
            "currency": "USD",
            "assetClass": "EQUITY",
            "assetSubClass": "STOCK",
        },
    ],
    "performance": {
        "absoluteChange": 12500.00,
        "relativeChange": 0.0909,
        "timeframe": "YTD",
        "currency": "USD",
    },
}


MOCK_POSITIONS = [
    {
        "id": "pos1",
        "symbol": "AAPL",
        "name": "Apple Inc.",
        "quantity": 100,
        "value": 18500.00,
        "currency": "USD",
        "assetClass": "EQUITY",
        "assetSubClass": "STOCK",
        "averagePurchasePrice": 165.00,
        "marketPrice": 185.00,
        "transactionCount": 5,
    },
    {
        "id": "pos2",
        "symbol": "MSFT",
        "name": "Microsoft Corporation",
        "quantity": 50,
        "value": 21000.00,
        "currency": "USD",
        "assetClass": "EQUITY",
        "assetSubClass": "STOCK",
        "averagePurchasePrice": 380.00,
        "marketPrice": 420.00,
        "transactionCount": 3,
    },
    {
        "id": "pos3",
        "symbol": "VTI",
        "name": "Vanguard Total Stock Market ETF",
        "quantity": 200,
        "value": 48000.00,
        "currency": "USD",
        "assetClass": "EQUITY",
        "assetSubClass": "ETF",
        "averagePurchasePrice": 220.00,
        "marketPrice": 240.00,
        "transactionCount": 8,
    },
    {
        "id": "pos4",
        "symbol": "BTC",
        "name": "Bitcoin",
        "quantity": 0.5,
        "value": 42500.00,
        "currency": "USD",
        "assetClass": "CRYPTOCURRENCY",
        "assetSubClass": "CRYPTOCURRENCY",
        "averagePurchasePrice": 65000.00,
        "marketPrice": 85000.00,
        "transactionCount": 2,
    },
    {
        "id": "pos5",
        "symbol": "BND",
        "name": "Vanguard Total Bond Market ETF",
        "quantity": 150,
        "value": 10500.00,
        "currency": "USD",
        "assetClass": "FIXED_INCOME",
        "assetSubClass": "BOND",
        "averagePurchasePrice": 72.00,
        "marketPrice": 70.00,
        "transactionCount": 3,
    },
    {
        "id": "pos6",
        "symbol": "NVDA",
        "name": "NVIDIA Corporation",
        "quantity": 25,
        "value": 9500.00,
        "currency": "USD",
        "assetClass": "EQUITY",
        "assetSubClass": "STOCK",
        "averagePurchasePrice": 300.00,
        "marketPrice": 380.00,
        "transactionCount": 2,
    },
]


# Explicit demo positions (AAPL is held in both acc1 and acc2).
MOCK_ACCOUNT_HOLDINGS = {"acc1": [], "acc2": [], "acc3": []}
for _holding in MOCK_PORTFOLIO["holdings"]:
    _weights = {"acc1": 0.6, "acc2": 0.4} if _holding["symbol"] == "AAPL" else {
        "acc3" if _holding["symbol"] == "BTC" else "acc2" if _holding["symbol"] == "VTI" else "acc1": 1.0
    }
    for _account, _weight in _weights.items():
        MOCK_ACCOUNT_HOLDINGS[_account].append({
            **deepcopy(_holding), "quantity": _holding["quantity"] * _weight,
            "value": _holding["value"] * _weight,
        })
del _holding, _weights, _account, _weight


MOCK_ORDERS = [
    {
        "id": "ord001",
        "type": "BUY",
        "symbol": "AAPL",
        "name": "Apple Inc.",
        "quantity": 20,
        "unitPrice": 170.00,
        "currency": "USD",
        "date": "2024-01-15",
        "accountId": "acc1",
        "fee": 0.0,
        "comment": "Initial purchase",
    },
    {
        "id": "ord002",
        "type": "BUY",
        "symbol": "AAPL",
        "name": "Apple Inc.",
        "quantity": 30,
        "unitPrice": 175.00,
        "currency": "USD",
        "date": "2024-02-10",
        "accountId": "acc1",
        "fee": 0.0,
        "comment": None,
    },
    {
        "id": "ord003",
        "type": "DIVIDEND",
        "symbol": "AAPL",
        "name": "Apple Inc.",
        "quantity": 50,
        "unitPrice": 0.24,
        "currency": "USD",
        "date": "2024-02-15",
        "accountId": "acc1",
        "fee": 0.0,
        "comment": "Q1 Dividend",
    },
    {
        "id": "ord004",
        "type": "BUY",
        "symbol": "MSFT",
        "name": "Microsoft Corporation",
        "quantity": 25,
        "unitPrice": 390.00,
        "currency": "USD",
        "date": "2024-01-20",
        "accountId": "acc1",
        "fee": 0.0,
        "comment": None,
    },
    {
        "id": "ord005",
        "type": "BUY",
        "symbol": "VTI",
        "name": "Vanguard Total Stock Market ETF",
        "quantity": 100,
        "unitPrice": 225.00,
        "currency": "USD",
        "date": "2024-01-05",
        "accountId": "acc2",
        "fee": 0.0,
        "comment": "Monthly DCA",
    },
    {
        "id": "ord006",
        "type": "BUY",
        "symbol": "BTC",
        "name": "Bitcoin",
        "quantity": 0.25,
        "unitPrice": 68000.00,
        "currency": "USD",
        "date": "2024-01-25",
        "accountId": "acc3",
        "fee": 5.00,
        "comment": None,
    },
    {
        "id": "ord007",
        "type": "SELL",
        "symbol": "GOOGL",
        "name": "Alphabet Inc.",
        "quantity": 15,
        "unitPrice": 145.00,
        "currency": "USD",
        "date": "2024-03-01",
        "accountId": "acc1",
        "fee": 0.0,
        "comment": "Rebalancing",
    },
]


MOCK_ACCOUNTS = [
    {
        "id": "acc1",
        "name": "Robinhood",
        "currency": "USD",
        "platformId": "robinhood",
        "balance": 2500.00,
        "value": 71500.00,
        "transactionCount": 25,
    },
    {
        "id": "acc2",
        "name": "Fidelity",
        "currency": "USD",
        "platformId": "fidelity",
        "balance": 5000.00,
        "value": 48000.00,
        "transactionCount": 15,
    },
    {
        "id": "acc3",
        "name": "Coinbase",
        "currency": "USD",
        "platformId": "coinbase",
        "balance": 500.00,
        "value": 42500.00,
        "transactionCount": 5,
    },
]


MOCK_PERFORMANCE = {
    "absoluteChange": 12500.00,
    "relativeChange": 0.0909,
    "timeframe": "YTD",
    "currency": "USD",
    "annualizedReturn": 0.12,
    "maxDrawdown": -0.08,
    "volatility": 0.15,
}


# ============================================================================
# Client Implementation
# ============================================================================


class GhostfolioClient:
    """Client for interacting with Ghostfolio API."""

    def __init__(
        self,
        base_url: str | None = None,
        access_token: str | None = None,
        use_mock: bool | None = None,
    ) -> None:
        """Initialize Ghostfolio client.

        Args:
            base_url: Ghostfolio API base URL
            access_token: Access token for authentication
            use_mock: Whether to use mock data
        """
        settings = get_settings()
        self._base_currency = settings.ghostfolio_base_currency
        self._base_url = base_url or settings.ghostfolio_api_url
        self._access_token = access_token or settings.ghostfolio_access_token
        self._use_mock = settings.use_mock_data if use_mock is None else use_mock
        self._bearer_token: str | None = None
        self._cache = get_cache()
        self._scope = hashlib.sha256(
            repr((self._base_url, self._access_token, self._base_currency)).encode()
        ).hexdigest()
        self._request_count = 0

        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(30.0, connect=10.0),
            headers={"Content-Type": "application/json"},
            limits=httpx.Limits(
                max_keepalive_connections=8,
                max_connections=16,
                keepalive_expiry=30.0,
            ),
        )

        logger.info(
            f"GhostfolioClient initialized (mock={self._use_mock}, url={self._base_url})"
        )

    @property
    def is_mock(self) -> bool:
        return self._use_mock

    async def _get_headers(self) -> dict[str, str]:
        """Get headers with authentication.

        Returns:
            Headers dict with bearer token if authenticated
        """
        headers = {"Content-Type": "application/json"}
        if self._bearer_token:
            headers["Authorization"] = f"Bearer {self._bearer_token}"
        return headers

    async def _request_with_retry(
        self,
        method: str,
        endpoint: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Make HTTP request with retry logic.

        Args:
            method: HTTP method
            endpoint: API endpoint
            **kwargs: Additional request kwargs

        Returns:
            Response JSON data

        Raises:
            AuthenticationError: If authentication fails
            RateLimitError: If rate limited
            GhostfolioAPIError: For other API errors
        """
        if self._use_mock:
            raise GhostfolioAPIError("Mock mode - should not reach _request_with_retry")

        max_retries = 3
        base_delay = 1.0

        for attempt in range(max_retries):
            try:
                headers = await self._get_headers()
                headers.update(kwargs.pop("headers", {}))

                response = await self._client.request(
                    method,
                    endpoint,
                    headers=headers,
                    **kwargs,
                )
                self._request_count += 1

                if response.status_code == 200:
                    return response.json()

                if response.status_code == 401:
                    raise AuthenticationError("Authentication failed. Check your access token.")

                if response.status_code == 429:
                    retry_after = response.headers.get("Retry-After")
                    retry_seconds = int(retry_after) if retry_after else 60
                    if attempt < max_retries - 1:
                        await asyncio.sleep(retry_seconds)
                        continue
                    raise RateLimitError(retry_seconds)

                if response.status_code == 404:
                    raise NotFoundError(f"Resource not found: {endpoint}")

                # Other errors
                raise GhostfolioAPIError(
                    f"API error {response.status_code}"
                )

            except httpx.TimeoutException:
                if attempt < max_retries - 1:
                    delay = base_delay * (2**attempt)
                    logger.warning(f"Request timeout, retrying in {delay}s...")
                    await asyncio.sleep(delay)
                    continue
                raise GhostfolioAPIError("Request timed out after retries")

            except httpx.RequestError as e:
                if attempt < max_retries - 1:
                    delay = base_delay * (2**attempt)
                    logger.warning(f"Request error: {e}, retrying in {delay}s...")
                    await asyncio.sleep(delay)
                    continue
                raise GhostfolioAPIError(f"Request failed: {e}")

        raise GhostfolioAPIError("Max retries exceeded")

    async def authenticate(self) -> str:
        """Authenticate and get bearer token.

        Uses the anonymous authentication endpoint with the access token.

        Returns:
            Bearer token for subsequent requests

        Raises:
            AuthenticationError: If authentication fails
        """
        if self._use_mock:
            logger.info("Using mock mode - returning mock token")
            self._bearer_token = "mock_token"
            return self._bearer_token

        # Check cache for existing token
        cached_token = self._cache.get(f"ghostfolio:{self._scope}:bearer_token")
        if cached_token:
            logger.debug("Using cached bearer token")
            self._bearer_token = cached_token
            return self._bearer_token

        try:
            response = await self._client.post(
                "/api/v1/auth/anonymous",
                json={"accessToken": self._access_token},
            )

            if response.status_code < 200 or response.status_code >= 300:
                raise AuthenticationError(
                    f"Authentication failed with status {response.status_code}"
                )

            data = response.json()
            self._bearer_token = data.get("token") or data.get("authToken")

            if not self._bearer_token:
                raise AuthenticationError("No token in authentication response")

            # Cache the token
            self._cache.set(f"ghostfolio:{self._scope}:bearer_token", self._bearer_token)
            logger.info("Successfully authenticated with Ghostfolio")

            return self._bearer_token

        except httpx.RequestError as e:
            raise AuthenticationError(f"Authentication request failed: {e}")

    async def _ensure_authenticated(self) -> None:
        """Ensure we have a valid bearer token."""
        if not self._bearer_token:
            await self.authenticate()

    async def get_portfolio(self, account_id: str | None = None) -> dict[str, Any]:
        """Get provider-scoped holdings; never infer account ownership from order symbols."""
        if placeholder(account_id):
            raise NotFoundError("A specific account ID is required")
        if account_id is not None:
            accounts = await self.get_accounts()
            selected = next((a for a in accounts if a.get("id") == account_id), None)
            if selected is None:
                raise NotFoundError(f"Account not found: {account_id}")
        if self._use_mock:
            data = deepcopy(MOCK_PORTFOLIO)
            if account_id is not None:
                data["account_name"] = selected.get("name")
                data["holdings"] = deepcopy(MOCK_ACCOUNT_HOLDINGS.get(account_id, []))
                total = sum(h["value"] for h in data["holdings"])
                for holding in data["holdings"]:
                    holding["allocationPct"] = holding["value"] / total * 100 if total else 0
                data["totalValue"] = total
            return {**data, "is_mock": True, "last_updated": datetime.utcnow().isoformat()}

        cache_key = f"ghostfolio:{self._scope}:portfolio:{account_id}" if account_id is not None else f"ghostfolio:{self._scope}:portfolio"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return deepcopy(cached)

        await self._ensure_authenticated()

        # Ghostfolio API: portfolio data is at /details (not /portfolio)
        raw = await self._request_with_retry(
            "GET", "/api/v1/portfolio/details",
            params=_details_params(account_id),
        )
        holdings_list = _inventory(raw)
        summary = raw.get("summary") or {}
        modern = isinstance(raw["holdings"], list)
        currency = (raw.get("baseCurrency") or summary.get("baseCurrency")
                    or raw.get("currency") or summary.get("currency") or self._base_currency)
        if not currency and modern:
            profile = await self._request_with_retry("GET", "/api/v1/user")
            currency = (profile.get("settings") or {}).get("baseCurrency")
        if not isinstance(currency, str) or len(currency) != 3 or not currency.isalpha():
            currency = None

        holdings_list, investments, cash = _portfolio_values(
            raw, holdings_list, account_id, currency
        )
        net_worth = liabilities = None
        if modern and account_id is None:
            net_worth = summary.get("totalValueInBaseCurrency")
            liabilities = summary.get("liabilitiesInBaseCurrency")
        total_value = _amount(investments + cash)
        for holding in holdings_list:
            holding["allocation_pct"] = holding["value"] / total_value * 100 if total_value else 0
            holding["allocationPct"] = holding["allocation_pct"]
        data = {
            "is_mock": False,
            "total_value": total_value,
            "totalValue": total_value,
            "holdings": holdings_list,
            "summary": summary,
            "accounts": raw.get("accounts"),
            "cash_balance": cash, "investments": investments,
            "net_worth": _amount(net_worth) if net_worth is not None else None,
            "liabilities": _amount(liabilities) if liabilities is not None else None,
            "account_name": selected.get("name") if account_id is not None else None,
            "currency": currency.upper() if currency else None,
            "last_updated": datetime.utcnow().isoformat(),
        }
        # Cache the result
        self._cache.set(cache_key, deepcopy(data))

        logger.info(f"Retrieved portfolio data with {len(holdings_list)} holdings")
        return data

    async def get_positions(self) -> list[dict[str, Any]]:
        """Get current positions.

        Returns:
            List of current positions
        """
        if self._use_mock:
            logger.debug("Returning mock positions data")
            return deepcopy(MOCK_POSITIONS)

        # Check cache
        cache_key = f"ghostfolio:{self._scope}:positions"
        cached = self._cache.get(cache_key)
        if cached:
            logger.debug("Returning cached positions data")
            return deepcopy(cached)

        await self._ensure_authenticated()

        # Ghostfolio API: positions are at /holdings (returns { holdings: [...] })
        data = await self._request_with_retry(
            "GET", "/api/v1/portfolio/holdings", params={"range": "max"}
        )
        raw_holdings = data.get("holdings", []) if isinstance(data, dict) else []
        if isinstance(raw_holdings, dict):
            # Details-style: holdings is object keyed by symbol
            raw_holdings = [
                {"symbol": sym, **pos} for sym, pos in (data.get("holdings") or {}).items()
                if isinstance(pos, dict)
            ]
        positions = []
        for h in raw_holdings:
            if not isinstance(h, dict):
                continue
            value = float(h.get("valueInBaseCurrency", h.get("value", 0)))
            positions.append({
                "id": h.get("id", h.get("symbol", "")),
                "symbol": h.get("symbol", ""),
                "name": h.get("name", h.get("symbol", "")),
                "quantity": float(h.get("quantity", 0)),
                "value": value,
                "currency": h.get("currency", "USD"),
                "assetClass": h.get("assetClass"),
                "assetSubClass": h.get("assetSubClass"),
            })

        # Cache the result
        self._cache.set(cache_key, deepcopy(positions))

        logger.info(f"Retrieved {len(positions)} positions")
        return positions

    async def get_orders(
        self,
        filters: dict[str, Any] | None = None,
        account_id: str | None = None,
        symbol: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict[str, Any]]:
        """Get orders/transactions.

        Args:
            filters: Optional filters for orders (deprecated, use specific params)
            account_id: Filter by account ID
            symbol: Filter by symbol
            start_date: Filter orders after this date (YYYY-MM-DD)
            end_date: Filter orders before this date (YYYY-MM-DD)

        Returns:
            List of orders/transactions
        """
        if placeholder(account_id):
            raise NotFoundError("A specific account ID is required")
        if self._use_mock:
            logger.debug("Returning mock orders data")
            orders = deepcopy(MOCK_ORDERS)

            # Apply filters to mock data
            if account_id:
                orders = [o for o in orders if o.get("accountId") == account_id]
            if symbol:
                orders = [o for o in orders if o.get("symbol") == symbol.upper()]
            if start_date:
                orders = [o for o in orders if o.get("date", "") >= start_date]
            if end_date:
                orders = [o for o in orders if o.get("date", "") <= end_date]

            return orders

        # Build query params
        params: dict[str, Any] = {}
        if account_id:
            params["accounts"] = account_id
        if symbol:
            params["symbol"] = symbol.upper()
        # Apply absolute date filters below. Ghostfolio accepts relative ranges.
        # Support legacy filters dict
        if filters:
            params.update(filters)

        # Check cache
        cache_key = f"ghostfolio:{self._scope}:orders:{hash(frozenset(params.items()))}:{start_date}:{end_date}"
        cached = self._cache.get(cache_key)
        if cached:
            logger.debug("Returning cached orders data")
            return deepcopy(cached)

        await self._ensure_authenticated()

        data = await self._request_with_retry(
            "GET", "/api/v1/activities", params=params or None
        )
        rows = data if isinstance(data, list) else data.get("activities")
        if not isinstance(rows, list) or (isinstance(data, dict) and data.get("count", len(rows)) > len(rows)):
            raise GhostfolioAPIError("Incomplete transaction history")
        orders = []
        for row in rows:
            date = str(row.get("date") or "")[:10]
            if (start_date and date < start_date) or (end_date and date > end_date):
                continue
            profile = row.get("SymbolProfile") or row.get("assetProfile") or {}
            ticker = row.get("symbol") or profile.get("symbol")
            owner = row.get("accountId") or (row.get("account") or row.get("Account") or {}).get("id")
            if account_id and owner != account_id or symbol and ticker != symbol.upper():
                raise GhostfolioAPIError("Unexpected transaction scope")
            if not row.get("isDraft"):
                # The pinned server leaves currency null for activities denominated
                # in the instrument's own currency.
                orders.append({
                    **row, "symbol": ticker, "accountId": owner,
                    "currency": row.get("currency") or profile.get("currency"),
                    "assetClass": row.get("assetClass") or profile.get("assetClass") or "UNKNOWN",
                })

        # Cache the result
        self._cache.set(cache_key, deepcopy(orders))

        logger.info(f"Retrieved {len(orders)} orders")
        return orders

    async def get_accounts(self) -> list[dict[str, Any]]:
        """Get all accounts.

        Returns:
            List of accounts
        """
        if self._use_mock:
            logger.debug("Returning mock accounts data")
            return deepcopy(MOCK_ACCOUNTS)

        # Check cache
        cache_key = f"ghostfolio:{self._scope}:accounts"
        cached = self._cache.get(cache_key)
        if cached:
            logger.debug("Returning cached accounts data")
            return deepcopy(cached)

        await self._ensure_authenticated()

        data = await self._request_with_retry("GET", "/api/v1/account")
        accounts = data if isinstance(data, list) else data.get("accounts", [])

        # Cache the result
        self._cache.set(cache_key, deepcopy(accounts))

        logger.info(f"Retrieved {len(accounts)} accounts")
        return accounts

    async def get_performance(
        self,
        timeframe: str = "YTD",
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """Get portfolio performance.

        Args:
            timeframe: Time period (Today, WTD, MTD, YTD, 1Y, 5Y, Max)
            account_id: Optional account filter

        Returns:
            Performance metrics
        """
        if placeholder(account_id):
            raise NotFoundError("A specific account ID is required")
        valid_timeframes = ["Today", "WTD", "MTD", "YTD", "1Y", "5Y", "Max"]
        if timeframe not in valid_timeframes:
            logger.warning(f"Invalid timeframe '{timeframe}', using YTD")
            timeframe = "YTD"

        if self._use_mock:
            logger.debug(f"Returning mock performance data for {timeframe}")
            result = {**MOCK_PERFORMANCE, "timeframe": timeframe, "data_age_seconds": 0, "is_mock": True}
            if account_id is not None:
                portfolio = await self.get_portfolio(account_id=account_id)
                value = portfolio["totalValue"]
                result["absoluteChange"] *= value / MOCK_PORTFOLIO["totalValue"]
                if value == 0:
                    result["relativeChange"] = 0
            return result

        # Check cache
        cache_key = f"ghostfolio:{self._scope}:performance:{timeframe}:{account_id or 'all'}"
        cached = self._cache.get(cache_key)
        if cached:
            logger.debug("Returning cached performance data")
            return deepcopy(cached)

        await self._ensure_authenticated()

        params = {"range": {"Today": "1d", "Max": "max"}.get(timeframe, timeframe.lower())}
        if account_id:
            params["accounts"] = account_id

        data = await self._request_with_retry("GET", "/api/v2/portfolio/performance", params=params)
        if data.get("hasError") or data.get("hasErrors") or data.get("timeframe", timeframe) != timeframe:
            raise GhostfolioAPIError("Performance unavailable for this period")
        if "performance" in data:
            metrics = data.get("performance") or {}
            data = {
                **metrics,
                "absoluteChange": metrics.get("netPerformanceWithCurrencyEffect"),
                "relativeChange": metrics.get(
                    "netPerformancePercentageWithCurrencyEffect",
                    metrics.get("netPerformanceInPercentageWithCurrencyEffect"),
                ),
            }

        # Add metadata
        data["timeframe"] = timeframe
        data["data_age_seconds"] = 0
        data["last_updated"] = datetime.utcnow().isoformat()

        # Cache the result
        self._cache.set(cache_key, deepcopy(data))

        logger.info(f"Retrieved performance data for {timeframe}")
        return data

    async def get_public_portfolio(self, access_id: str) -> dict[str, Any]:
        """Get public portfolio by access ID (no auth required).

        Args:
            access_id: Public access ID for the portfolio

        Returns:
            Portfolio data
        """
        if self._use_mock:
            logger.debug("Returning mock public portfolio data")
            return {**deepcopy(MOCK_PORTFOLIO), "access_id": access_id, "is_mock": True}

        # Check cache
        cache_key = f"ghostfolio:{self._scope}:public:{access_id}"
        cached = self._cache.get(cache_key)
        if cached:
            logger.debug("Returning cached public portfolio data")
            return deepcopy(cached)

        data = await self._request_with_retry(
            "GET", f"/api/v1/public/{access_id}/portfolio"
        )

        # Cache the result
        self._cache.set(cache_key, deepcopy(data))

        logger.info(f"Retrieved public portfolio {access_id}")
        return data

    def clear_cache(self) -> None:
        """Clear all cached data."""
        self._bearer_token = None
        self._cache.clear_prefix(f"ghostfolio:{self._scope}:")
        logger.info("Cleared Ghostfolio connection cache")

    def get_stats(self) -> dict[str, Any]:
        """Get client statistics.

        Returns:
            Stats including request count and cache info
        """
        return {
            "request_count": self._request_count,
            "use_mock": self._use_mock,
            "authenticated": self._bearer_token is not None,
            "base_url": self._base_url,
            "cache": self._cache.get_stats(f"ghostfolio:{self._scope}:"),
        }

    async def close(self) -> None:
        """Close the HTTP client."""
        await self._client.aclose()
        logger.info("GhostfolioClient closed")

    async def __aenter__(self) -> "GhostfolioClient":
        """Async context manager entry."""
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Async context manager exit."""
        await self.close()
