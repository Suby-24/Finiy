"""Trade simulation of the 6e buy/sell rules on past daily bars. Pure functions: no I/O.

docs/done/trade-sim-draft.md (approved 2026-12-13):
- Signals: weekly, from the last bar of each ISO week, using bars up to that day only.
- Buy: buy_candidate, not sell_review the same day, liquid that day, not held. Next trading
  day's open. Up to `slots` holdings; more candidates than free slots -> higher buy score first,
  then ticker. Amount = equity at the signal close / slots, at most the cash left.
- Market filter (optional): no new buys while SPY close < SPY SMA200 on the signal day.
- Sell (exit_rule, added 2026-12-13 on user request): sell_review = daily sell score (close)
  >= 70; support_break = close below the C1 support at the signal (none -> max hold only);
  support_sma50 = support stop until a close >= entry +10%, then a close below SMA50;
  trailing = close <= peak close since entry x (1 - 15%); hold = max hold only.
  spike / overheat (added 2026-12-13 on user request): support stop first; then, only while
  the close is above the entry price, spike = N-trading-day return >= X% and overheat =
  (close - SMA20) / ATR14 >= k (ATR14 = simple mean of 14 true ranges; ATR 0 -> no sell).
  Each -> next open. Held `max_hold_days` calendar days -> next
  open. A ticker whose bars end before the simulation ends is sold at its last close.
- Cost: `cost_pct` of each trade amount, on both buy and sell. Fractional shares.
- Random control: same slots and exits; each week buys as many names as the rule had
  candidates, picked at random (seeded) from that week's scored liquid tickers.
Rules applied to past prices, not investment advice.
"""

import math
import random
from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from statistics import mean, pstdev

from app.schemas.chart import DailyBar
from app.schemas.signal import SignalWeights
from app.schemas.trade_sim import PeriodStats, SimConfig, SimResult, Trade, TradeStats
from app.services.chart_indicators import sma
from app.services.sell_price import sell_score_at
from app.services.signal_backtest import weekly_indices
from app.services.signal_score import SELL_REVIEW_AT, SMA_WINDOW, YEAR_BARS, score_signal

Eligible = Callable[[Sequence[DailyBar], int], bool]
_HUNDRED = Decimal(100)
_PCT = Decimal("0.01")
_MONEY = Decimal("0.01")
TRADING_DAYS = 252
ATR_WINDOW = 14


def _q(value: Decimal, step: Decimal = _PCT) -> Decimal:
    return value.quantize(step, rounding=ROUND_HALF_UP)


def _f(value: float) -> Decimal:
    return _q(Decimal(repr(value)))


@dataclass(frozen=True)
class Signal:
    ticker: str
    buy_score: Decimal
    candidate: bool  # buy_candidate and not sell_review the same day
    support: Decimal | None = None
    near_score: Decimal | None = None
    above_sma200: bool = False


@dataclass
class _Position:
    shares: Decimal
    spent: Decimal
    signal_date: date
    entry_date: date
    entry_price: Decimal
    last_close: Decimal
    support: Decimal | None
    peak: Decimal
    armed: bool = False  # support_sma50: switched from the support stop to SMA50


