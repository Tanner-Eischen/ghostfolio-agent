"""Portfolio Analysis Tool - Analyze holdings, allocation, and performance."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from langchain_core.tools import tool
from langsmith import traceable
from pydantic import BaseModel, Field

from src.api.ghostfolio import (
    AuthenticationError,
    GhostfolioAPIError,
    GhostfolioClient,
    NotFoundError,
)
from src.utils.logging import get_logger

logger = get_logger(__name__)


# ============================================================================
# Input/Output Models
# ============================================================================


class PortfolioAnalysisInput(BaseModel):
    """Input schema for portfolio_analysis tool."""

    account_id: str | None = Field(
        default=None,
        description="Optional specific account ID to analyze. If not provided, analyzes all accounts.",
    )
    timeframe: str = Field(
        default="YTD",
        description="Timeframe for performance analysis. Options: Today, WTD, MTD, YTD, 1Y, 5Y, Max",
    )


class Holding(BaseModel):
    """A single portfolio holding."""

    symbol: str = Field(description="Asset symbol (e.g., AAPL, BTC)")
    name: str = Field(description="Full name of the asset")
    quantity: float = Field(description="Number of shares/units held")
    value: float = Field(description="Current market value in base currency")
    allocation_pct: float = Field(description="Percentage of total portfolio")
    asset_class: str | None = Field(default=None, description="Asset class (EQUITY, FIXED_INCOME, etc.)")


class Performance(BaseModel):
    """Portfolio performance metrics."""

    absolute_change: float | None = Field(
        default=None, allow_inf_nan=False, description="Absolute change in value"
    )
    relative_change: float | None = Field(
        default=None,
        allow_inf_nan=False,
        description="Relative change as decimal (e.g., 0.10 = 10%)",
    )
    timeframe: str = Field(description="Timeframe of performance calculation")


class PortfolioAnalysisResult(BaseModel):
    """Result of portfolio analysis."""

    total_value: float = Field(description="Total portfolio value in base currency")
    holdings: list[Holding] = Field(description="List of portfolio holdings")
    performance: Performance = Field(description="Performance metrics")
    diversification_score: float = Field(
        default=0.0,
        description="Diversification score from 0-100",
        ge=0,
        le=100,
    )
    currency: str | None = Field(default="USD", description="Base currency of the portfolio")
    investments: float | None = Field(default=None, allow_inf_nan=False)
    net_worth: float | None = Field(default=None, allow_inf_nan=False)
    liabilities: float | None = Field(default=None, allow_inf_nan=False)
    cash_balance: float = Field(default=0, allow_inf_nan=False)
    account_name: str | None = None
    last_updated: str = Field(description="Timestamp of last data update")
    data_source: str = Field(default="ghostfolio", description="Source of portfolio data")
    is_mock: bool = Field(default=False, description="True when these are synthetic demo holdings")
    account_filter: str | None = Field(
        default=None, description="Account ID if filtered to specific account"
    )


# ============================================================================
# Diversification Score Calculator
# ============================================================================


@traceable(name="calculate_diversification_score", run_type="tool")
def calculate_diversification_score(holdings: list[dict[str, Any]]) -> float:
    """Calculate a diversification score based on portfolio holdings.

    The score is based on:
    1. Number of holdings (0-30 points): More holdings = better diversification
    2. Allocation balance (0-40 points): Using Herfindahl-Hirschman Index (HHI)
       - Lower HHI (less concentration) = better diversification
    3. Asset class diversity (0-30 points): More asset classes = better diversification

    Args:
        holdings: List of holding dictionaries with allocation_pct and asset_class

    Returns:
        Diversification score from 0-100
    """
    if not holdings:
        return 0.0

    # 1. Number of holdings score (0-30 points)
    # Reward more holdings, capped at 20 holdings for max score
    num_holdings = len(holdings)
    holdings_score = min(30, num_holdings * 1.5)

    # 2. Allocation balance score using HHI (0-40 points)
    # HHI = sum of squared allocation percentages
    # Perfect diversification (equal weight) gives lowest HHI
    allocation_pcts = [h.get("allocation_pct", h.get("allocationPct", 0)) for h in holdings]
    hhi = sum((p / 100) ** 2 for p in allocation_pcts)

    # HHI ranges from 1/n (perfect diversification) to 1 (single asset)
    # Invert to get score: lower HHI = higher score
    # For 6 holdings, perfect HHI = 1/6 = 0.167
    min_hhi = 1 / max(num_holdings, 1)
    if hhi <= min_hhi:
        balance_score = 40.0
    else:
        # Scale from min_hhi to 1.0
        balance_score = max(0, 40 * (1 - (hhi - min_hhi) / (1 - min_hhi)))

    # 3. Asset class diversity score (0-30 points)
    asset_classes = set()
    for h in holdings:
        asset_class = h.get("asset_class", h.get("assetClass", "UNKNOWN"))
        if asset_class:
            asset_classes.add(asset_class)

    # Reward multiple asset classes (max 5 for full score)
    num_asset_classes = len(asset_classes)
    asset_class_score = min(30, num_asset_classes * 6)

    total_score = holdings_score + balance_score + asset_class_score

    logger.debug(
        f"Diversification score: {total_score:.1f} "
        f"(holdings={holdings_score:.1f}, balance={balance_score:.1f}, "
        f"asset_class={asset_class_score:.1f})"
    )

    return round(total_score, 1)


# ============================================================================
# Tool Implementation
# ============================================================================


@tool
async def portfolio_analysis(
    account_id: str | None = None,
    timeframe: str = "YTD",
) -> PortfolioAnalysisResult:
    """Analyze user's portfolio including holdings, allocation, and performance metrics.

    Use this tool when the user asks about:
    - Total portfolio value
    - Current holdings and their allocation
    - Portfolio performance over a time period
    - How diversified their portfolio is

    Args:
        account_id: Optional specific account to analyze. If None, analyzes all accounts.
        timeframe: Time period for performance (Today, WTD, MTD, YTD, 1Y, 5Y, Max)

    Returns:
        PortfolioAnalysisResult with total value, holdings, performance, and diversification score
    """
    # Validate timeframe
    valid_timeframes = ["Today", "WTD", "MTD", "YTD", "1Y", "5Y", "Max"]
    if timeframe not in valid_timeframes:
        logger.warning(f"Invalid timeframe '{timeframe}', defaulting to YTD")
        timeframe = "YTD"

    logger.info("Analyzing portfolio")

    async with GhostfolioClient() as client:
        try:
            # Request already scoped positions from the provider, not symbol-filtered global totals.
            portfolio_data = await client.get_portfolio(account_id=account_id)
            holdings_data = portfolio_data.get("holdings", [])

            # Fetch performance data
            try:
                performance_data = await client.get_performance(
                    timeframe=timeframe, account_id=account_id
                )
            except GhostfolioAPIError:
                performance_data = None

            if any(
                not isinstance(h, dict)
                or not h.get("symbol")
                or any(type(h.get(key)) not in (float, int) for key in ("value", "quantity"))
                for h in holdings_data
            ):
                return {"error": "incomplete_portfolio"}
            # Build holdings list
            holdings = [
                Holding(
                    symbol=h.get("symbol", "UNKNOWN"),
                    name=h.get("name", "Unknown Asset"),
                    quantity=float(h.get("quantity", 0)),
                    value=float(h.get("value", 0)),
                    allocation_pct=float(h.get("allocation_pct", h.get("allocationPct", 0))),
                    asset_class=h.get("asset_class", h.get("assetClass")),
                )
                for h in holdings_data
            ]

            # Calculate total value
            cash = Decimal(str(portfolio_data.get("cash_balance", 0)))
            total = sum((Decimal(str(h.value)) for h in holdings), cash)
            reported = portfolio_data.get("total_value", portfolio_data.get("totalValue"))
            if not total.is_finite() or (
                reported is not None and abs(total - Decimal(str(reported))) > Decimal("0.01")
            ):
                return {"error": "inconsistent_portfolio_total"}
            total_value = float(total)

            # Calculate diversification score
            diversification_score = calculate_diversification_score(holdings_data)

            # Build performance metrics
            perf = performance_data or {}
            if perf.get("timeframe", timeframe) != timeframe or perf.get("hasError"):
                perf = {}

            performance = Performance(
                absolute_change=perf.get("absolute_change", perf.get("absoluteChange")),
                relative_change=perf.get("relative_change", perf.get("relativeChange")),
                timeframe=timeframe,
            )

            # Get currency and last updated
            currency = portfolio_data.get("currency")
            last_updated = portfolio_data.get("last_updated", datetime.utcnow().isoformat())

            result = PortfolioAnalysisResult(
                total_value=total_value,
                holdings=holdings,
                performance=performance,
                diversification_score=diversification_score,
                currency=currency,
                last_updated=last_updated,
                data_source="ghostfolio",
                is_mock=portfolio_data.get("is_mock", False),
                account_filter=account_id,
                cash_balance=float(cash),
                investments=portfolio_data.get("investments"),
                net_worth=portfolio_data.get("net_worth"),
                liabilities=portfolio_data.get("liabilities"),
                account_name=portfolio_data.get("account_name"),
            )

            # Return dict for JSON-serializable tool output (evals field_present checks)
            return result.model_dump(mode="json")

        except NotFoundError:
            return {"error": "account_not_found", "account_id": account_id,
                    "message": "The requested account does not exist."}
        except AuthenticationError:
            logger.warning("Portfolio analysis: Ghostfolio authentication failed")
            return (
                "I couldn't access your portfolio. The Ghostfolio connection may not be set up, "
                "or your access token may be missing or invalid. Please add your Ghostfolio access token "
                "(from Ghostfolio → Settings → Security) in the configuration so I can fetch your data."
            )
        except GhostfolioAPIError as e:
            logger.warning("Portfolio analysis: Ghostfolio API error: %s", e)
            return (
                "I couldn't complete that request to your portfolio. Please check your Ghostfolio configuration "
                "or try again later. If you need help, ask me how to set up Ghostfolio."
            )
        except Exception as e:
            logger.error(f"Portfolio analysis failed: {e}")
            raise


# ============================================================================
# Tool Export
# ============================================================================

__all__ = ["portfolio_analysis", "PortfolioAnalysisResult", "Holding", "Performance"]
