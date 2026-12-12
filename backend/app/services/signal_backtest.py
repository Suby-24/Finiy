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
- Spread = 70+ mean minus under-50 mean (%p). Its 95% interval resamples whole tickers with
  replacement (2,000 rounds, seed 0), so overlap within a ticker is kept together
  (docs/backtest-validation-draft.md, user decision 2026-12-07). Verdict: few_samples if the
  70+ or under-50 bucket has under 30 samples or under 3 tickers; positive if the interval is
  above 0, negative if below, unclear if it contains 0; not_computable if over 5% of rounds
  had an empty bucket.
"""

import random
from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from statistics import median, quantiles

from app.schemas.chart import DailyBar
from app.schemas.signal import (
    BacktestResult,
    BucketStats,
    SignalVariable,
    SignalWeights,
    SpreadInterval,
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
MIN_BUCKET_TICKERS = 3
BOOTSTRAP_ROUNDS = 2000
BOOTSTRAP_SEED = 0
MAX_EMPTY_ROUNDS = BOOTSTRAP_ROUNDS * 5 // 100

_SCORE = Decimal("0.1")
_PCT = Decimal("0.01")
_HUNDRED = Decimal(100)


@dataclass(frozen=True)
class Sample:
    ticker: str
    as_of: date
    scores: dict[SignalVariable, Decimal]  # rounded variable scores
    excess: dict[str, Decimal | None]  # horizon -> excess return %p, None if not available


Eligible = Callable[[Sequence[DailyBar], int], bool]  # (bars, index of the sample bar)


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
    bars: Sequence[DailyBar],
    benchmark: Sequence[DailyBar],
    eligible: Eligible | None = None,
) -> tuple[list[Sample], int]:
    """Weekly samples with all five variable scores, and the count skipped.

    `eligible(bars, i)` may drop a week before scoring (not counted as skipped).
    """
    bar_dates = [b.bar_date for b in bars]
    spy_dates = [b.bar_date for b in benchmark]
    samples, skipped = [], 0
    for i in weekly_indices(bars):
        if i < YEAR_BARS - 1:
            continue
        if eligible is not None and not eligible(bars, i):
            continue
        window = bars[: i + 1]
        # SPY bars up to the sample day only: same score, no scan over later bars.
        spy_window = benchmark[: bisect_right(spy_dates, window[-1].bar_date)]
        result = score_signal(window, spy_window, window[-1].bar_date)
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


def spread_interval(rows: Sequence[tuple[str, Decimal, str]]) -> SpreadInterval:
    """`rows` = (ticker, excess %p, bucket). See the module docstring for the rules."""
    high = [(t, v) for t, v, b in rows if b == "high"]
    low = [(t, v) for t, v, b in rows if b == "low"]
    few = any(
        len(side) < FEW_SAMPLES or len({t for t, _ in side}) < MIN_BUCKET_TICKERS
        for side in (high, low)
    )
    if not high or not low:
        verdict = "few_samples" if few else "not_computable"
        return SpreadInterval(spread=None, low=None, high=None, verdict=verdict)
    # Per ticker: (sum high, count high, sum low, count low), so one round costs O(tickers).
    sums: dict[str, list] = {}
    for ticker, value, bucket in rows:
        entry = sums.setdefault(ticker, [Decimal(0), 0, Decimal(0), 0])
        if bucket == "high":
            entry[0] += value
            entry[1] += 1
        elif bucket == "low":
            entry[2] += value
            entry[3] += 1
    names = sorted(sums)
    rng = random.Random(BOOTSTRAP_SEED)
    draws: list[Decimal] = []
    empty = 0
    with localcontext() as context:
        context.prec = 60
        spread = sum(v for _, v in high) / len(high) - sum(v for _, v in low) / len(low)
        for _ in range(BOOTSTRAP_ROUNDS):
            sh, nh, sl, nl = Decimal(0), 0, Decimal(0), 0
            for name in rng.choices(names, k=len(names)):
                a, b, c, d = sums[name]
                sh, nh, sl, nl = sh + a, nh + b, sl + c, nl + d
            if nh == 0 or nl == 0:
                empty += 1
                continue
            draws.append(sh / nh - sl / nl)
        rounded = spread.quantize(_PCT, rounding=ROUND_HALF_UP)
        if empty > MAX_EMPTY_ROUNDS or len(draws) < 2:
            verdict = "few_samples" if few else "not_computable"
            return SpreadInterval(spread=rounded, low=None, high=None, verdict=verdict)
        cuts = quantiles(sorted(draws), n=40, method="inclusive")
        lower, upper = cuts[0], cuts[-1]  # 2.5% and 97.5%
    lower = lower.quantize(_PCT, rounding=ROUND_HALF_UP)
    upper = upper.quantize(_PCT, rounding=ROUND_HALF_UP)
    if few:
        verdict = "few_samples"
    elif lower > 0:
        verdict = "positive"
    elif upper < 0:
        verdict = "negative"
    else:
        verdict = "unclear"
    return SpreadInterval(spread=rounded, low=lower, high=upper, verdict=verdict)


Keep = Callable[[Sample, str], bool]  # (sample, horizon) -> use this sample


def evaluate(
    samples: Sequence[Sample], weights: SignalWeights, keep: Keep | None = None
) -> WeightSetResult:
    stats: dict[str, dict[str, BucketStats]] = {}
    spreads: dict[str, SpreadInterval] = {}
    for horizon in HORIZONS:
        rows: list[tuple[str, Decimal, str]] = []
        for sample in samples:
            value = sample.excess[horizon]
            if value is None or (keep is not None and not keep(sample, horizon)):
                continue
            rows.append((sample.ticker, value, bucket_of(total_score(sample.scores, weights))))
        stats[horizon] = {
            name: bucket_stats([(t, v) for t, v, b in rows if b == name])
            for name in ("high", "mid", "low")
        }
        spreads[horizon] = spread_interval(rows)
    return WeightSetResult(weights=weights, stats=stats, spread=spreads)


def collect_samples(
    bars_by_ticker: Mapping[str, Sequence[DailyBar]],
    benchmark: Sequence[DailyBar],
    eligible: Eligible | None = None,
) -> tuple[list[Sample], int, list[str]]:
    """(samples, skipped count, tickers with no stored bars)."""
    samples: list[Sample] = []
    skipped = 0
    missing = []
    for ticker, bars in bars_by_ticker.items():
        if not bars:
            missing.append(ticker)
            continue
        found, dropped = ticker_samples(bars, benchmark, eligible)
        samples.extend(found)
        skipped += dropped
    return samples, skipped, missing


def run_backtest(
    bars_by_ticker: Mapping[str, Sequence[DailyBar]],
    benchmark: Sequence[DailyBar],
    weight_sets: Sequence[SignalWeights],
) -> BacktestResult:
    """`bars_by_ticker` keeps the request order; empty lists are reported as missing."""
    samples, skipped, missing = collect_samples(bars_by_ticker, benchmark)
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
