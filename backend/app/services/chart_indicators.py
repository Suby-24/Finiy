"""Chart indicators from stored daily bars (6b). Pure functions: no I/O, no network.

Rules agreed with the user on 2026-12-03 (docs/done/chart-indicators-draft.md):
- Returns use calendar dates; the base is the last bar on or before the target date.
- SMA50/SMA200 from closes; deviation = (close / SMA - 1) * 100.
- Swing points: high (low) is the max (min) of the 5 bars on each side; ties go to the earliest.
  Swing prices within 2% of a cluster's lowest price join it; only clusters touched 2+ times.
- Volume profile: 30 equal buckets over the period's low..high; each day's volume is spread over
  its low..high range. High-volume buckets exceed 1.5 x the average bucket volume.
- Up to 3 supports below and 3 resistances above the latest close, nearest first.
- ROUND_HALF_UP: prices 2 decimals, percents 2, shares 4, volume whole shares.
These are past price/volume statistics, never buy/sell advice.
"""

import calendar
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext

from app.schemas.chart import (
    ChartAnalysis,
    ChartPeriod,
    DailyBar,
    PeriodReturn,
    SeriesPoint,
    SwingLevel,
    SwingLevels,
    VolumeBucket,
    VolumeLevel,
    VolumeProfile,
)

PERIOD_BARS: dict[str, int | None] = {"3m": 63, "6m": 126, "1y": 252, "2y": None}
RETURN_WINDOWS: dict[str, tuple[int, int]] = {  # key -> (days, months) back
    "1w": (7, 0),
    "1m": (0, 1),
    "3m": (0, 3),
    "6m": (0, 6),
    "1y": (0, 12),
}
SMA_WINDOWS = (50, 200)
SWING_SIDE = 5
CLUSTER_TOLERANCE = Decimal("0.02")
MIN_TOUCHES = 2
BUCKETS = 30
HIGH_VOLUME_FACTOR = Decimal("1.5")
LEVELS_PER_SIDE = 3
STALE_AFTER_DAYS = 7  # about 5 trading days

_CENT = Decimal("0.01")
_SHARE = Decimal("0.0001")
_WHOLE = Decimal("1")


def _q(value: Decimal, step: Decimal = _CENT) -> Decimal:
    return value.quantize(step, rounding=ROUND_HALF_UP)


