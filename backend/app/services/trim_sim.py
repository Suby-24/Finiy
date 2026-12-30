"""Profit-trimming comparison on fixed portfolios. Pure functions: no I/O.

docs/done/trim-sim-draft.md (approved 2026-12-30). The same stocks are bought at the same open and
held to the same end date. Only what happens after a gain differs:
- hold: no trades.
- trim: a close at or above entry x (1 + 50% x k) sells 1/3 of the shares left, once per level k.
  A close that crosses several levels at once sells for each of them.
- cap: at the last close of each month, a stock above 20% of equity is cut back to 20%.
- cap30: the same with 30%.
- two_step: at the last close of each month, a stock in an uptrend is cut back only above 30%, to
  30%. Any other stock is cut back above 20%, to 20%. Uptrend: see `uptrend`.
- rebalance: at the last close of each month, if any stock is more than 2%p away from its
  starting weight, every stock is returned to that weight. Buys are scaled down to the cash.
Orders fill at the stock's next open. `to_spy` moves trim/cap proceeds into SPY at that open.
Cost is a share of each trade amount. Idle cash earns nothing. Floats: these are statistics, not
account balances. Rules applied to past prices, not investment advice.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

from app.schemas.chart import DailyBar
from app.services.chart_indicators import sma
from app.services.sell_price import recent_support_break
from app.services.signal_score import SMA_WINDOW

RULES = ("hold", "trim", "cap", "cap30", "two_step", "rebalance")
TRIM_STEP = 0.5
TRIM_SHARE = 1 / 3
CAP = 0.20
TREND_CAP = 0.30
BAND = 0.02


@dataclass(frozen=True)
class Stock:
    """Prices aligned to the window days. `opens` is None on days without a bar."""

    ticker: str
    opens: Sequence[float | None]
    closes: Sequence[float]  # last known close
    ends: int | None = None  # day index of the final bar when it ends inside the window
    trend: Callable[[int], bool] | None = None  # day index -> uptrend at that close


@dataclass(frozen=True)
class Window:
    days: Sequence[date]
    spy_open: Sequence[float]
    spy_close: Sequence[float]
    stocks: Sequence[Stock]


@dataclass
class Path:
    curve: list[float]
    cash: list[float]
    trades: int
    fees: float
    final_pnl: list[float]  # per stock, share of its starting amount
    watched: dict[tuple[int, int], float] = field(default_factory=dict)  # (stock, day) -> pnl


def month_ends(days: Sequence[date]) -> set[int]:
    """Indices of the last trading day of each month, excluding the unfinished final one."""
    return {i for i in range(len(days) - 1) if days[i].month != days[i + 1].month}


def uptrend(bars: Sequence[DailyBar]) -> bool:
    """Last close above its 200-day average and no support break in the last 5 bars.

    `bars` oldest first, ending on the day judged. Too little history counts as no uptrend.
    """
    average = sma(bars, SMA_WINDOW)
    return average is not None and bars[-1].close > average and recent_support_break(bars) is None


def simulate(
    window: Window,
    rule: str,
    *,
    to_spy: bool = False,
    cost: float = 0.001,
    initial: float = 100_000.0,
    watch: Mapping[int, Sequence[int]] | None = None,
) -> Path:
    if rule not in RULES:
        raise ValueError(f"Unknown rule: {rule}")
    stocks = window.stocks
    n, last = len(stocks), len(window.days) - 1
    stake = initial / n
    keep = 1 - cost
    entry = [s.opens[0] for s in stocks]
    if any(not p for p in entry):
        raise ValueError("Every stock needs an open on the first day")
    shares = [stake * keep / p for p in entry]
    flow = [0.0] * n  # cash taken out of (+) or added to (-) each stock after the first buy
    level = [1] * n
    cash = spy_units = 0.0
    fees = initial * cost
    trades = 0
    pending: dict[int, float] = {}
    checks = month_ends(window.days)
    path = Path([], [], 0, 0.0, [])

    for d in range(last + 1):
        # 1. Orders at the open: sells first, then buys within the cash.
        if pending:
            ready = {k: q for k, q in pending.items() if stocks[k].opens[d] is not None}
            proceeds = 0.0
            for k, q in ready.items():
                del pending[k]
                if q < 0:
                    sold = min(-q, shares[k])
                    gross = sold * stocks[k].opens[d]
                    shares[k] -= sold
                    flow[k] += gross * keep
                    proceeds += gross * keep
                    fees += gross * cost
                    trades += 1
            if to_spy and proceeds:
                spy_units += proceeds * keep / window.spy_open[d]
                fees += proceeds * cost
            else:
                cash += proceeds
            buys = {k: q * stocks[k].opens[d] / keep for k, q in ready.items() if q > 0}
            needed = sum(buys.values())
            scale = min(1.0, cash / needed) if needed else 0.0
            for k, spend in buys.items():
                spend *= scale
                if spend <= 0:
                    continue
                shares[k] += spend * keep / stocks[k].opens[d]
                flow[k] -= spend
                cash -= spend
                fees += spend * cost
                trades += 1

        # 2. Close: a stock whose data ends here is sold at its last close.
        for k, s in enumerate(stocks):
            if s.ends == d and d != last and shares[k]:
                gross = shares[k] * s.closes[d]
                shares[k] = 0.0
                pending.pop(k, None)
                flow[k] += gross * keep
                cash += gross * keep
                fees += gross * cost
                trades += 1
        if d == last:
            for k, s in enumerate(stocks):
                gross = shares[k] * s.closes[d]
                shares[k] = 0.0
                flow[k] += gross * keep
                cash += gross * keep
                fees += gross * cost
            gross = spy_units * window.spy_close[d]
            spy_units = 0.0
            cash += gross * keep
            fees += gross * cost
        values = [q * s.closes[d] for q, s in zip(shares, stocks, strict=True)]
        equity = cash + spy_units * window.spy_close[d] + sum(values)
        path.curve.append(equity)
        # The final day is all cash only because of the closing sale: repeat the day before.
        path.cash.append(path.cash[-1] if d == last and path.cash else cash / equity)
        for k in (watch or {}).get(d, ()):
            path.watched[(k, d)] = (flow[k] + values[k]) / stake - 1
        if d == last:
            break

        # 3. Signals at the close -> orders for the next open.
        if rule == "trim":
            for k, s in enumerate(stocks):
                left = shares[k]
                while shares[k] and s.closes[d] >= entry[k] * (1 + TRIM_STEP * level[k]):
                    level[k] += 1
                    left *= 1 - TRIM_SHARE
                if left < shares[k]:
                    pending[k] = pending.get(k, 0.0) - (shares[k] - left)
        elif rule in ("cap", "cap30", "two_step") and d in checks:
            for k, value in enumerate(values):
                limit = TREND_CAP if rule == "cap30" else CAP
                if rule == "two_step" and value > CAP * equity and stocks[k].trend(d):
                    limit = TREND_CAP
                if value > limit * equity:
                    pending[k] = -(value - limit * equity) / stocks[k].closes[d]
        elif rule == "rebalance" and d in checks:
            alive = [k for k in range(n) if shares[k]]
            if any(abs(values[k] / equity - 1 / n) > BAND for k in alive):
                for k in alive:
                    pending[k] = (equity / n - values[k]) / stocks[k].closes[d]

    path.trades, path.fees = trades, fees
    path.final_pnl = [f / stake - 1 for f in flow]
    return path


def scaled_hold(hold: Path, cash_level: float) -> list[float]:
    """Hold with part of the money left in cash from the start, so that its average cash share
    equals `cash_level`. Tells apart 'the rule helped' from 'less money was invested'."""
    initial = 100_000.0
    base = [v * c for v, c in zip(hold.curve, hold.cash, strict=True)]

    def level(f: float) -> float:
        total = sum(
            ((1 - f) * initial + f * b) / ((1 - f) * initial + f * v)
            for v, b in zip(hold.curve, base, strict=True)
        )
        return total / len(hold.curve)

    low, high = 0.0, 1.0
    if cash_level <= level(1.0):
        return list(hold.curve)
    for _ in range(50):
        mid = (low + high) / 2
        if level(mid) > cash_level:
            low = mid
        else:
            high = mid
    return [(1 - high) * initial + high * v for v in hold.curve]


def round_trip(stock: Stock) -> tuple[int | None, int | None]:
    """(first close at +50% or more over the first open, first later close at or below it)."""
    entry = stock.opens[0]
    end = len(stock.closes) if stock.ends is None else stock.ends + 1
    up = next((d for d in range(end) if stock.closes[d] >= entry * (1 + TRIM_STEP)), None)
    if up is None:
        return None, None
    return up, next((d for d in range(up + 1, end) if stock.closes[d] <= entry), None)


def cagr(curve: Sequence[float], years: float, initial: float = 100_000.0) -> float:
    return ((curve[-1] / initial) ** (1 / years) - 1) * 100


def max_drawdown(curve: Sequence[float], initial: float = 100_000.0) -> float:
    peak, worst = initial, 0.0
    for v in curve:
        peak = max(peak, v)
        worst = min(worst, v / peak - 1)
    return worst * 100
