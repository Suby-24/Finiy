from decimal import Decimal as D

import pytest

from app.services.technical import diagnostics, filters, structure
from tests.test_signal_score import make_bars, wave


def test_ratio_uses_swing_resistance_and_signal_atr():
    a = make_bars("A", wave(306))
    d = diagnostics(a, {}, D(89))
    assert d["atr"] == 2 and d["stop"] == 87
    assert d["resistance"] == 111
    assert d["ratio"] == (111 - a[-1].close) / (a[-1].close - 87)
    assert d["relative"] is None


def test_relative_uses_exact_endpoints_and_breakout():
    a = make_bars("A", [100] * 63 + [110])
    spy = {a[0].bar_date: D(100), a[-1].bar_date: D(103)}
    d = diagnostics(a, spy, None)
    assert d["relative"] == 7 and d["breakout"]
    assert d["ratio"] is None
    del spy[a[0].bar_date]
    assert diagnostics(a, spy, None)["relative"] is None


@pytest.mark.parametrize("sign,expected", [(1, "up"), (-1, "down"), (0, "mixed")])
def test_swing_structure(sign, expected):
    prices = [D(x) + D(sign * i) / 10 for i, x in enumerate(wave(110))]
    assert structure(make_bars("A", prices)) == expected


def test_thresholds():
    d = dict(ratio=2, breakout=True, trend="up", relative=0)
    f = filters(d, {"scores": {"strength": 60}})
    assert f["core"] and not f["full"] and not f["rs"]
    d["relative"] = 1
    assert filters(d, {"scores": {"strength": 60}})["full"]
    assert not filters(d, None)["core"]


def test_single_bar():
    d = diagnostics(make_bars("A", [100]), {}, None)
    assert all(v is None for v in d.values())
    assert [k for k, v in filters(d, None).items() if v] == ["base"]


def test_constant_exposure_spy():
    from datetime import date
    from types import SimpleNamespace

    from app.compare_technical import matched_spy

    dates = [date(2020, 1, 1), date(2021, 1, 1), date(2024, 1, 1)]
    market = SimpleNamespace(
        calendar=dates, spy_close=dict(zip(dates, [100, 80, 100], strict=True))
    )
    assert matched_spy(market, 0) == (0, 0)
    assert matched_spy(market, 100) == (0, -20)
    assert matched_spy(market, 50) == (0.31, -10)
