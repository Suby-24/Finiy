"""Sell-side price references on synthetic bars (no network, not real prices)."""

from decimal import Decimal as D

import pytest

from app.services.chart_indicators import sma
from app.services.sell_price import (
    recent_support_break,
    review_price,
    sell_prices,
    sell_score_at,
    support_judgeable,
)
from app.services.signal_score import score_signal
from tests.test_signal_score import START, make_bars, wave


def _range(bars):
    year = bars[-252:]
    return max(b.high for b in year), min(b.low for b in year), sma(bars, 200)


def test_score_at_close_matches_signal_sell_score() -> None:
    bars = make_bars("AAA", wave(306))
    high, low, average = _range(bars)
    expected = score_signal(bars, bars, START).sell_score
    assert sell_score_at(bars[-1].close, high, low, average) == expected


def test_review_price_is_the_lowest_cent_reaching_70() -> None:
    bars = make_bars("AAA", wave(306))
    high, low, average = _range(bars)
    price = review_price(high, low, average)
    assert sell_score_at(price, high, low, average) >= 70
    assert sell_score_at(price - D("0.01"), high, low, average) < 70
    # Independent closed form without score rounding: A1 + A3 scores = 60
    a1_slope = 100 / float(high - low)
    a3_slope = 2.5 * 100 / float(average)
    unrounded = (150 - 60 + a1_slope * float(low) + 2.5 * 100) / (a1_slope + a3_slope)
    assert abs(float(price) - unrounded) < 0.05


def test_levels_distance_and_cost() -> None:
    bars = make_bars("AAA", wave(306))
    result = sell_prices(bars, D("80"))
    assert result.reason is None
    by_key = {lv.key: lv for lv in result.levels}
    close = bars[-1].close
    assert by_key["year_high"].price == D("111.00")
    review = by_key["review"]
    assert review.reached is False and review.price > close
    assert review.vs_cost_pct == ((review.price / D(80) - 1) * 100).quantize(D("0.01"))
    assert review.distance_pct == ((review.price / close - 1) * 100).quantize(D("0.01"))
    support = by_key["support"]
    assert support.price is None or support.price < close
    resistance = by_key["resistance"]
    assert resistance.price is None or resistance.price >= close


def test_reached_when_close_is_at_the_top() -> None:
    closes = [100] * 280 + [100 + i for i in range(1, 31)]  # rally to a new high
    result = sell_prices(make_bars("AAA", closes), None)
    review = next(lv for lv in result.levels if lv.key == "review")
    assert review.reached is True and review.price <= result.close
    assert all(lv.vs_cost_pct is None for lv in result.levels)


def test_zero_cost_has_no_cost_percent() -> None:
    result = sell_prices(make_bars("AAA", wave(306)), D("0"))
    assert all(lv.vs_cost_pct is None for lv in result.levels)


@pytest.mark.parametrize(
    ("closes", "spread", "reason"),
    [(wave(251), D(1), "short_history"), ([100] * 300, D(0), "flat_range")],
)
def test_reasons(closes, spread, reason) -> None:
    result = sell_prices(make_bars("AAA", closes, spread=spread), None)
    assert result.reason == reason and result.levels == []


def test_no_bars_raises() -> None:
    with pytest.raises(ValueError):
        sell_prices([], None)


def test_far_review_price_makes_resistance_primary() -> None:
    closes = [300 - i for i in range(200)] + [60 + abs(i % 20 - 10) * 2 for i in range(100)]
    result = sell_prices(make_bars("AAA", [*closes, 62]), None)
    by_key = {lv.key: lv for lv in result.levels}
    assert by_key["review"].distance_pct > 50 and by_key["resistance"].price is not None
    assert result.primary == "resistance"
    assert by_key["support"].basis is None


def test_near_review_price_stays_primary() -> None:
    assert sell_prices(make_bars("AAA", wave(306)), None).primary == "review"


def test_no_support_falls_back_to_year_low() -> None:
    closes = [round(300 - 0.8 * i + 6 * abs(i % 20 - 10) / 10, 2) for i in range(300)]
    bars = make_bars("AAA", closes)
    result = sell_prices(bars, None)
    support = next(lv for lv in result.levels if lv.key == "support")
    assert support.basis == "year_low"
    assert support.price == min(b.low for b in bars[-252:]).quantize(D("0.01"))
    assert result.primary == "review"  # far, but no resistance to fall back to


def _flat_with_dip(closes: dict[int, str], n: int = 260):
    """Flat 100 bars with one-day dips to 90 at bars 100 and 150 (a 2-touch swing support)."""
    from datetime import timedelta

    from app.schemas.chart import DailyBar

    out, d = [], START
    for i in range(n):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        price = D(closes.get(i, "90" if i in (100, 150) else "100"))
        out.append(
            DailyBar(
                ticker="AAA",
                bar_date=d,
                open=price,
                high=price,
                low=price,
                close=price,
                volume=D(1000),
            )
        )
        d += timedelta(days=1)
    return out


def test_support_break_today() -> None:
    bars = _flat_with_dip({259: "89"})
    brk = recent_support_break(bars)
    assert brk is not None and brk.break_date == bars[259].bar_date
    assert (brk.support, brk.close, brk.below_pct) == (D("90.00"), D("89.00"), D("-1.11"))


def test_support_break_three_days_ago() -> None:
    bars = _flat_with_dip({i: "89" for i in range(256, 260)})
    brk = recent_support_break(bars)
    # later days start from a close of 89, with no support below it
    assert brk is not None and brk.break_date == bars[256].bar_date and brk.support == D("90.00")


def test_support_break_six_days_ago_is_gone() -> None:
    assert recent_support_break(_flat_with_dip({i: "89" for i in range(254, 260)})) is None


def test_support_break_needs_a_support() -> None:
    bars = _flat_with_dip({100: "100", 150: "100", 259: "95"})  # no dips: no swing low
    assert recent_support_break(bars) is None


def test_support_break_needs_252_earlier_bars() -> None:
    assert recent_support_break(_flat_with_dip({251: "89"}, n=252)) is None
    assert recent_support_break(_flat_with_dip({252: "89"}, n=253)) is not None


def test_support_break_reports_the_latest() -> None:
    bars = _flat_with_dip({257: "89", 259: "88"})
    brk = recent_support_break(bars)
    assert brk is not None and brk.break_date == bars[259].bar_date and brk.close == D("88.00")


def test_support_judgeable_tells_no_break_from_no_judgement() -> None:
    clear = _flat_with_dip({})
    assert recent_support_break(clear) is None and support_judgeable(clear)
    no_support = _flat_with_dip({100: "100", 150: "100"})
    assert recent_support_break(no_support) is None and not support_judgeable(no_support)
    assert not support_judgeable(_flat_with_dip({}, n=252))