class Market:
    """Bars, weekly signals and a daily sell-score cache shared by every simulation run."""

    def __init__(
        self,
        bars_by_ticker: Mapping[str, Sequence[DailyBar]],
        benchmark: Sequence[DailyBar],
        weights: SignalWeights,
        eligible: Eligible | None = None,
    ) -> None:
        self.bars = {t: list(b) for t, b in bars_by_ticker.items() if b}
        self.index = {t: {b.bar_date: i for i, b in enumerate(b)} for t, b in self.bars.items()}
        self.benchmark = list(benchmark)
        self.weights = weights
        self.signals: dict[date, list[Signal]] = {}
        spy_dates = [b.bar_date for b in self.benchmark]
        for ticker, bars in self.bars.items():
            for i in weekly_indices(bars):
                if i < YEAR_BARS - 1 or (eligible is not None and not eligible(bars, i)):
                    continue
                window = bars[: i + 1]
                spy = self.benchmark[: bisect_right(spy_dates, window[-1].bar_date)]
                s = score_signal(window, spy, window[-1].bar_date, weights.as_dict())
                if s.buy_score is None:
                    continue
                review = s.sell_score is not None and s.sell_score >= SELL_REVIEW_AT
                near = None
                above = False
                if s.support_price is not None and not s.new_low and not review:
                    distance = (s.close - s.support_price) / s.close
                    if 0 <= distance <= Decimal("0.03"):
                        near = (1 - distance) * _HUNDRED
                        average = sma(window[-SMA_WINDOW:], SMA_WINDOW)
                        above = average is not None and s.close > average
                self.signals.setdefault(window[-1].bar_date, []).append(
                    Signal(
                        ticker,
                        s.buy_score,
                        s.buy_verdict == "buy_candidate" and not review,
                        s.support_price,
                        near,
                        above,
                    )
                )
        start = min(self.signals) if self.signals else None
        self.calendar = [d for d in spy_dates if start is not None and d >= start]
        closes = [b.close for b in self.benchmark]
        self.spy_close = dict(zip(spy_dates, closes, strict=True))
        self.spy_below: dict[date, bool] = {}
        total = Decimal(0)
        for i, (day, close) in enumerate(zip(spy_dates, closes, strict=True)):
            total += close
            if i >= SMA_WINDOW:
                total -= closes[i - SMA_WINDOW]
            if i >= SMA_WINDOW - 1:
                self.spy_below[day] = close < total / SMA_WINDOW
        self._sell: dict[tuple[str, int], Decimal | None] = {}
        self._sma: dict[tuple[str, int, int], Decimal | None] = {}
        self._atr: dict[tuple[str, int], Decimal | None] = {}

    def sma(self, ticker: str, i: int, window: int) -> Decimal | None:
        key = (ticker, i, window)
        if key not in self._sma:
            self._sma[key] = sma(self.bars[ticker][max(0, i - window + 1) : i + 1], window)
        return self._sma[key]

    def atr14(self, ticker: str, i: int) -> Decimal | None:
        """Simple mean of the last 14 true ranges (not Wilder smoothing); None if too short."""
        key = (ticker, i)
        if key not in self._atr:
            value = None
            if i >= ATR_WINDOW:
                bars = self.bars[ticker]
                ranges = [
                    max(
                        bars[j].high - bars[j].low,
                        abs(bars[j].high - bars[j - 1].close),
                        abs(bars[j].low - bars[j - 1].close),
                    )
                    for j in range(i - ATR_WINDOW + 1, i + 1)
                ]
                value = sum(ranges, Decimal(0)) / ATR_WINDOW
            self._atr[key] = value
        return self._atr[key]

    def sell_score(self, ticker: str, i: int) -> Decimal | None:
        key = (ticker, i)
        if key not in self._sell:
            bars = self.bars[ticker]
            value = None
            if i >= YEAR_BARS - 1:
                year = bars[i - YEAR_BARS + 1 : i + 1]
                high, low = max(b.high for b in year), min(b.low for b in year)
                average = sma(bars[: i + 1], SMA_WINDOW)
                if high != low and average:
                    value = sell_score_at(bars[i].close, high, low, average)
            self._sell[key] = value
        return self._sell[key]


