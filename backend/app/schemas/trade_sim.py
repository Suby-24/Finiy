"""Trade simulation of the 6e rules on past daily bars (docs/done/trade-sim-draft.md).

Rules applied to past prices, not investment advice. All real trades are manual.
"""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

ExitReason = Literal[
    "sell_review",
    "support_break",
    "trend_break",
    "trailing",
    "spike",
    "overheat",
    "max_hold",
    "data_end",
    "open_at_end",
]
ExitRule = Literal[
    "atr_stop",
    "atr_trend",
    "sell_review",
    "support_break",
    "support_sma50",
    "trailing",
    "spike",
    "overheat",
    "hold",
]
Picker = Literal["rule", "random"]


class SimConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    entry_rule: Literal["original", "near", "pullback"] = "original"
    atr_multiple: Literal[1, 1.5, 2] = 1.5
    picker: Picker = "rule"
    # sell_review: daily sell score 70+; support_break: close below the support seen at the
    # signal; support_sma50: support stop until a close >= entry x (1 + arm_pct%), then sell on
    # a close below SMA50; trailing: close <= peak close since entry x (1 - trailing_pct%);
    # spike: support stop, plus a close above entry with an N-day return >= spike_pct%;
    # overheat: support stop, plus a close above entry with (close - SMA20) / ATR14 >= k;
    # hold: max hold only.
    exit_rule: ExitRule = "support_break"  # user decision 2026-12-13 (was sell_review)
    trailing_pct: Decimal = Decimal(15)
    arm_pct: Decimal = Decimal(10)
    spike_days: int = 20  # trading days
    spike_pct: Decimal = Decimal(15)
    overheat_k: Decimal = Decimal("2.5")
    cost_pct: Decimal = Decimal("0.1")  # per side, % of the trade amount
    market_filter: bool = False  # no new buys while SPY close < SPY SMA200
    slots: int = 20
    max_hold_days: int | None = 182  # None: no cap
    initial: Decimal = Decimal(100000)
    seed: int = 0  # random picker only


class Trade(BaseModel):
    ticker: str
    signal_date: date
    entry_date: date
    entry_price: Decimal
    exit_date: date
    exit_price: Decimal
    return_pct: Decimal  # after costs
    hold_days: int
    reason: ExitReason


class PeriodStats(BaseModel):
    start: date
    end: date
    total_return_pct: Decimal
    cagr_pct: Decimal
    volatility_pct: Decimal
    sharpe: Decimal | None
    max_drawdown_pct: Decimal
    spy_total_return_pct: Decimal
    spy_cagr_pct: Decimal
    spy_max_drawdown_pct: Decimal


class TradeStats(BaseModel):
    trades: int
    win_rate_pct: Decimal | None
    avg_win_pct: Decimal | None
    avg_loss_pct: Decimal | None
    expectancy_pct: Decimal | None  # mean return per trade after costs
    avg_hold_days: Decimal | None
    exits: dict[str, int]


class SimResult(BaseModel):
    config: SimConfig
    weights: dict[str, int]
    final_equity: Decimal
    exposure_pct: Decimal  # average invested share of equity at the close
    whole: PeriodStats
    periods: list[PeriodStats]
    yearly: dict[int, tuple[Decimal, Decimal]]  # year -> (strategy %, SPY %)
    trade_stats: TradeStats
    trades: list[Trade]
