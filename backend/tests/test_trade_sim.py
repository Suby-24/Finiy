"""Trade simulation on synthetic bars (no network, not real prices)."""

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.schemas.chart import DailyBar
from app.schemas.signal import SignalWeights
from app.schemas.trade_sim import SimConfig
from app.services.trade_sim import Market, Signal, simulate
from tests.test_signal_score import make_bars, wave

W = SignalWeights(A1=0, A3=0, B1=0, B2=30, C1=70)
START = date(2024, 1, 1)  # Monday


def days(n: int) -> list[date]:
    out, d = [], START
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def bars(ticker: str, prices: list[tuple[str, str]], first: int = 0) -> list[DailyBar]:
    """(open, close) per weekday starting at weekday index `first`."""
    out = []
    for d, (o, c) in zip(days(first + len(prices))[first:], prices, strict=True):
        o, c = D(o), D(c)
        out.append(
            DailyBar(
                ticker=ticker,
                bar_date=d,
                open=o,
                high=max(o, c),
                low=min(o, c),
                close=c,
                volume=D(1000),
            )
        )
    return out


def flat(ticker: str, n: int, price: str = "100", first: int = 0) -> list[DailyBar]:
    return bars(ticker, [(price, price)] * n, first)


def market(data: dict[str, list[DailyBar]], n: int, signals: dict[int, list[Signal]], sell=None):
    m = Market(data, flat("SPY", n), W)  # short bars: no scored signals of its own
    d = days(n)
    m.signals = {d[k]: v for k, v in signals.items()}
    m.calendar = d
    m.spy_below = {}
    if sell is not None:
        m.sell_score = sell
    else:
        m.sell_score = lambda ticker, i: None
    return m


def cfg(**kw) -> SimConfig:
    return SimConfig(**{"cost_pct": D(0), "slots": 2, **kw})


def test_buys_at_next_open_with_a_slot_of_equity() -> None:
    data = {"AAA": bars("AAA", [("100", "100"), ("110", "120"), ("120", "120"), ("120", "120")])}
    m = market(data, 4, {0: [Signal("AAA", D("80"), True)]})
    r = simulate(m, cfg())
    (t,) = r.trades
    assert t.entry_date == days(4)[1] and t.entry_price == D("110.00")
    assert t.reason == "open_at_end" and t.exit_price == D("120.00")
    # half the equity (2 slots) bought at 110, now 120
    assert r.final_equity == D("104545.45")
    assert t.return_pct == D("9.09")


def test_costs_on_both_sides() -> None:
    m = market({"AAA": flat("AAA", 4)}, 4, {0: [Signal("AAA", D("80"), True)]})
    r = simulate(m, cfg(cost_pct=D("0.1")))
    assert r.trades[0].return_pct == D("-0.20")  # 0.999 * 0.999 - 1
    assert r.final_equity == D("99900.05")


def test_slots_rank_by_score_then_ticker_and_skip_non_candidates() -> None:
    data = {t: flat(t, 4) for t in ("AAA", "BBB", "CCC", "DDD")}
    sigs = [
        Signal("DDD", D("95"), False),  # not a candidate
        Signal("CCC", D("75"), True),
        Signal("BBB", D("90"), True),
        Signal("AAA", D("90"), True),
    ]
    r = simulate(market(data, 4, {0: sigs}), cfg())
    assert sorted(t.ticker for t in r.trades) == ["AAA", "BBB"]


def test_sell_review_exits_next_open() -> None:
    prices = [("100", "100"), ("100", "100"), ("100", "130"), ("125", "125"), ("125", "125")]
    sell = lambda ticker, i: D("80") if i == 2 else D("10")  # noqa: E731
    m = market({"AAA": bars("AAA", prices)}, 5, {0: [Signal("AAA", D("80"), True)]}, sell)
    (t,) = simulate(m, cfg()).trades
    assert t.reason == "sell_review" and t.exit_date == days(5)[3] and t.exit_price == D("125.00")
    assert t.return_pct == D("25.00") and t.hold_days == 2


def test_max_hold_exits_after_calendar_days() -> None:
    m = market({"AAA": flat("AAA", 12)}, 12, {0: [Signal("AAA", D("80"), True)]})
    (t,) = simulate(m, cfg(max_hold_days=7)).trades
    # entry Tue Jan 2; Tue Jan 9 is 7 days later -> sell Wed Jan 10 open
    assert t.reason == "max_hold" and t.exit_date == date(2024, 1, 10)


def test_ticker_whose_bars_end_is_sold_at_last_close() -> None:
    data = {"AAA": bars("AAA", [("100", "100"), ("100", "100"), ("100", "90")])}
    m = market(data, 6, {0: [Signal("AAA", D("80"), True)]})
    (t,) = simulate(m, cfg()).trades
    assert t.reason == "data_end" and t.exit_date == days(6)[2] and t.exit_price == D("90.00")


def test_market_filter_blocks_new_buys() -> None:
    m = market({"AAA": flat("AAA", 4)}, 4, {0: [Signal("AAA", D("80"), True)]})
    m.spy_below = {days(4)[0]: True}
    assert simulate(m, cfg(market_filter=True)).trades == []
    assert len(simulate(m, cfg(market_filter=False)).trades) == 1


def test_random_picker_buys_as_many_as_the_rule_and_is_seeded() -> None:
    data = {t: flat(t, 4) for t in ("AAA", "BBB", "CCC", "DDD", "EEE")}
    sigs = [Signal(t, D("10"), False) for t in ("AAA", "BBB", "CCC", "DDD")]
    sigs.append(Signal("EEE", D("80"), True))  # one rule candidate
    m = market(data, 4, {0: sigs})
    one = simulate(m, cfg(picker="random", seed=3)).trades
    two = simulate(m, cfg(picker="random", seed=3)).trades
    assert len(one) == 1 and [t.ticker for t in one] == [t.ticker for t in two]


def test_flat_market_stats() -> None:
    m = market({"AAA": flat("AAA", 10)}, 10, {0: [Signal("AAA", D("80"), True)]})
    r = simulate(m, cfg())
    assert r.whole.total_return_pct == D("0.00") and r.whole.max_drawdown_pct == D("0.00")
    assert r.whole.sharpe is None and r.trade_stats.trades == 1
    assert r.trade_stats.win_rate_pct == D("0.00") and r.exposure_pct > 0


def test_real_scoring_builds_signals() -> None:
    data = {"AAA": make_bars("AAA", wave(320))}
    m = Market(data, make_bars("SPY", wave(320)), W)
    assert m.signals and m.calendar[0] == min(m.signals)
    r = simulate(m, SimConfig())
    assert r.whole.start == m.calendar[0]


def test_too_few_days_raises() -> None:
    m = market({"AAA": flat("AAA", 1)}, 1, {})
    with pytest.raises(ValueError):
        simulate(m, cfg())
