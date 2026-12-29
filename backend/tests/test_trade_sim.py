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


def test_final_liquidation_cost_in_portfolio_returns() -> None:
    m = market({"AAA": flat("AAA", 5)}, 5, {0: [Signal("AAA", D("80"), True)]})
    r = simulate(m, cfg(slots=1, cost_pct=D("0.1")))
    assert r.final_equity == D("99800.10")
    assert r.whole.total_return_pct == D("-0.20")
    assert r.yearly[2024][0] == D("-0.20")
    assert r.periods[-1].total_return_pct == D("-0.20")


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
    (t,) = simulate(m, cfg(exit_rule="sell_review")).trades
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


def test_support_break_exits_next_open() -> None:
    prices = [("100", "100"), ("100", "100"), ("100", "94"), ("93", "93"), ("93", "93")]
    sigs = {0: [Signal("AAA", D("80"), True, D("95"))]}
    m = market({"AAA": bars("AAA", prices)}, 5, sigs, lambda t, i: D("99"))  # sell score ignored
    (t,) = simulate(m, cfg(exit_rule="support_break")).trades
    assert t.reason == "support_break" and t.exit_date == days(5)[3] and t.exit_price == D("93.00")


def test_support_break_without_support_holds() -> None:
    m = market({"AAA": flat("AAA", 5)}, 5, {0: [Signal("AAA", D("80"), True, None)]})
    (t,) = simulate(m, cfg(exit_rule="support_break")).trades
    assert t.reason == "open_at_end"


def test_trailing_exits_after_falling_from_peak() -> None:
    prices = [("100", "100"), ("100", "120"), ("120", "110"), ("110", "102"), ("101", "101")]
    m = market({"AAA": bars("AAA", prices)}, 6, {0: [Signal("AAA", D("80"), True)]})
    (t,) = simulate(m, cfg(exit_rule="trailing")).trades
    # peak close 120; 102 = 120 x 0.85 -> sell next open at 101
    assert t.reason == "trailing" and t.exit_date == days(6)[4] and t.exit_price == D("101.00")


def test_hold_rule_only_uses_max_hold() -> None:
    m = market(
        {"AAA": flat("AAA", 12)}, 12, {0: [Signal("AAA", D("80"), True)]}, lambda t, i: D("99")
    )
    (t,) = simulate(m, cfg(exit_rule="hold", max_hold_days=7)).trades
    assert t.reason == "max_hold"


def test_no_cap_keeps_holding() -> None:
    m = market({"AAA": flat("AAA", 12)}, 12, {0: [Signal("AAA", D("80"), True)]})
    (t,) = simulate(m, cfg(exit_rule="hold", max_hold_days=None)).trades
    assert t.reason == "open_at_end"


def test_support_sma50_uses_support_before_arming() -> None:
    prices = [("100", "100"), ("100", "100"), ("100", "94"), ("93", "93"), ("93", "93")]
    m = market({"AAA": bars("AAA", prices)}, 5, {0: [Signal("AAA", D("80"), True, D("95"))]})
    m.sma = lambda t, i, w: D("200")  # would sell at once if it were used
    (t,) = simulate(m, cfg(exit_rule="support_sma50")).trades
    assert t.reason == "support_break" and t.exit_date == days(5)[3]


def test_support_sma50_switches_to_trend_after_gain() -> None:
    prices = [("100", "100"), ("100", "111"), ("111", "104"), ("103", "103"), ("103", "103")]
    m = market({"AAA": bars("AAA", prices)}, 5, {0: [Signal("AAA", D("80"), True, D("90"))]})
    m.sma = lambda t, i, w: D("105")
    (t,) = simulate(m, cfg(exit_rule="support_sma50")).trades
    # armed at 111 (>= 110); 104 < SMA50 105 -> sell next open; support 90 never hit
    assert t.reason == "trend_break" and t.exit_date == days(5)[3] and t.exit_price == D("103.00")


def test_spike_exits_after_fast_gain_above_entry() -> None:
    prices = [("100", "100"), ("100", "100"), ("105", "105"), ("105", "112"), ("113", "113")]
    m = market({"AAA": bars("AAA", prices)}, 6, {0: [Signal("AAA", D("80"), True)]})
    (t,) = simulate(m, cfg(exit_rule="spike", spike_days=2, spike_pct=D(10))).trades
    # 112 / 100 (2 bars back) = +12% >= 10%, above entry 100 -> sell next open at 113
    assert t.reason == "spike" and t.exit_date == days(6)[4] and t.exit_price == D("113.00")


