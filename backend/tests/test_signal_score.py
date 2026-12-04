"""Buy/sell rule scores on synthetic bars (no network, not real prices)."""

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.schemas.chart import DailyBar
from app.services.signal_score import _buy_verdict, scale, score_signal

START = date(2024, 1, 1)  # a Monday


def make_bars(ticker: str, closes, volumes=None, spread=D(1)) -> list[DailyBar]:
    """Weekday bars; high/low = close +/- spread."""
    bars, day = [], START
    for i, close in enumerate(closes):
        while day.weekday() >= 5:
            day += timedelta(days=1)
        close = D(close)
        bars.append(
            DailyBar(
                ticker=ticker,
                bar_date=day,
                open=close,
                high=close + spread,
                low=close - spread,
                close=close,
                volume=D(1000 if volumes is None else volumes[i]),
            )
        )
        day += timedelta(days=1)
    return bars


def wave(count: int) -> list[int]:
    """Triangle wave, period 40: 110 at phase 0, 90 at phase 20."""
    return [90 + abs(i % 40 - 20) for i in range(count)]


def by_key(result):
    return {v.key: v for v in result.variables}


@pytest.mark.parametrize(
    ("key", "raw", "expected"),
    [
        ("A1", D(0), D("100.0")),
        ("A1", D(100), D("0.0")),
        ("A1", D(25), D("75.0")),
        ("A3", D(-20), D("100.0")),
        ("A3", D(20), D("0.0")),
        ("A3", D(-35), D("100.0")),
        ("A3", D(35), D("0.0")),
        ("A3", D(0), D("50.0")),
        ("B1", D(-15), D("75.0")),
        ("B2", D("0.5"), D("100.0")),
        ("B2", D("1.0"), D("50.0")),
        ("B2", D("1.5"), D("0.0")),
        ("C1", D(0), D("100.0")),
        ("C1", D("2.5"), D("75.0")),
        ("C1", D(12), D("0.0")),
        ("A3", D("-0.02"), D("50.1")),  # 50.05 rounds half up
    ],
)
def test_scale_ends_clamp_and_rounding(key, raw, expected) -> None:
    assert scale(key, raw) == expected


@pytest.mark.parametrize(
    ("total", "new_low", "verdict"),
    [
        (D("70.0"), False, "buy_candidate"),
        (D("69.9"), False, "watch"),
        (D("50.0"), False, "watch"),
        (D("49.9"), False, "none"),
        (D("85.0"), True, "watch"),  # E1 lowers buy_candidate one step
        (D("60.0"), True, "watch"),  # watch stays watch
        (D("40.0"), True, "none"),
    ],
)
def test_buy_verdict_thresholds_and_new_low(total, new_low, verdict) -> None:
    assert _buy_verdict(total, new_low) == verdict


def test_wave_scores_match_hand_calculation() -> None:
    closes = wave(306)  # last close 95 on the way up
    bars, spy = make_bars("XYZ", closes), make_bars("SPY", closes)
    result = score_signal(bars, spy, bars[-1].bar_date)
    v = by_key(result)
    assert result.close == D(95)
    # 52-week range 89..111 -> (95 - 89) / 22 = 27.27%
    assert (v["A1"].raw, v["A1"].score) == (D("27.27"), D("72.7"))
    # SMA200 over five full periods = 100 -> -5%
    assert (v["A3"].raw, v["A3"].score) == (D("-5.00"), D("62.5"))
    # Same series as SPY -> 0%p
    assert (v["B1"].raw, v["B1"].score) == (D("0.00"), D("50.0"))
    assert (v["B2"].raw, v["B2"].score) == (D("1.0000"), D("50.0"))
    # Swing lows at 89 every 40 bars -> support 89, (95 - 89) / 95 = 6.32%
    assert result.support_price == D("89.00")
    assert (v["C1"].raw, v["C1"].score) == (D("6.32"), D("36.8"))
    # (72.7*25 + 62.5*25 + 50*25 + 50*10 + 36.8*15) / 100 = 56.82
    assert result.buy_score == D("56.8") and result.buy_verdict == "watch"
    assert result.new_low is True
    # ((100 - 72.7) + (100 - 62.5)) / 2 = 32.4
    assert result.sell_score == D("32.4") and result.sell_verdict == "none"
    assert result.benchmark_as_of == bars[-1].bar_date
    assert [v.weight for v in result.variables] == [25, 25, 25, 10, 15]
    assert result.warnings == []