def simulate(market: Market, config: SimConfig, *, trace: dict | None = None) -> SimResult:
    if len(market.calendar) < 2:
        raise ValueError("Not enough trading days with signals to simulate")
    rate = config.cost_pct / _HUNDRED
    rng = random.Random(config.seed)
    cash = config.initial
    fees = Decimal(0)
    positions: dict[str, _Position] = {}
    pending_sells: dict[str, str] = {}
    pending_buys: list[tuple[str, date, Decimal, Decimal | None]] = []
    keep = 1 - config.trailing_pct / _HUNDRED
    arm = 1 + config.arm_pct / _HUNDRED
    trades: list[Trade] = []
    curve: list[tuple[date, Decimal]] = []
    exposure: list[Decimal] = []
    last_day = market.calendar[-1] if market.calendar else None

    def close_position(ticker: str, day: date, price: Decimal, reason: str) -> None:
        nonlocal cash, fees
        pos = positions.pop(ticker)
        proceeds = pos.shares * price * (1 - rate)
        fees += pos.shares * price * rate
        cash += proceeds
        trades.append(
            Trade(
                ticker=ticker,
                signal_date=pos.signal_date,
                entry_date=pos.entry_date,
                entry_price=_q(pos.entry_price, _MONEY),
                exit_date=day,
                exit_price=_q(price, _MONEY),
                return_pct=_q((proceeds / pos.spent - 1) * _HUNDRED),
                hold_days=(day - pos.entry_date).days,
                reason=reason,
            )
        )

    for day in market.calendar:
        # 1. Orders at today's open: sells first, then buys.
        for ticker in list(pending_sells):
            i = market.index[ticker].get(day)
            if i is not None:
                close_position(ticker, day, market.bars[ticker][i].open, pending_sells.pop(ticker))
        for ticker, signal_day, amount, support in pending_buys:
            i = market.index[ticker].get(day)
            if i is None or ticker in positions or len(positions) >= config.slots:
                continue
            spend = min(amount, cash)
            if spend <= 0:
                continue
            price = market.bars[ticker][i].open
            fees += spend * rate
            cash -= spend
            positions[ticker] = _Position(
                shares=spend * (1 - rate) / price,
                spent=spend,
                signal_date=signal_day,
                entry_date=day,
                entry_price=price,
                last_close=price,
                support=support,
                peak=price,
            )
        pending_buys = []

        # 2. Close: mark to market and check exits.
        for ticker in list(positions):
            pos = positions[ticker]
            i = market.index[ticker].get(day)
            if i is None:
                continue
            pos.last_close = market.bars[ticker][i].close
            pos.peak = max(pos.peak, pos.last_close)
            if i == len(market.bars[ticker]) - 1 and day != last_day:
                pending_sells.pop(ticker, None)
                close_position(ticker, day, pos.last_close, "data_end")
            elif ticker in pending_sells:
                continue
            elif config.exit_rule in ("atr_stop", "atr_trend"):
                trend = config.exit_rule == "atr_trend"
                if trend and pos.last_close >= pos.entry_price * arm:
                    pos.armed = True
                expired = (
                    config.max_hold_days is not None
                    and (day - pos.entry_date).days >= config.max_hold_days
                )
                average = market.sma(ticker, i, 50) if expired or pos.armed else None
                extend = pos.last_close > pos.entry_price and (
                    average is not None and pos.last_close >= average
                )
                if expired and not extend:
                    pending_sells[ticker] = "max_hold"
                elif pos.armed:
                    if average is not None and pos.last_close < average:
                        pending_sells[ticker] = "trend_break"
                elif pos.support is not None and pos.last_close < pos.support:
                    pending_sells[ticker] = "support_break"
            elif (
                config.max_hold_days is not None
                and (day - pos.entry_date).days >= config.max_hold_days
            ):
                pending_sells[ticker] = "max_hold"
            elif config.exit_rule == "sell_review":
                score = market.sell_score(ticker, i)
                if score is not None and score >= SELL_REVIEW_AT:
                    pending_sells[ticker] = "sell_review"
            elif config.exit_rule == "support_break":
                if pos.support is not None and pos.last_close < pos.support:
                    pending_sells[ticker] = "support_break"
            elif config.exit_rule == "support_sma50":
                if not pos.armed and pos.last_close >= pos.entry_price * arm:
                    pos.armed = True
                if pos.armed:
                    average = market.sma(ticker, i, 50)
                    if average is not None and pos.last_close < average:
                        pending_sells[ticker] = "trend_break"
                elif pos.support is not None and pos.last_close < pos.support:
                    pending_sells[ticker] = "support_break"
            elif config.exit_rule == "trailing" and pos.last_close <= pos.peak * keep:
                pending_sells[ticker] = "trailing"
            elif config.exit_rule in ("spike", "overheat"):
                if pos.support is not None and pos.last_close < pos.support:
                    pending_sells[ticker] = "support_break"
                elif pos.last_close > pos.entry_price:
                    if config.exit_rule == "spike":
                        n = config.spike_days
                        if i >= n:
                            base = market.bars[ticker][i - n].close
                            if base > 0 and (pos.last_close / base - 1) * _HUNDRED >= (
                                config.spike_pct
                            ):
                                pending_sells[ticker] = "spike"
                    else:
                        average = market.sma(ticker, i, 20)
                        atr = market.atr14(ticker, i)
                        if average is not None and atr:
                            if (pos.last_close - average) / atr >= config.overheat_k:
                                pending_sells[ticker] = "overheat"
        invested = sum((p.shares * p.last_close for p in positions.values()), Decimal(0))
        equity = cash + invested
        curve.append((day, equity))
        exposure.append(invested / equity if equity else Decimal(0))

        # 3. Weekly signals -> buy orders for the next open.
        signals = market.signals.get(day)
        if not signals or day == last_day:
            continue
        if config.market_filter and market.spy_below.get(day, False):
            continue
        if config.entry_rule != "original":
            signals = [
                Signal(s.ticker, s.near_score, True, s.support)
                for s in signals
                if s.near_score is not None and (config.entry_rule == "near" or s.above_sma200)
            ]
        rule = sorted(
            (s for s in signals if s.candidate and s.ticker not in positions),
            key=lambda s: (-s.buy_score, s.ticker),
        )
        if config.picker == "random":
            pool = sorted((s for s in signals if s.ticker not in positions), key=lambda s: s.ticker)
            picks = rng.sample(pool, min(len(rule), len(pool)))
        else:
            picks = rule
        free = config.slots - (len(positions) - len(pending_sells))
        slot_amount = equity / config.slots
        for signal in picks:
            if len(pending_buys) >= free:
                break
            stop = signal.support
            if config.exit_rule in ("atr_stop", "atr_trend"):
                atr = market.atr14(signal.ticker, market.index[signal.ticker][day])
                if stop is None or atr is None:
                    continue
                stop -= Decimal(str(config.atr_multiple)) * atr
            pending_buys.append((signal.ticker, day, slot_amount, stop))

    if last_day is not None:
        for ticker in list(positions):
            close_position(ticker, last_day, positions[ticker].last_close, "open_at_end")
        # Match final equity after liquidation costs without adding a trading day.
        curve[-1] = (last_day, cash)
    if trace is not None:
        trace.update(curve=curve, exposure=exposure, fees=fees)
    return _result(market, config, cash, curve, exposure, trades)


