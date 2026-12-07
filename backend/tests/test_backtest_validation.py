"""Split validation and the spread interval. Synthetic test data only, not real prices.

The planted-effect and no-effect data test the checking machinery itself (user decision
2026-12-07); they are never used to pick weights.
"""

import random
from datetime import date, timedelta
from decimal import Decimal as D

from app.schemas.signal import SignalWeights
from app.services.backtest_validation import (
    MIN_SPLIT_TICKERS,
    run_validation,
    split_filters,
    split_tickers,
    time_boundary,
)
from app.services.signal_backtest import Sample, spread_interval
from app.services.signal_score import DEFAULT_WEIGHTS
from tests.test_signal_score import make_bars, wave


def _rows(seed: int, effect: float, tickers: int = 20, per_ticker: int = 9):
    """(ticker, excess, bucket) rows; excess = ticker effect + bucket effect + noise."""
    rng = random.Random(seed)
    rows = []
    for t in range(tickers):
        base = rng.gauss(0, 3)
        for k in range(per_ticker):
            bucket = ("high", "mid", "low")[k % 3]
            shift = {"high": effect, "mid": 0, "low": -effect}[bucket]
            value = D(str(round(base + shift + rng.gauss(0, 8), 4)))
            rows.append((f"T{t}", value, bucket))
    return rows


def test_split_tickers_is_reproducible_and_70_30() -> None:
    names = [f"T{i:02d}" for i in range(24)]
    choose, confirm = split_tickers(names)
    assert (len(choose), len(confirm)) == (16, 8)
    assert set(choose) | set(confirm) == set(names) and not set(choose) & set(confirm)
    assert split_tickers(list(reversed(names))) == (choose, confirm)  # input order ignored
    assert split_tickers(names[: MIN_SPLIT_TICKERS - 1]) is None


def test_time_split_drops_choose_samples_that_reach_past_the_boundary() -> None:
    start = date(2026, 1, 5)
    samples = [
        Sample("T", start + timedelta(weeks=w), {}, {"4w": D(0), "13w": D(0)}) for w in range(41)
    ]
    boundary = time_boundary(samples)
    assert boundary == start + timedelta(days=280 * 7 // 10)  # span 280 days -> 196 days
    choose, confirm = split_filters(None, boundary)["time"]
    for horizon, days in (("4w", 28), ("13w", 91)):
        kept = [s for s in samples if choose(s, horizon)]
        assert kept and all(s.as_of + timedelta(days=days) <= boundary for s in kept)
        assert all(s.as_of < boundary for s in kept)
        assert max(kept, key=lambda s: s.as_of).as_of + timedelta(days=days + 7) > boundary
    assert all(s.as_of >= boundary for s in samples if confirm(s, "4w"))
    assert sum(choose(s, "13w") for s in samples) < sum(choose(s, "4w") for s in samples)


def test_planted_effect_is_found_in_the_right_direction() -> None:
    up = spread_interval(_rows(1, effect=6))
    assert up.verdict == "positive" and up.low > 0 and up.low < up.spread < up.high
    down = spread_interval(_rows(1, effect=-6))
    assert down.verdict == "negative" and down.high < 0


def test_no_effect_rarely_looks_like_an_effect() -> None:
    wrong = sum(spread_interval(_rows(seed, effect=0)).verdict != "unclear" for seed in range(200))
    assert wrong <= 20  # at most 10%; about 5% expected


def test_interval_is_reproducible_and_flags_thin_data() -> None:
    rows = _rows(3, effect=2)
    assert spread_interval(rows) == spread_interval(rows)
    thin = spread_interval(_rows(3, effect=6, tickers=2))
    assert thin.verdict == "few_samples" and thin.low is not None  # interval still shown
    no_low = spread_interval([r for r in rows if r[2] != "low"])
    assert no_low.spread is None and no_low.verdict == "few_samples"


def test_run_validation_on_synthetic_bars() -> None:
    names = [f"S{i:02d}" for i in range(10)]
    bars = {n: make_bars(n, wave(420 + 3 * i)) for i, n in enumerate(names)}
    bars["NONE"] = []
    spy = make_bars("SPY", wave(430))
    alt = SignalWeights(A1=20, A3=20, B1=20, B2=20, C1=20)
    run = run_validation(bars, spy, [SignalWeights(**DEFAULT_WEIGHTS), alt])
    assert run.missing == ["NONE"] and run.scored_samples > 0
    assert run.splits["tickers"].available and len(run.splits["tickers"].confirm_tickers) == 3
    assert run.splits["time"].boundary is not None
    assert len(run.results) == 2
    for result in run.results:
        for side in (result.choose, result.confirm):
            assert side["tickers"] is not None and side["time"] is not None
            assert set(side["time"].spread) == {"4w", "13w"}
    few = run_validation({n: bars[n] for n in names[:4]}, spy, [alt])
    assert few.splits["tickers"].reason == "too_few_tickers"
    assert few.results[0].choose["tickers"] is None and few.results[0].choose["time"] is not None
