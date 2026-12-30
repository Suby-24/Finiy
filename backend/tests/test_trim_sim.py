"""Trimming comparison on synthetic prices. Expected values are worked out by hand."""

from datetime import date, timedelta

import pytest

from app import compare_trim as ct
from app.services import trim_sim as ts

DAY0 = date(2020, 1, 1)


def window(*series, days=None, spy=None, ends=None):
    """Open equals the previous close, so an order from day d fills at that day's close."""
    n = len(series[0])
    days = days or [DAY0 + timedelta(days=i) for i in range(n)]
    stocks = [
        ts.Stock(f"S{k}", [c[0], *c[:-1]], list(c), (ends or {}).get(k))
        for k, c in enumerate(series)
    ]
    spy = spy or [100.0] * n
    return ts.Window(days, [spy[0], *spy[:-1]], spy, stocks)


def run(w, rule, **kw):
    return ts.simulate(w, rule, **({"cost": 0.0, "initial": 1000.0} | kw))


def test_hold_and_cost():
    w = window([10, 12, 15], [10, 10, 5])
    p = run(w, "hold")
    assert p.curve == pytest.approx([1000, 1100, 1000])
    assert p.trades == 0
    # 0.1% on the purchase and 0.1% on the closing sale.
    assert run(w, "hold", cost=0.001).curve[-1] == pytest.approx(1000 * 0.999**2)


def test_trim_sells_a_third_once_per_level():
    # +50% sells 1/3 at 15, staying above it sells nothing more, +100% sells 1/3 of the rest at 20.
    w = window([10, 15, 16, 15, 20, 20, 10, 10])
    p = run(w, "trim")
    assert p.trades == 2
    cash = 100 / 3 * 15 + 100 * 2 / 9 * 20
    assert p.curve[-1] == pytest.approx(cash + 100 * 4 / 9 * 10)


def test_trim_fills_next_open_not_the_signal_close():
    w = ts.Window(
        [DAY0 + timedelta(days=i) for i in range(3)],
        [1, 1, 1],
        [1, 1, 1],
        [ts.Stock("A", [10, 10, 12], [10, 15, 12])],
    )
    assert run(w, "trim").curve[-1] == pytest.approx(1200)


def test_trim_gap_over_two_levels():
    w = window([10, 21, 21, 21])
    p = run(w, "trim")
    assert p.trades == 1
    assert p.cash[2] == pytest.approx(5 / 9)


def test_proceeds_to_spy():
    w = window([10, 15, 15, 15], spy=[100.0, 100.0, 100.0, 200.0])
    p = run(w, "trim", to_spy=True)
    assert p.curve[-1] == pytest.approx(1000 + 1000)
    assert max(p.cash) == 0


def month_days():
    return [date(2020, 1, 30), date(2020, 1, 31), date(2020, 2, 3), date(2020, 2, 4)]


def test_cap_only_at_month_end():
    # Five stocks at 200. One triples: 600 of 1400, cut to 20% (280) at the month-end price.
    flat = [10, 10, 10, 10]
    w = window([10, 30, 30, 30], flat, flat, flat, flat, days=month_days())
    p = run(w, "cap")
    assert p.trades == 1
    assert p.cash[2] == pytest.approx(320 / 1400)
    same_month = [DAY0 + timedelta(days=i) for i in range(4)]
    assert run(window([10, 30, 30, 30], flat, days=same_month), "cap").trades == 0


def test_rebalance_returns_to_equal_weight():
    w = window([10, 20, 20, 10], [10, 10, 10, 10], days=month_days())
    p = run(w, "rebalance")
    # 1000 + 500 -> 750 each; the first then halves.
    assert p.trades == 2
    assert p.curve[-1] == pytest.approx(375 + 750)
    assert p.final_pnl[0] == pytest.approx(0.25)


def test_rebalance_inside_band_and_cash_never_negative():
    w = window([10, 10.5, 10.5, 10.5], [10, 10, 10, 10], days=month_days())
    assert run(w, "rebalance").trades == 0
    w = window([10, 20, 20, 10], [10, 10, 10, 10], days=month_days())
    assert min(run(w, "rebalance", cost=0.01).cash) >= -1e-12


def test_data_end_is_sold_at_last_close():
    w = window([10, 8, 8, 8], [10, 10, 10, 10], ends={0: 1})
    p = run(w, "hold")
    assert p.cash[2] == pytest.approx(400 / 900)
    assert p.curve[-1] == pytest.approx(900)


def test_stock_pnl_sums_to_portfolio():
    w = window([10, 15, 22, 9, 11], [10, 9, 8, 12, 16])
    for rule in ("hold", "trim"):
        p = run(w, rule, cost=0.001)
        assert sum(500 * (1 + x) for x in p.final_pnl) == pytest.approx(p.curve[-1])


def test_round_trip_and_watch():
    w = window([10, 15, 12, 10, 9])
    assert ts.round_trip(w.stocks[0]) == (1, 3)
    assert ts.round_trip(window([10, 14, 9]).stocks[0]) == (None, None)
    assert ts.round_trip(window([10, 15, 11]).stocks[0]) == (1, None)
    p = run(w, "trim", watch={3: [0]})
    assert p.watched[(0, 3)] == pytest.approx((500 + 2 / 3 * 1000) / 1000 - 1)


def test_scaled_hold_matches_cash_level():
    curve = [100_000.0, 150_000.0, 80_000.0]
    hold = ts.Path(curve, [0.0] * 3, 0, 0.0, [])
    mixed = ts.scaled_hold(hold, 0.3)
    f = (mixed[1] - mixed[0]) / 50_000
    assert sum((1 - f) * 100_000 / v for v in mixed) / 3 == pytest.approx(0.3)
    assert ts.scaled_hold(hold, 0.0) == curve


def test_drawdown_and_cagr():
    assert ts.max_drawdown([100_000, 120_000, 60_000, 90_000]) == pytest.approx(-50)
    assert ts.cagr([200_000], 1) == pytest.approx(100)


def test_align_fills_gaps_and_marks_only_real_endings():
    days = [DAY0 + timedelta(days=i) for i in range(4)]
    bars = {days[0]: (1.0, 2.0), days[2]: (3.0, 4.0)}
    s = ct.align("A", bars, days)
    assert (s.opens, s.closes, s.ends) == ([1.0, None, 3.0, None], [2.0, 2.0, 4.0, 4.0], 2)
    later = bars | {days[3] + timedelta(days=5): (1.0, 1.0)}
    assert ct.align("A", later, days).ends is None
