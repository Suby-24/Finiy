"""6a weight adjustment plan (docs/done/rebalance-draft.md). Calculation only: no orders.

Weights are % of total assets including cash. All trades are placed by the user.
"""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

RebalanceReason = Literal[
    "limit",
    "target",
    "within_band",
    "no_target",
    "cash_short",
    "under_one_share",
    "limit_fraction",
    "target_fraction",
]


class RebalanceAction(BaseModel):
    ticker: str
    action: Literal["sell", "buy", "none"]
    quantity: int  # whole shares
    price: Decimal
    amount: Decimal  # quantity x price, 2 decimals
    weight_before: Decimal
    weight_after: Decimal
    target_pct: Decimal | None  # effective target = min(target, limit)
    limit_pct: Decimal | None
    reason: RebalanceReason


class RebalancePlan(BaseModel):
    status: Literal["ok", "incomplete", "no_balance"]
    as_of: date | None  # earliest price date used
    total_value: Decimal | None
    cash_before: Decimal | None
    cash_after: Decimal | None
    target_cash: Decimal | None  # kept aside for unset target weight; None without targets
    sell_total: Decimal
    buy_total: Decimal
    buy_scale_pct: Decimal | None  # % of wanted buys that fit the cash; None if no cut
    band_pct: Decimal
    actions: list[RebalanceAction]
    warnings: list[str]  # e.g. "target_above_limit:AAA", "unused_target:BBB"


class RecommendedLimit(BaseModel):
    ticker: str
    sigma_pct: Decimal | None  # annualized volatility of daily log returns, 2 decimals
    recommended_pct: int | None
    bars: int
    reason: str | None = None  # "short_history" when under the minimum bars
