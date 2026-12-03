"""Chart indicators on synthetic bars (not real market data); expected values worked by hand."""

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.schemas.chart import DailyBar
from app.services.chart_indicators import (
    analyze,
    cluster_levels,
    months_back,
    period_returns,
    sma,
    swing_points,
    volume_by_bucket,
    volume_profile,
)


def bar(day: date, close, high=None, low=None, volume="100", ticker="TEST") -> DailyBar:
    close = D(str(close))
    high = D(str(high)) if high is not None else close
    low = D(str(low)) if low is not None else close
    return DailyBar(
        ticker=ticker,
        bar_date=day,
        open=close,
        high=high,
        low=low,
        close=close,
        volume=D(volume),
    )


def weekdays(start: date, count: int) -> list[date]:
    days, day = [], start
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def series(closes, start=date(2026, 1, 5)) -> list[DailyBar]:
    return [bar(d, c) for d, c in zip(weekdays(start, len(closes)), closes, strict=True)]


def test_months_back_clamps_to_month_end() -> None:
    assert months_back(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert months_back(date(2026, 1, 15), 1) == date(2025, 12, 15)
    assert months_back(date(2026, 12, 2), 12) == date(2025, 12, 2)


def test_period_returns_use_last_bar_on_or_before_calendar_target() -> None:
    # Mon 2026-03-02 .. ; last bar Mon 2026-04-06. 1w target Mon 03-30, 1m target 03-06 (Fri).
    bars = [bar(d, 100 + i) for i, d in enumerate(weekdays(date(2026, 3, 2), 26))]
    assert bars[-1].bar_date == date(2026, 4, 6)
    returns = period_returns(bars)
    week = returns["1w"]
    assert week.target_date == date(2026, 3, 30) and week.base_date == date(2026, 3, 30)
    assert week.base_close == D("120") and week.pct == D("4.17")  # 125/120-1 = 4.1666..%
    month = returns["1m"]
    assert month.target_date == date(2026, 3, 6) and month.base_date == date(2026, 3, 6)
    assert month.base_close == D("104") and month.pct == D("20.19")  # 125/104-1
    assert returns["3m"] is None and returns["1y"] is None


def test_period_return_target_on_holiday_uses_previous_trading_day() -> None:
    days = weekdays(date(2026, 3, 2), 11)  # Mon 03-02 .. Mon 03-16
    days.remove(date(2026, 3, 9))  # market holiday on Mon 03-09
    bars = [bar(d, 10 + i) for i, d in enumerate(days)]
    assert bars[-1].bar_date == date(2026, 3, 16) and bars[-1].close == D(19)
    week = period_returns(bars)["1w"]
    assert week.target_date == date(2026, 3, 9)
    assert week.base_date == date(2026, 3, 6) and week.base_close == D(14)
    assert week.pct == D("35.71")  # 19/14-1 = 35.714..%


def test_sma_and_insufficient_data() -> None:
    bars = series(range(1, 51))
    assert sma(bars, 50) == D("25.5")
    assert sma(bars, 200) is None
    assert sma(bars[:-1], 50) is None


def test_swing_points_ties_and_edges() -> None:
    highs = [1, 2, 3, 4, 5, 9, 5, 4, 9, 3, 2, 1, 1, 1, 1]
    bars = [
        bar(d, D(h) / 2, high=h, low=D(h) / 4)
        for d, h in zip(weekdays(date(2026, 1, 5), len(highs)), highs, strict=True)
    ]
    points = swing_points(bars)
    highs_found = [(p, d) for p, d in points if p == 9]
    # Two equal highs within 5 bars: only the earliest counts.
    assert highs_found == [(D(9), bars[5].bar_date)]
    # The first and last 5 bars are never judged.
    judged = {d for _, d in points}
    assert not judged & {b.bar_date for b in bars[:5] + bars[-5:]}


def test_cluster_tolerance_boundary_and_min_touches() -> None:
    d1, d2, d3, d4 = (date(2026, 1, i) for i in (5, 6, 7, 8))
    points = [(D("100"), d1), (D("102"), d3), (D("102.01"), d2), (D("50"), d4)]
    clusters = cluster_levels(points)
    assert len(clusters) == 1  # 102.01 starts its own single-touch cluster; 50 is alone
    only = clusters[0]
    assert (only.low, only.high, only.touches, only.last_date) == (D(100), D(102), 2, d3)
    assert only.mean == D(101)
    assert len(cluster_levels(points, min_touches=1)) == 3


def test_volume_spread_over_range_sums_to_total() -> None:
    days = weekdays(date(2026, 1, 5), 3)
    bars = [
        bar(days[0], 31, high=31, low=1, volume="300"),  # 30 buckets of width 1 -> 10 each
        bar(days[1], 16, high=16, low=16, volume="90"),  # flat day -> bucket of the close
        bar(days[2], 4.5, high=5.5, low=4.5, volume="30"),  # half in bucket 3, half in 4
    ]
    low, width, volumes = volume_by_bucket(bars)
    assert (low, width) == (D(1), D(1))
    assert sum(volumes) == D(420)
    assert volumes[0] == D(10)
    assert volumes[15] == D(100)
    assert volumes[3] == volumes[4] == D(25)
    assert volumes[29] == D(10)


def test_volume_profile_levels_exclude_current_bucket() -> None:
    days = weekdays(date(2026, 1, 5), 4)
    bars = [
        bar(days[0], 1, high=31, low=1, volume="0"),  # sets the range 1..31, width 1
        bar(days[1], 6.5, high=7, low=6, volume="1000"),  # bucket 5 (support)
        bar(days[2], 21.5, high=22, low=21, volume="1000"),  # bucket 20 (resistance)
        bar(days[3], 11.5, high=12, low=11, volume="1000"),  # bucket 10 = current
    ]
    profile = volume_profile(bars, D("11.5"))
    assert profile.current_bucket == 10
    assert [n.index for n in profile.supports] == [5]
    assert [n.index for n in profile.resistances] == [20]
    assert profile.threshold_volume == D(150)  # 3000 / 30 * 1.5
    support = profile.supports[0]
    assert (support.low, support.high, support.mid) == (D("6.00"), D("7.00"), D("6.50"))
    assert support.share == D("0.3333") and support.distance_pct == D("-43.48")
    assert sum(b.volume for b in profile.buckets) == D(3000)


def test_analyze_period_window_levels_and_warnings() -> None:
    closes = [100 + (i % 20) for i in range(300)]  # sawtooth: repeated highs and lows
    bars = []
    for d, c in zip(weekdays(date(2025, 1, 6), 300), closes, strict=True):
        bars.append(bar(d, c, high=c + 1, low=c - 1, volume="1000"))
    today = bars[-1].bar_date
    result = analyze(bars, "3m", today)
    assert result.bars_used == 63 and result.bars_stored == 300
    assert result.series[0].date == bars[-63].bar_date
    assert result.sma["200"] is not None and result.warnings == []
    assert all(lv.price < result.close for lv in result.swing.supports)
    assert all(lv.price >= result.close for lv in result.swing.resistances)
    assert all(lv.touches >= 2 for lv in result.swing.supports + result.swing.resistances)
    assert len(result.volume_profile.buckets) == 30
    stale = analyze(bars[:150], "2y", today)
    assert stale.sma["200"] is None and stale.sma_deviation_pct["200"] is None
    assert set(stale.warnings) == {"fewer_than_200_bars", "stale_bars"}


def test_analyze_requires_bars() -> None:
    with pytest.raises(ValueError):
        analyze([], "1y", date(2026, 1, 1))
