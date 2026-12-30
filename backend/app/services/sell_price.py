"""Sell-side price references from stored daily bars. Pure functions: no I/O, no network.

docs/done/sell-price-draft.md (AI-recommended design, user instruction 2026-12-11):
- review: lowest price (whole cents) at which the 6e sell score reaches 70, holding today's
  52-week high/low and SMA200 fixed (a one-close approximation).
- resistance: nearest swing level at or above the close in the last 252 bars.
- year_high: highest daily high in the last 252 bars.
- support: nearest swing support below the close (the C1 support).
- User review 2026-12-13: when the review price is more than 50% above the close, the nearest
  resistance becomes the primary reference (if one exists); with no swing support below,
  the 52-week low is the support to re-check (basis "year_low").
- Support break (docs/done/support-break-draft.md, approved 2026-12-13): the most recent of the last
  5 bars whose close is below the nearest swing support under the previous close, found in the
  252 bars before that day. No support or fewer than 252 earlier bars -> that day is not judged.
Prices 2 decimals, percents 2 decimals, ROUND_HALF_UP. Results of user rules, not advice.
"""

from collections.abc import Iterator, Sequence
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, localcontext

from app.schemas.chart import DailyBar
from app.schemas.signal import SellPriceKey, SellPriceLevel, SellPrices, SupportBreak
from app.services.chart_indicators import sma, swing_levels
from app.services.signal_score import SELL_REVIEW_AT, SMA_WINDOW, YEAR_BARS, scale

_CENT = Decimal("0.01")
_SCORE = Decimal("0.1")
_HUNDRED = Decimal(100)
_A3_TOP = Decimal("1.2")  # A3 scores 0 at +20% over SMA200
BREAK_LOOKBACK = 5  # trading days, the last bar included
FAR_REVIEW_PCT = Decimal(50)  # review price this far above the close -> resistance is primary


def _q(value: Decimal, step: Decimal = _CENT) -> Decimal:
    return value.quantize(step, rounding=ROUND_HALF_UP)


def sell_score_at(price: Decimal, high: Decimal, low: Decimal, average: Decimal) -> Decimal:
    """6e sell score for a hypothetical close with fixed 52-week range and SMA200."""
    with localcontext() as context:
        context.prec = 60
        a1 = scale("A1", (price - low) / (high - low) * _HUNDRED)
        a3 = scale("A3", (price / average - 1) * _HUNDRED)
    return _q((_HUNDRED - a1 + _HUNDRED - a3) / 2, _SCORE)


def review_price(high: Decimal, low: Decimal, average: Decimal) -> Decimal:
    """Lowest whole-cent price whose sell score is 70 or more. The score rises with price."""
    top = max(high, average * _A3_TOP).quantize(_CENT, rounding=ROUND_CEILING) + _CENT
    lo, hi = 1, int(top / _CENT)  # in cents; the score at `hi` is 100
    while lo < hi:
        mid = (lo + hi) // 2
        if sell_score_at(Decimal(mid) * _CENT, high, low, average) >= SELL_REVIEW_AT:
            hi = mid
        else:
            lo = mid + 1
    return Decimal(lo) * _CENT


def _pct(price: Decimal, base: Decimal | None) -> Decimal | None:
    if base is None or base == 0:
        return None
    with localcontext() as context:
        context.prec = 60
        return _q((price / base - 1) * _HUNDRED)


def _level(
    key: SellPriceKey,
    price: Decimal | None,
    close: Decimal,
    cost: Decimal | None,
    reached: bool | None = None,
    basis: str | None = None,
) -> SellPriceLevel:
    if price is None:
        return SellPriceLevel(
            key=key, price=None, distance_pct=None, vs_cost_pct=None, reached=reached
        )
    price = _q(price)
    return SellPriceLevel(
        key=key,
        price=price,
        distance_pct=_pct(price, close),
        vs_cost_pct=_pct(price, cost),
        reached=reached,
        basis=basis,
    )


def sell_prices(bars: Sequence[DailyBar], average_cost: Decimal | None) -> SellPrices:
    """Sell-side references as of the last bar. `bars` oldest first."""
    if not bars:
        raise ValueError("No daily bars")
    last = bars[-1]
    close = last.close
    base = {
        "ticker": last.ticker,
        "as_of": last.bar_date,
        "close": close,
        "average_cost": average_cost,
    }
    average = sma(bars, SMA_WINDOW)
    if len(bars) < YEAR_BARS or average is None:
        return SellPrices(**base, levels=[], reason="short_history")
    year = bars[-YEAR_BARS:]
    high, low = max(b.high for b in year), min(b.low for b in year)
    if high == low:
        return SellPrices(**base, levels=[], reason="flat_range")
    levels = swing_levels(year, close)
    review = review_price(high, low, average)
    reached = sell_score_at(close, high, low, average) >= SELL_REVIEW_AT
    resistance = levels.resistances[0].price if levels.resistances else None
    if levels.supports:
        support, basis = levels.supports[0].price, None
    else:
        support, basis = low, "year_low"
    review_level = _level("review", review, close, average_cost, reached)
    far = review_level.distance_pct is not None and review_level.distance_pct > FAR_REVIEW_PCT
    return SellPrices(
        **base,
        levels=[
            review_level,
            _level("resistance", resistance, close, average_cost),
            _level("year_high", high, close, average_cost),
            _level("support", support, close, average_cost, basis=basis),
        ],
        primary="resistance" if far and resistance is not None else "review",
    )


def _judged_days(bars: Sequence[DailyBar]) -> Iterator[tuple[DailyBar, Decimal]]:
    """Each of the last 5 bars, latest first, that has a support seen the day before."""
    for j in range(len(bars) - 1, max(len(bars) - BREAK_LOOKBACK, YEAR_BARS) - 1, -1):
        before = bars[j - YEAR_BARS : j]
        supports = swing_levels(before, before[-1].close).supports
        if supports:
            yield bars[j], supports[0].price


def support_judgeable(bars: Sequence[DailyBar]) -> bool:
    """False when `recent_support_break` returns None because no day could be judged."""
    return next(_judged_days(bars), None) is not None


def recent_support_break(bars: Sequence[DailyBar]) -> SupportBreak | None:
    """Most recent close in the last 5 bars below the support seen the day before.

    `bars` oldest first.
    """
    for bar, support in _judged_days(bars):
        if bar.close < support:
            return SupportBreak(
                break_date=bar.bar_date,
                support=_q(support),
                close=_q(bar.close),
                below_pct=_pct(bar.close, support),
            )
    return None
