"""Volatility-based recommended weight caps (6a). Display only: never saved automatically.

Rule (docs/done/rebalance-draft.md, approved 2026-12-13):
sigma = sample standard deviation of the last 252 daily log returns x sqrt(252);
recommended cap % = 3 / sigma (sigma as a fraction), floored to a whole percent, kept in
2..40. Needs at least 201 stored bars (200 returns). Correlation is ignored.
"""

import statistics
from collections.abc import Sequence
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal, localcontext

from app.schemas.chart import DailyBar
from app.schemas.rebalance import RecommendedLimit

RISK_BUDGET_PCT = Decimal(3)
MIN_PCT, MAX_PCT = 2, 40
RETURNS = 252
MIN_BARS = 201
_TRADING_DAYS = Decimal(252)


def annual_volatility(bars: Sequence[DailyBar]) -> Decimal | None:
    """Annualized volatility as a fraction (0.25 = 25%), or None with too few bars."""
    if len(bars) < MIN_BARS:
        return None
    closes = [b.close for b in bars[-(RETURNS + 1) :]]
    with localcontext() as context:
        context.prec = 40
        returns = [(closes[i] / closes[i - 1]).ln() for i in range(1, len(closes))]
        return statistics.stdev(returns) * _TRADING_DAYS.sqrt()


def recommend_limit(ticker: str, bars: Sequence[DailyBar]) -> RecommendedLimit:
    sigma = annual_volatility(bars)
    if sigma is None:
        return RecommendedLimit(
            ticker=ticker,
            sigma_pct=None,
            recommended_pct=None,
            bars=len(bars),
            reason="short_history",
        )
    if sigma == 0:
        cap = MAX_PCT
    else:
        with localcontext() as context:
            context.prec = 40
            raw = RISK_BUDGET_PCT / sigma
        cap = int(raw.to_integral_value(rounding=ROUND_FLOOR))
    return RecommendedLimit(
        ticker=ticker,
        sigma_pct=(sigma * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        recommended_pct=min(max(cap, MIN_PCT), MAX_PCT),
        bars=len(bars),
    )
