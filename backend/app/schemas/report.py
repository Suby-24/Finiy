"""Valuation of the stored balance with cached prices, plus basic concentration checks."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.market import PriceQuote
from app.schemas.portfolio import ValuationResponse


class TopHolding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str
    weight_pct: Decimal


class Concentration(BaseModel):
    """Weights are % of total assets incl. cash; HHI is over securities only (0–10000)."""

    model_config = ConfigDict(extra="forbid")

    top_holdings: list[TopHolding]
    largest_weight_pct: Decimal
    top3_weight_pct: Decimal
    securities_hhi: Decimal | None
    effective_holdings: Decimal | None


class LimitCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str
    weight_pct: Decimal
    limit_pct: Decimal | None
    status: Literal["exceeded", "within", "not_set"]


class WeightLimitReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["not_set", "all_within", "exceeded"]
    checks: list[LimitCheck]
    unused_limits: list[str]


class PortfolioReport(BaseModel):
    """`valuation` is None unless every holding has a cached price (`status == "complete"`)."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["complete", "incomplete", "no_balance"]
    balance_date: date | None
    balance_updated_at: datetime | None
    prices: list[PriceQuote]
    missing_prices: list[str]
    price_dates: list[date]
    mixed_price_dates: bool
    # valuation.as_of is the EARLIEST price date used; see prices[] for each ticker's date.
    valuation: ValuationResponse | None
    # P&L / cost basis x 100, 2 dp ROUND_HALF_UP; None when cost is 0. Cash excluded.
    pnl_rate_pct: Decimal | None = None
    position_pnl_rates: dict[str, Decimal | None] = {}
    concentration: Concentration | None
    weight_limits: WeightLimitReport | None
    notes: list[str]