def test_at_52_week_high_sell_review() -> None:
    closes = list(range(100, 400))  # steady rise, close at the high
    bars = make_bars("XYZ", closes)
    result = score_signal(bars, make_bars("SPY", [100] * 300), bars[-1].bar_date)
    v = by_key(result)
    assert v["A1"].score == D("0.4")  # close 399, 252-bar range 147..400 -> 99.60%
    assert v["A3"].score == D("0.0")
    assert result.sell_score == D("99.8") and result.sell_verdict == "sell_review"
    assert result.new_low is False


def test_no_support_below_scores_zero_and_still_totals() -> None:
    bars = make_bars("XYZ", list(range(400, 100, -1)))  # steady fall: no swing lows
    result = score_signal(bars, make_bars("SPY", [100] * 300), bars[-1].bar_date)
    c1 = by_key(result)["C1"]
    assert (c1.raw, c1.score, c1.reason) == (None, D("0.0"), "no_support")
    assert result.support_price is None
    assert result.buy_score is not None


def test_short_history_has_no_total_or_verdict() -> None:
    bars = make_bars("XYZ", wave(150))
    result = score_signal(bars, make_bars("SPY", wave(150)), bars[-1].bar_date)
    v = by_key(result)
    assert all(v[k].reason == "short_history" for k in ("A1", "A3", "B1", "B2", "C1"))
    assert result.buy_score is None and result.buy_verdict is None
    assert result.sell_score is None and result.new_low is None


@pytest.mark.parametrize(
    ("spy", "reason"),
    [
        ([], "no_benchmark"),
        (make_bars("SPY", wave(305)), "benchmark_not_aligned"),  # SPY one bar behind
        (make_bars("SPY", wave(306))[-100:], "benchmark_short_history"),
    ],
)
def test_benchmark_problems_block_the_total(spy, reason) -> None:
    bars = make_bars("XYZ", wave(306))
    result = score_signal(bars, spy, bars[-1].bar_date)
    assert by_key(result)["B1"].reason == reason
    assert result.buy_score is None and result.buy_verdict is None
    assert result.sell_score == D("32.4")  # sell uses A1/A3 only


def test_flat_range_and_zero_volume() -> None:
    bars = make_bars("XYZ", [100] * 300, volumes=[0] * 300, spread=D(0))
    result = score_signal(bars, make_bars("SPY", [100] * 300), bars[-1].bar_date)
    v = by_key(result)
    assert v["A1"].reason == "flat_range" and v["B2"].reason == "zero_volume"
    assert result.buy_score is None and result.sell_score is None


def test_recent_volume_drop_raises_b2() -> None:
    volumes = [1000] * 280 + [500] * 20
    bars = make_bars("XYZ", wave(300), volumes=volumes)
    b2 = by_key(score_signal(bars, make_bars("SPY", wave(300)), bars[-1].bar_date))["B2"]
    # 500 / ((232 * 1000 + 20 * 500) / 252)
    assert b2.raw == D("0.5207") and b2.score == D("97.9")


def test_stale_bars_warning() -> None:
    bars = make_bars("XYZ", wave(306))
    result = score_signal(bars, bars, bars[-1].bar_date + timedelta(days=8))
    assert result.warnings == ["stale_bars"]


def test_only_bars_up_to_the_last_are_used() -> None:
    bars = make_bars("XYZ", wave(320))
    spy = make_bars("SPY", wave(320))
    cut = score_signal(bars[:306], spy[:306], bars[305].bar_date)
    assert cut.as_of == bars[305].bar_date and cut.buy_score == D("56.8")
