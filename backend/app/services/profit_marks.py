"""Take-profit steps: every +50% over the average cost, review selling a third (user rule).

docs/sell-review-chat-draft.md, section 3. Shared by the daily report and the sell review.
"""

from decimal import Decimal

from app.schemas.balance import BalanceHolding
from app.schemas.portfolio import ValuationRequest
from app.services.portfolio import calculate_portfolio_valuation
from app.services.portfolio_report import pnl_rate

STAGE_PCT = 50


def holding_pnl_pct(holding: BalanceHolding, close: Decimal) -> Decimal | None:
    """Profit rate at `close` by the agreed valuation rule; None if the average cost is 0."""
    [position] = calculate_portfolio_valuation(
        ValuationRequest.model_validate(
            {
                "currency": "USD",
                "as_of": "2000-01-01",  # required by the schema; does not affect the rate
                "cash": "0",
                "holdings": [
                    {
                        "ticker": holding.ticker,
                        "quantity": str(holding.quantity),
                        "average_cost": str(holding.average_cost),
                        "price": str(close),
                    }
                ],
            }
        )
    ).positions
    return pnl_rate(position.unrealized_pnl, position.cost_basis)


def stage_of(pnl_pct: Decimal) -> int:
    """+49.99% is step 0, +50.00% step 1, +120% step 2. A loss is step 0."""
    return int(pnl_pct // STAGE_PCT) if pnl_pct >= STAGE_PCT else 0


def third_of(quantity: Decimal) -> int:
    """Whole shares in a third of the holding, rounded down."""
    return int(quantity // 3)