def _pct(value: Decimal, base: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = 60
        return _q((value / base - 1) * 100)


def months_back(day: date, months: int) -> date:
    """Same day `months` earlier; clamp to that month's last day (Mar 31 -> Feb 28)."""
    index = day.year * 12 + (day.month - 1) - months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def period_returns(bars: Sequence[DailyBar]) -> dict[str, PeriodReturn | None]:
    last = bars[-1]
    result: dict[str, PeriodReturn | None] = {}
    for key, (days, months) in RETURN_WINDOWS.items():
        target = (
            last.bar_date - timedelta(days=days) if days else months_back(last.bar_date, months)
        )
        base = next((bar for bar in reversed(bars) if bar.bar_date <= target), None)
        result[key] = (
            None
            if base is None
            else PeriodReturn(
                target_date=target,
                base_date=base.bar_date,
                base_close=base.close,
                pct=_pct(last.close, base.close),
            )
        )
    return result


def sma(bars: Sequence[DailyBar], window: int) -> Decimal | None:
    if len(bars) < window:
        return None
    with localcontext() as context:
        context.prec = 60
        return sum((bar.close for bar in bars[-window:]), Decimal(0)) / window


def swing_points(bars: Sequence[DailyBar], side: int = SWING_SIDE) -> list[tuple[Decimal, date]]:
    """Swing highs and lows as (price, date). The first and last `side` bars are not judged."""
    points = []
    for i in range(side, len(bars) - side):
        left, right = bars[i - side : i], bars[i + 1 : i + side + 1]
        bar = bars[i]
        if bar.high > max(b.high for b in left) and bar.high >= max(b.high for b in right):
            points.append((bar.high, bar.bar_date))
        if bar.low < min(b.low for b in left) and bar.low <= min(b.low for b in right):
            points.append((bar.low, bar.bar_date))
    return points


@dataclass(frozen=True)
class Cluster:
    mean: Decimal
    low: Decimal
    high: Decimal
    touches: int
    last_date: date


def cluster_levels(
    points: Sequence[tuple[Decimal, date]],
    tolerance: Decimal = CLUSTER_TOLERANCE,
    min_touches: int = MIN_TOUCHES,
) -> list[Cluster]:
    """Group by price: a point joins the cluster while price <= cluster low * (1 + tolerance)."""
    groups: list[list[tuple[Decimal, date]]] = []
    for point in sorted(points, key=lambda p: (p[0], p[1])):
        if groups and point[0] <= groups[-1][0][0] * (1 + tolerance):
            groups[-1].append(point)
        else:
            groups.append([point])
    clusters = []
    with localcontext() as context:
        context.prec = 60
        for group in groups:
            if len(group) < min_touches:
                continue
            prices = [price for price, _ in group]
            clusters.append(
                Cluster(
                    mean=sum(prices, Decimal(0)) / len(prices),
                    low=min(prices),
                    high=max(prices),
                    touches=len(group),
                    last_date=max(day for _, day in group),
                )
            )
    return clusters


def swing_levels(bars: Sequence[DailyBar], close: Decimal) -> SwingLevels:
    """Classify by the rounded level price: below the close is support, otherwise resistance."""
    levels = [
        SwingLevel(
            price=_q(c.mean),
            low=_q(c.low),
            high=_q(c.high),
            touches=c.touches,
            last_date=c.last_date,
            distance_pct=_pct(_q(c.mean), close),
        )
        for c in cluster_levels(swing_points(bars))
    ]
    supports = sorted((lv for lv in levels if lv.price < close), key=lambda lv: -lv.price)
    resistances = sorted((lv for lv in levels if lv.price >= close), key=lambda lv: lv.price)
    return SwingLevels(
        supports=supports[:LEVELS_PER_SIDE], resistances=resistances[:LEVELS_PER_SIDE]
    )


def volume_by_bucket(
    bars: Sequence[DailyBar], buckets: int = BUCKETS
) -> tuple[Decimal, Decimal, list[Decimal]]:
    """(low, width, volume per bucket). Each day's volume is spread evenly over its range."""
    low = min(bar.low for bar in bars)
    high = max(bar.high for bar in bars)
    volumes = [Decimal(0)] * buckets
    with localcontext() as context:
        context.prec = 60
        width = (high - low) / buckets
        if width == 0:
            volumes[0] = sum((bar.volume for bar in bars), Decimal(0))
            return low, width, volumes

        def index_of(price: Decimal) -> int:
            return min(int((price - low) / width), buckets - 1)

        for bar in bars:
            if bar.volume == 0:
                continue
            if bar.high == bar.low:
                volumes[index_of(bar.close)] += bar.volume
                continue
            span = bar.high - bar.low
            for k in range(index_of(bar.low), index_of(bar.high) + 1):
                edge_low = low + width * k
                edge_high = high if k == buckets - 1 else low + width * (k + 1)
                overlap = min(bar.high, edge_high) - max(bar.low, edge_low)
                if overlap > 0:
                    volumes[k] += bar.volume * overlap / span
    return low, width, volumes


def volume_profile(bars: Sequence[DailyBar], close: Decimal) -> VolumeProfile:
    low, width, volumes = volume_by_bucket(bars)
    high = max(bar.high for bar in bars)
    with localcontext() as context:
        context.prec = 60
        total = sum(volumes, Decimal(0))
        threshold = total / BUCKETS * HIGH_VOLUME_FACTOR
        buckets = []
        for k, volume in enumerate(volumes):
            edge_low = low + width * k
            edge_high = high if k == BUCKETS - 1 else low + width * (k + 1)
            buckets.append(
                VolumeBucket(
                    index=k,
                    low=_q(edge_low),
                    high=_q(edge_high),
                    mid=_q((edge_low + edge_high) / 2),
                    volume=_q(volume, _WHOLE),
                    share=_q(volume / total, _SHARE) if total else Decimal("0.0000"),
                )
            )
        current = None if width == 0 else min(int((close - low) / width), BUCKETS - 1)
    nodes = [
        VolumeLevel(**b.model_dump(), distance_pct=_pct(b.mid, close))
        for b, volume in zip(buckets, volumes, strict=True)
        if total and volume > threshold and b.index != current
    ]
    if current is None:
        supports, resistances = [], []
    else:
        supports = sorted((n for n in nodes if n.index < current), key=lambda n: -n.index)
        resistances = sorted((n for n in nodes if n.index > current), key=lambda n: n.index)
    return VolumeProfile(
        buckets=buckets,
        current_bucket=current,
        threshold_volume=_q(threshold, _WHOLE),
        supports=supports[:LEVELS_PER_SIDE],
        resistances=resistances[:LEVELS_PER_SIDE],
    )


def analyze(bars: Sequence[DailyBar], period: ChartPeriod, today: date) -> ChartAnalysis:
    """All indicators for one ticker. `bars` must be the ticker's stored bars, oldest first."""
    if not bars:
        raise ValueError("No daily bars")
    count = PERIOD_BARS[period]
    window = list(bars) if count is None else list(bars[-count:])
    last = bars[-1]
    close = last.close
    averages = {str(n): sma(bars, n) for n in SMA_WINDOWS}
    warnings = []
    if len(bars) < max(SMA_WINDOWS):
        warnings.append("fewer_than_200_bars")
    if (today - last.bar_date).days > STALE_AFTER_DAYS:
        warnings.append("stale_bars")
    if any(bar.volume == 0 for bar in window):
        warnings.append("zero_volume_days")
    if max(bar.high for bar in window) == min(bar.low for bar in window):
        warnings.append("flat_range")
    return ChartAnalysis(
        ticker=last.ticker,
        period=period,
        as_of=last.bar_date,
        bars_used=len(window),
        bars_stored=len(bars),
        close=close,
        returns=period_returns(bars),
        sma={k: _q(v) if v is not None else None for k, v in averages.items()},
        sma_deviation_pct={k: _pct(close, v) if v else None for k, v in averages.items()},
        swing=swing_levels(window, close),
        volume_profile=volume_profile(window, close),
        series=[SeriesPoint(date=bar.bar_date, close=bar.close) for bar in window],
        warnings=warnings,
    )
