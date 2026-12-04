"""Backtest of the buy score on stored daily bars. Pure functions: no I/O, no network.

Rules agreed with the user on 2026-12-04 (docs/signal-score-draft.md, sections 5 and 9):
- One sample per ticker per week: the week's last trading day. Scores use only bars up to
  that day (the same `score_signal` as the screen). Samples with any variable not
  computable are skipped and counted.
- Forward return: close on the last bar on or before sample date + 28 / 91 calendar days.
  Samples whose target date is after the last stored bar (ticker or SPY) are left out.
- Excess return = ticker return - SPY return over the same two dates (%p).
- Buckets by buy score (1 decimal): 70+ high, 50-70 mid, under 50 low.
- Stats per bucket: samples, tickers, mean, median, share of positive excess.
  ROUND_HALF_UP, 2 decimals. Fewer than 30 samples is flagged.
Samples of one ticker overlap in time, so they are not independent. Results are reference only.
"""

from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from statistics import median

from app.schemas.chart import DailyBar
from app.schemas.signal import (
    BacktestResult,
    BucketStats,
    SignalVariable,
    SignalWeights,
    WeightSetResult,
)
from app.services.signal_score import (
    BUY_CANDIDATE_AT,
    VARIABLES,
    WATCH_AT,
    YEAR_BARS,
    score_signal,
)

HORIZONS: dict[str, int] = {"4w": 28, "13w": 91}  # calendar days
FEW_SAMPLES = 30

_SCORE = Decimal("0.1")
_PCT = Decimal("0.01")
_HUNDRED = Decimal(100)


@dataclass(frozen=True)
class Sample:
    ticker: str
    as_of: date
    scores: dict[SignalVariable, Decimal]  # rounded variable scores
    excess: dict[str, Decimal | None]  # horizon -> excess return %p, None if not available


def weekly_indices(bars: Sequence[DailyBar]) -> list[int]:
    """Index of the last bar of each ISO week, oldest first."""
    out: list[int] = []
    for i, bar in enumerate(bars):
        week = bar.bar_date.isocalendar()[:2]
        if out and bars[out[-1]].bar_date.isocalendar()[:2] == week:
            out[-1] = i
        else:
            out.append(i)
    return out


def _on_or_before(bars: Sequence[DailyBar], dates: Sequence[date], day: date) -> DailyBar | None:
    k = bisect_right(dates, day)
    return bars[k - 1] if k else None


def _return(start: DailyBar, end: DailyBar) -> Decimal:
    return (end.close / start.close - 1) * _HUNDRED


def ticker_samples(
    bars: Sequence[DailyBar], benchmark: Sequence[DailyBar]
) -> tuple[list[Sample], int]:
    """Weekly samples with all five variable scores, and the count skipped."""
    bar_dates = [b.bar_date for b in bars]
    spy_dates = [b.bar_date for b in benchmark]
    samples, skipped = [], 0
    for i in weekly_indices(bars):
        if i < YEAR_BARS - 1:
            continue
        window = bars[: i + 1]
        result = score_signal(window, benchmark, window[-1].bar_date)
        if any(v.score is None for v in result.variables):
            skipped += 1
            continue
        start = window[-1]
        spy_start = _on_or_before(benchmark, spy_dates, start.bar_date)
        excess: dict[str, Decimal | None] = {}
        with localcontext() as context:
            context.prec = 60
            for key, days in HORIZONS.items():
                target = start.bar_date + timedelta(days=days)
                if target > bar_dates[-1] or not spy_dates or target > spy_dates[-1]:
                    excess[key] = None
                    continue
                end = _on_or_before(bars, bar_dates, target)
                spy_end = _on_or_before(benchmark, spy_dates, target)
                excess[key] = _return(start, end) - _return(spy_start, spy_end)
        samples.append(
            Sample(
                ticker=start.ticker,
                as_of=start.bar_date,
                scores={v.key: v.score for v in result.variables},
                excess=excess,
            )
        )
    return samples, skipped


def total_score(scores: Mapping[SignalVariable, Decimal], weights: SignalWeights) -> Decimal:
    """Weighted buy score from rounded variable scores, 1 decimal (same as the screen)."""
    w = weights.as_dict()
    with localcontext() as context:
        context.prec = 60
        value = sum((scores[k] * w[k] for k in VARIABLES), Decimal(0)) / _HUNDRED
    return value.quantize(_SCORE, rounding=ROUND_HALF_UP)


def bucket_of(score: Decimal) -> str:
    if score >= BUY_CANDIDATE_AT:
        return "high"
    return "mid" if score >= WATCH_AT else "low"


def bucket_stats(rows: Sequence[tuple[str, Decimal]]) -> BucketStats:
    """`rows` = (ticker, excess %p) pairs."""
    if not rows:
        return BucketStats(
            samples=0, tickers=0, mean=None, median=None, positive_pct=None, few_samples=True
        )
    values = [v for _, v in rows]
    with localcontext() as context:
        context.prec = 60
        mean = sum(values, Decimal(0)) / len(values)
        positive = Decimal(sum(v > 0 for v in values)) / len(values) * _HUNDRED
        middle = median(values)
    return BucketStats(
        samples=len(rows),
        tickers=len({t for t, _ in rows}),
        mean=mean.quantize(_PCT, rounding=ROUND_HALF_UP),
        median=Decimal(middle).quantize(_PCT, rounding=ROUND_HALF_UP),
        positive_pct=positive.quantize(_PCT, rounding=ROUND_HALF_UP),
        few_samples=len(rows) < FEW_SAMPLES,
    )


def evaluate(samples: Sequence[Sample], weights: SignalWeights) -> WeightSetResult:
    stats: dict[str, dict[str, BucketStats]] = {}
    for horizon in HORIZONS:
        grouped: dict[str, list[tuple[str, Decimal]]] = {"high": [], "mid": [], "low": []}
        for sample in samples:
            value = sample.excess[horizon]
            if value is not None:
                grouped[bucket_of(total_score(sample.scores, weights))].append(
                    (sample.ticker, value)
                )
        stats[horizon] = {name: bucket_stats(rows) for name, rows in grouped.items()}
    return WeightSetResult(weights=weights, stats=stats)


def run_backtest(
    bars_by_ticker: Mapping[str, Sequence[DailyBar]],
    benchmark: Sequence[DailyBar],
    weight_sets: Sequence[SignalWeights],
) -> BacktestResult:
    """`bars_by_ticker` keeps the request order; empty lists are reported as missing."""
    samples: list[Sample] = []
    skipped = 0
    missing = []
    for ticker, bars in bars_by_ticker.items():
        if not bars:
            missing.append(ticker)
            continue
        found, dropped = ticker_samples(bars, benchmark)
        samples.extend(found)
        skipped += dropped
    dates = [s.as_of for s in samples]
    return BacktestResult(
        tickers=list(bars_by_ticker),
        missing=missing,
        scored_samples=len(samples),
        skipped_samples=skipped,
        sample_from=min(dates) if dates else None,
        sample_to=max(dates) if dates else None,
        results=[evaluate(samples, weights) for weights in weight_sets],
    )
