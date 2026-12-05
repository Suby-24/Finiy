"""Backtest of the buy score on synthetic bars (no network, not real prices)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from pydantic import ValidationError

from app.schemas.signal import SignalWeights
from app.services.backtest_store import delete_backtest, list_backtests, save_backtest
from app.services.market_cache import initialize_market_db
from app.services.signal_backtest import (
    bucket_of,
    bucket_stats,
    run_backtest,
    ticker_samples,
    total_score,
    weekly_indices,
)
from app.services.signal_score import DEFAULT_WEIGHTS, score_signal
from tests.test_signal_score import make_bars, wave

DEFAULT = SignalWeights(**DEFAULT_WEIGHTS)


def test_weights_must_total_100() -> None:
    assert DEFAULT.as_dict() == DEFAULT_WEIGHTS
    with pytest.raises(ValidationError):
        SignalWeights(A1=25, A3=25, B1=25, B2=10, C1=10)
    with pytest.raises(ValidationError):
        SignalWeights(A1=101, A3=0, B1=0, B2=0, C1=-1)


def test_weekly_indices_pick_each_weeks_last_bar() -> None:
    bars = make_bars("XYZ", [100] * 12)  # Mon 2024-01-01 .. Tue 2024-01-16
    picked = [bars[i].bar_date for i in weekly_indices(bars)]
    assert picked == [date(2024, 1, 5), date(2024, 1, 12), date(2024, 1, 16)]


@pytest.mark.parametrize(
    ("score", "bucket"),
    [(D("70.0"), "high"), (D("69.9"), "mid"), (D("50.0"), "mid"), (D("49.9"), "low")],
)
def test_bucket_edges(score, bucket) -> None:
    assert bucket_of(score) == bucket


def test_bucket_stats() -> None:
    stats = bucket_stats([("A", D(2)), ("A", D(-1)), ("B", D(5)), ("B", D("0"))])
    assert (stats.samples, stats.tickers) == (4, 2)
    assert (stats.mean, stats.median, stats.positive_pct) == (D("1.50"), D("1.00"), D("50.00"))
    assert stats.few_samples is True
    empty = bucket_stats([])
    assert empty.samples == 0 and empty.mean is None


def test_total_score_uses_rounded_scores_and_weights() -> None:
    scores = {"A1": D("72.7"), "A3": D("62.5"), "B1": D("50.0"), "B2": D("50.0"), "C1": D("36.8")}
    assert total_score(scores, DEFAULT) == D("40.8")  # (50*30 + 36.8*70) / 100 = 40.76
    alt = SignalWeights(A1=20, A3=20, B1=20, B2=20, C1=20)
    assert total_score(scores, alt) == D("54.4")


def test_samples_match_screen_score_and_forward_returns() -> None:
    bars = make_bars("XYZ", wave(420))
    spy = make_bars("SPY", [100 + i // 10 for i in range(420)])
    samples, skipped = ticker_samples(bars, spy)
    assert samples and skipped == 2  # first weeks: 12 months back is before the first bar
    first = samples[0]
    i = next(k for k, b in enumerate(bars) if b.bar_date == first.as_of)
    assert i >= 251
    screen = score_signal(bars[: i + 1], spy, first.as_of)
    assert first.scores == {v.key: v.score for v in screen.variables}
    # 4-week excess by hand: last bar on or before as_of + 28 days
    target = first.as_of + timedelta(days=28)
    end = [b for b in bars if b.bar_date <= target][-1]
    spy_by_date = {b.bar_date: b for b in spy}
    own = (end.close / bars[i].close - 1) * 100
    bench = (spy_by_date[end.bar_date].close / spy_by_date[first.as_of].close - 1) * 100
    assert abs(first.excess["4w"] - (own - bench)) < D("1e-20")
    # The last samples have no 13-week result (target after the last bar)
    assert samples[-1].excess["13w"] is None


def test_no_look_ahead() -> None:
    """Changing bars after a sample date must not change that sample's scores."""
    closes = wave(420)
    changed = closes[:350] + [500] * 70
    a, _ = ticker_samples(make_bars("XYZ", closes), make_bars("SPY", closes))
    b, _ = ticker_samples(make_bars("XYZ", changed), make_bars("SPY", closes))
    cutoff = make_bars("XYZ", closes)[349].bar_date
    early_a = [s.scores for s in a if s.as_of <= cutoff]
    early_b = [s.scores for s in b if s.as_of <= cutoff]
    assert early_a and early_a == early_b


def test_run_backtest_reports_missing_and_weight_sets() -> None:
    spy = make_bars("SPY", wave(420))
    result = run_backtest(
        {"XYZ": make_bars("XYZ", wave(420)), "NONE": []},
        spy,
        [DEFAULT, SignalWeights(A1=40, A3=40, B1=0, B2=0, C1=20)],
    )
    assert result.missing == ["NONE"] and result.tickers == ["XYZ", "NONE"]
    assert result.scored_samples > 0 and result.sample_from <= result.sample_to
    assert len(result.results) == 2 and result.results[1].weights.A1 == 40
    stats = result.results[0].stats
    assert set(stats) == {"4w", "13w"} and set(stats["4w"]) == {"high", "mid", "low"}
    total_4w = sum(b.samples for b in stats["4w"].values())
    assert 0 < total_4w <= result.scored_samples


def test_short_history_samples_are_skipped() -> None:
    bars = make_bars("XYZ", wave(260))
    # B1 needs SPY bars for the same dates; SPY too short -> every sample skipped
    samples, skipped = ticker_samples(bars, make_bars("SPY", wave(260))[-50:])
    assert samples == [] and skipped > 0


def test_store_save_list_delete(tmp_path) -> None:
    db = tmp_path / "market.sqlite3"
    initialize_market_db(db)
    result = run_backtest(
        {"XYZ": make_bars("XYZ", wave(420))}, make_bars("SPY", wave(420)), [DEFAULT]
    )
    first = save_backtest(db, result, datetime(2026, 12, 4, tzinfo=UTC))
    second = save_backtest(db, result, datetime(2026, 12, 5, tzinfo=UTC))
    runs = list_backtests(db)
    assert [r["id"] for r in runs] == [second, first]
    saved = runs[0]
    assert saved["tickers"] == ["XYZ"] and saved["results"][0]["weights"] == DEFAULT_WEIGHTS
    assert saved["results"][0]["stats"] == result.model_dump(mode="json")["results"][0]["stats"]
    assert delete_backtest(db, first) is True and delete_backtest(db, first) is False
    assert [r["id"] for r in list_backtests(db)] == [second]
    assert list_backtests(tmp_path / "missing.sqlite3") == []