def _period(
    curve: Sequence[tuple[date, Decimal]], spy: Mapping[date, Decimal], start: date, end: date
) -> PeriodStats | None:
    """Stats from the close before `start` (or the first close) to the last close <= end."""
    inside = [k for k, (d, _) in enumerate(curve) if start <= d <= end]
    if len(inside) < 2:
        return None
    first = max(inside[0] - 1, 0)
    points = curve[first : inside[-1] + 1]
    values = [float(v) for _, v in points]
    spy_values = [float(spy[d]) for d, _ in points]
    days = (points[-1][0] - points[0][0]).days or 1

    def stats(series: list[float]) -> tuple[float, float, float, float, float | None]:
        total = series[-1] / series[0] - 1
        cagr = (series[-1] / series[0]) ** (365.25 / days) - 1
        rets = [b / a - 1 for a, b in zip(series, series[1:], strict=False)]
        vol = pstdev(rets) * math.sqrt(TRADING_DAYS) if len(rets) > 1 else 0.0
        sharpe = mean(rets) * TRADING_DAYS / vol if vol else None
        peak, worst = series[0], 0.0
        for v in series:
            peak = max(peak, v)
            worst = min(worst, v / peak - 1)
        return total, cagr, vol, worst, sharpe

    total, cagr, vol, worst, sharpe = stats(values)
    s_total, s_cagr, _, s_worst, _ = stats(spy_values)
    return PeriodStats(
        start=points[0][0],
        end=points[-1][0],
        total_return_pct=_f(total * 100),
        cagr_pct=_f(cagr * 100),
        volatility_pct=_f(vol * 100),
        sharpe=None if sharpe is None else _f(sharpe),
        max_drawdown_pct=_f(worst * 100),
        spy_total_return_pct=_f(s_total * 100),
        spy_cagr_pct=_f(s_cagr * 100),
        spy_max_drawdown_pct=_f(s_worst * 100),
    )


PERIOD_SPLIT = date(2021, 1, 1)


def _result(market, config, cash, curve, exposure, trades) -> SimResult:
    whole = _period(curve, market.spy_close, curve[0][0], curve[-1][0])
    periods = [
        p
        for p in (
            _period(curve, market.spy_close, curve[0][0], date(PERIOD_SPLIT.year - 1, 12, 31)),
            _period(curve, market.spy_close, PERIOD_SPLIT, curve[-1][0]),
        )
        if p is not None
    ]
    yearly = {}
    for year in sorted({d.year for d, _ in curve}):
        p = _period(curve, market.spy_close, date(year, 1, 1), date(year, 12, 31))
        if p is not None:
            yearly[year] = (p.total_return_pct, p.spy_total_return_pct)
    returns = [t.return_pct for t in trades]
    wins = [r for r in returns if r > 0]
    losses = [r for r in returns if r <= 0]
    exits: dict[str, int] = {}
    for t in trades:
        exits[t.reason] = exits.get(t.reason, 0) + 1

    def avg(values) -> Decimal | None:
        return _q(sum(values, Decimal(0)) / len(values)) if values else None

    stats = TradeStats(
        trades=len(trades),
        win_rate_pct=_q(Decimal(len(wins)) / len(returns) * _HUNDRED) if returns else None,
        avg_win_pct=avg(wins),
        avg_loss_pct=avg(losses),
        expectancy_pct=avg(returns),
        avg_hold_days=avg([Decimal(t.hold_days) for t in trades]),
        exits=exits,
    )
    return SimResult(
        config=config,
        weights=market.weights.as_dict(),
        final_equity=_q(cash, _MONEY),
        exposure_pct=_q(sum(exposure, Decimal(0)) / len(exposure) * _HUNDRED),
        whole=whole,
        periods=periods,
        yearly=yearly,
        trade_stats=stats,
        trades=trades,
    )
