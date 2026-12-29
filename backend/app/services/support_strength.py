"""Support history. Each contact uses only pivots confirmed before that session."""

from bisect import bisect_left
from dataclasses import dataclass
from decimal import Decimal as D
from statistics import median

from app.services.chart_indicators import SWING_SIDE, _q, cluster_levels, swing_points

YEAR = 252
BAND = D("0.02")


@dataclass(frozen=True)
class Bounce:
    day: int
    price: D
    success: int | None
    strength: D


def measure(bars, i, price):
    atr = sum(
        max(bars[j].high, bars[j - 1].close) - min(bars[j].low, bars[j - 1].close)
        for j in range(i - 13, i + 1)
    ) / D(14)
    if atr <= 0:
        return None
    hit = None
    peak = D(0)
    if bars[i].close < price - atr:
        return Bounce(i, price, None, peak)
    for j in range(i + 1, i + 11):
        delta = (bars[j].close - price) / atr
        if delta < -1:
            break
        peak = max(peak, delta)
        if hit is None and delta >= 1:
            hit = j
    return Bounce(i, price, hit, peak)


def history(bars):
    points = sorted(swing_points(bars), key=lambda p: p[1])
    dates = [d for _, d in points]
    events = []
    active = []
    for i in range(14, len(bars) - 10):
        # As in swing_levels(bars[max(0,i-252):i]): exclude both 5-bar margins.
        if bars[i].low >= bars[i - 1].close:
            continue
        lo = bisect_left(dates, bars[max(0, i - YEAR) + SWING_SIDE].bar_date)
        hi = bisect_left(dates, bars[i - SWING_SIDE].bar_date)
        active = [e for e in active if i - e.day <= 10]
        for c in cluster_levels(points[lo:hi]):
            price = _q(c.mean)
            if not (bars[i - 1].close > c.high and bars[i].low <= c.high and bars[i].high >= c.low):
                continue
            if any(abs(e.price - price) <= price * BAND for e in active):
                continue
            event = measure(bars, i, price)
            if event:
                events.append(event)
                active.append(event)
    return events


def freshness(age):
    if age is None:
        return 0
    if age <= 20:
        return 100
    for left, right, base in [(20, 60, 100), (60, 120, 75), (120, 180, 50), (180, 252, 25)]:
        if age <= right:
            return base - 25 * (age - left) / (right - left)
    return 0


def summarize(events, i, price):
    past = [
        e for e in events if i - YEAR < e.day <= i - 10 and abs(e.price - price) <= price * BAND
    ]
    if not past:
        return None
    wins = [e.success for e in past if e.success is not None]
    age = i - max(wins) if wins else None
    strength = float(median(e.strength for e in past))
    scores = dict(
        count=min(100, 25 * len(wins)),
        rate=100 * len(wins) / len(past),
        strength=min(100, 50 * strength),
        recent=freshness(age),
    )
    return dict(
        contacts=len(past),
        wins=len(wins),
        age=age,
        median_atr=round(strength, 2),
        scores=scores,
        score=round(sum(scores.values()) / 4, 1),
    )