def test_spike_below_entry_holds() -> None:
    prices = [("120", "120"), ("120", "120"), ("100", "90"), ("92", "92"), ("101", "101")]
    m = market({"AAA": bars("AAA", prices)}, 5, {0: [Signal("AAA", D("80"), True)]})
    (t,) = simulate(m, cfg(exit_rule="spike", spike_days=2, spike_pct=D(10))).trades
    # 101 / 90 = +12% but still below the 120 entry: a rebound, not a spike
    assert t.reason == "open_at_end"


def test_overheat_exits_when_far_above_sma20() -> None:
    prices = [("100", "100"), ("100", "100"), ("100", "110"), ("111", "111"), ("111", "111")]
    m = market({"AAA": bars("AAA", prices)}, 5, {0: [Signal("AAA", D("80"), True)]})
    m.sma = lambda t, i, w: D("100")
    m.atr14 = lambda t, i: D("4")
    (t,) = simulate(m, cfg(exit_rule="overheat")).trades
    # (110 - 100) / 4 = 2.5 >= k 2.5 -> sell next open at 111
    assert t.reason == "overheat" and t.exit_date == days(5)[3] and t.exit_price == D("111.00")


def test_overheat_skips_zero_atr() -> None:
    prices = [("100", "100"), ("100", "100"), ("100", "110"), ("111", "111"), ("111", "111")]
    m = market({"AAA": bars("AAA", prices)}, 5, {0: [Signal("AAA", D("80"), True)]})
    m.sma = lambda t, i, w: D("100")
    m.atr14 = lambda t, i: D("0")
    (t,) = simulate(m, cfg(exit_rule="overheat")).trades
    assert t.reason == "open_at_end"


@pytest.mark.parametrize("rule", ["spike", "overheat"])
def test_spike_and_overheat_keep_the_support_stop(rule: str) -> None:
    prices = [("100", "100"), ("100", "100"), ("100", "94"), ("93", "93"), ("93", "93")]
    m = market({"AAA": bars("AAA", prices)}, 5, {0: [Signal("AAA", D("80"), True, D("95"))]})
    m.sma = lambda t, i, w: D("1")  # would look overheated if the support stop came second
    m.atr14 = lambda t, i: D("1")
    (t,) = simulate(m, cfg(exit_rule=rule, spike_days=1, spike_pct=D(-50))).trades
    assert t.reason == "support_break" and t.exit_date == days(5)[3]


def test_atr14_is_the_mean_true_range() -> None:
    data = {"AAA": bars("AAA", [("100", "102")] * 16)}
    m = Market(data, flat("SPY", 16), W)
    # each bar: high 102, low 100, previous close 102 -> true range 2
    assert m.atr14("AAA", 13) is None
    assert m.atr14("AAA", 14) == D(2)


def test_spike_and_overheat_defaults() -> None:
    c = SimConfig()
    assert (c.exit_rule, c.spike_days, c.spike_pct, c.overheat_k) == (
        "support_break",
        20,
        D(15),
        D("2.5"),
    )


@pytest.mark.parametrize("multiple,exit_index", [(1, 3), (1.5, 4), (2, 5)])
def test_atr_stop_uses_signal_day_range(multiple, exit_index):
    prices = [("100", str(x)) for x in (100, 100, 95, 94, 93, 92, 91)]
    m = market({"A": bars("A", prices)}, 7, {0: [Signal("A", D(80), True, D(98))]})
    m.atr14 = lambda t, i: D(2) if i == 0 else D(10)
    (trade,) = simulate(m, cfg(exit_rule="atr_stop", atr_multiple=multiple)).trades
    assert trade.reason == "support_break" and trade.exit_date == days(7)[exit_index]


def test_atr_trend_extends_profitable_trade_then_exits():
    prices = [("100", str(x)) for x in (100, 110, 108, 104, 103, 102)]
    m = market({"A": bars("A", prices)}, 6, {0: [Signal("A", D(80), True, D(98))]})
    m.atr14 = lambda t, i: D(2)
    m.sma = lambda t, i, w: D(105)
    (trade,) = simulate(m, cfg(exit_rule="atr_trend", max_hold_days=1)).trades
    assert trade.exit_date == days(6)[4]
    (trade,) = simulate(m, cfg(exit_rule="atr_trend")).trades
    assert trade.reason == "trend_break" and trade.exit_date == days(6)[4]


def test_pullback_requires_uptrend_even_when_other_candidate_is_closer():
    signals = [
        Signal("A", D(60), False, D(99), D(99), False),
        Signal("B", D(50), False, D(98), D(98), True),
    ]
    m = market({t: flat(t, 5) for t in "AB"}, 5, {0: signals})
    assert simulate(m, cfg(entry_rule="near", slots=1)).trades[0].ticker == "A"
    assert simulate(m, cfg(entry_rule="pullback", slots=1)).trades[0].ticker == "B"
