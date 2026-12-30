"""Split-sample validation of the buy score (docs/done/backtest-validation-draft.md).

Pure functions.

Rules agreed with the user on 2026-12-07:
- Two splits, both reported. Choose 70% / confirm 30%.
- Tickers split: tickers with stored bars, sorted, shuffled with random.Random(0); the first
  floor(70%) choose, the rest confirm. Needs 10+ tickers, else "too_few_tickers".
- Time split: boundary = first sample date + floor(70% of the sample span in days).
  Choose samples are before the boundary and their horizon end (+28 / +91 days) is on or before
  it, so they never use confirm-period prices. Confirm samples start on the boundary.
- Each side gets bucket stats and the spread interval of `signal_backtest`.
- The caller stores both sides but shows the confirm side only for the one set the user confirms.
Results of user-defined rules on past data, not investment advice.
"""

import random
from collections.abc import Mapping, Sequence
from datetime import date, timedelta

from app.schemas.chart import DailyBar
from app.schemas.signal import (
    SignalWeights,
    SplitInfo,
    SplitSide,
    ValidationRun,
    ValidationSetResult,
)
from app.services.signal_backtest import (
    HORIZONS,
    Eligible,
    Keep,
    Sample,
    collect_samples,
    evaluate,
)

SPLIT_SEED = 0
CHOOSE_TENTHS = 7  # 70% choose, 30% confirm
MIN_SPLIT_TICKERS = 10


def split_tickers(tickers: Sequence[str]) -> tuple[list[str], list[str]] | None:
    """(choose, confirm), each sorted; None if fewer than MIN_SPLIT_TICKERS."""
    ordered = sorted(set(tickers))
    if len(ordered) < MIN_SPLIT_TICKERS:
        return None
    random.Random(SPLIT_SEED).shuffle(ordered)
    cut = len(ordered) * CHOOSE_TENTHS // 10
    return sorted(ordered[:cut]), sorted(ordered[cut:])


def time_boundary(samples: Sequence[Sample]) -> date | None:
    if not samples:
        return None
    first = min(s.as_of for s in samples)
    last = max(s.as_of for s in samples)
    return first + timedelta(days=(last - first).days * CHOOSE_TENTHS // 10)


def _side(samples, weights, keep) -> SplitSide:
    result = evaluate(samples, weights, keep)
    return SplitSide(stats=result.stats, spread=result.spread)


def split_filters(
    split: tuple[list[str], list[str]] | None, boundary: date | None
) -> dict[str, tuple[Keep, Keep]]:
    """method -> (keep for choose side, keep for confirm side)."""
    filters: dict[str, tuple[Keep, Keep]] = {}
    if split is not None:
        choose, confirm = set(split[0]), set(split[1])
        filters["tickers"] = (
            lambda s, h: s.ticker in choose,
            lambda s, h: s.ticker in confirm,
        )
    if boundary is not None:
        filters["time"] = (
            lambda s, h: s.as_of < boundary and s.as_of + timedelta(days=HORIZONS[h]) <= boundary,
            lambda s, h: s.as_of >= boundary,
        )
    return filters


def run_validation(
    bars_by_ticker: Mapping[str, Sequence[DailyBar]],
    benchmark: Sequence[DailyBar],
    weight_sets: Sequence[SignalWeights],
    eligible: Eligible | None = None,
) -> ValidationRun:
    samples, skipped, missing = collect_samples(bars_by_ticker, benchmark, eligible)
    present = [t for t in bars_by_ticker if t not in missing]

    split = split_tickers(present)
    if split is None:
        tickers_info = SplitInfo(method="tickers", available=False, reason="too_few_tickers")
    else:
        tickers_info = SplitInfo(
            method="tickers", available=True, choose_tickers=split[0], confirm_tickers=split[1]
        )
    boundary = time_boundary(samples)
    time_info = (
        SplitInfo(method="time", available=False, reason="no_samples")
        if boundary is None
        else SplitInfo(method="time", available=True, boundary=boundary)
    )

    filters = split_filters(split, boundary)
    results = []
    for weights in weight_sets:
        choose_sides = {m: None for m in ("tickers", "time")}
        confirm_sides = {m: None for m in ("tickers", "time")}
        for method, (keep_choose, keep_confirm) in filters.items():
            choose_sides[method] = _side(samples, weights, keep_choose)
            confirm_sides[method] = _side(samples, weights, keep_confirm)
        results.append(
            ValidationSetResult(weights=weights, choose=choose_sides, confirm=confirm_sides)
        )
    dates = [s.as_of for s in samples]
    return ValidationRun(
        tickers=list(bars_by_ticker),
        missing=missing,
        scored_samples=len(samples),
        skipped_samples=skipped,
        sample_from=min(dates) if dates else None,
        sample_to=max(dates) if dates else None,
        splits={"tickers": tickers_info, "time": time_info},
        results=results,
    )
