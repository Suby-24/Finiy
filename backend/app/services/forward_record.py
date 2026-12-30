"""Forward record of the buy score (docs/done/backtest-validation-draft.md).

User decision 2026-12-07.

- After a successful daily-bar refresh, each refreshed ticker (not SPY) gets one record per ISO
  week of its last bar: the five variable scores, the default weights in force, the buy score
  and verdict. A week already holding a buy score is never overwritten; a week whose score could
  not be computed (for example SPY not refreshed yet) is replaced by a later refresh.
- Only records with a buy score are evaluated, with the score recorded at the time. A horizon is
  evaluated once sample date + 28 / 91 days is on or before the last stored bar of both the
  ticker and SPY; the excess return uses the same rules as the backtest.
- Recorded only while the app runs; weeks without a refresh are simply missing.
Results of user-defined rules, not investment advice.
"""

import json
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal, localcontext
from pathlib import Path

from app.schemas.chart import DailyBar
from app.schemas.signal import ForwardHorizon, ForwardSummary, SignalWeights
from app.services.daily_bars import eastern_date, load_bars
from app.services.signal_backtest import HORIZONS, bucket_of, bucket_stats, spread_interval
from app.services.signal_score import DEFAULT_WEIGHTS, score_signal
from app.services.signal_store import iso_week, load_forward, save_forward

BENCHMARK = "SPY"


def build_record(bars: Sequence[DailyBar], benchmark: Sequence[DailyBar], now: datetime) -> dict:
    result = score_signal(bars, benchmark, eastern_date(now), DEFAULT_WEIGHTS)
    reason = next((v.reason for v in result.variables if v.score is None), None)
    return {
        "ticker": result.ticker,
        "iso_week": iso_week(result.as_of),
        "as_of": result.as_of.isoformat(),
        "close": str(result.close),
        "scores": json.dumps(
            {v.key: None if v.score is None else str(v.score) for v in result.variables}
        ),
        "weights": json.dumps(DEFAULT_WEIGHTS),
        "buy_score": None if result.buy_score is None else str(result.buy_score),
        "buy_verdict": result.buy_verdict,
        "reason": reason,
        "recorded_at": now.isoformat(),
    }


def record_tickers(signal_db: Path, market_db: Path, tickers: Sequence[str], now: datetime) -> int:
    """Record this week for each ticker with stored bars; returns how many rows were written."""
    benchmark = load_bars(market_db, BENCHMARK)
    written = 0
    for ticker in tickers:
        if ticker == BENCHMARK:
            continue
        bars = load_bars(market_db, ticker)
        if bars and save_forward(signal_db, build_record(bars, benchmark, now)):
            written += 1
    return written


def _on_or_before(bars: Sequence[DailyBar], day: date) -> DailyBar | None:
    return next((b for b in reversed(bars) if b.bar_date <= day), None)


def summarize(
    records: Sequence[dict],
    bars_by_ticker: Mapping[str, Sequence[DailyBar]],
    benchmark: Sequence[DailyBar],
) -> ForwardSummary:
    scored = [r for r in records if r["buy_score"] is not None]
    spy_last = benchmark[-1].bar_date if benchmark else None
    horizons = {}
    for horizon, days in HORIZONS.items():
        rows: list[tuple[str, date, Decimal, str]] = []
        pending = 0
        for record in scored:
            bars = bars_by_ticker.get(record["ticker"]) or []
            start_day = date.fromisoformat(record["as_of"])
            target = start_day + timedelta(days=days)
            if not bars or spy_last is None or target > bars[-1].bar_date or target > spy_last:
                pending += 1
                continue
            start, end = _on_or_before(bars, start_day), _on_or_before(bars, target)
            spy_start, spy_end = (
                _on_or_before(benchmark, start_day),
                _on_or_before(benchmark, target),
            )
            if None in (start, end, spy_start, spy_end):
                pending += 1
                continue
            with localcontext() as context:
                context.prec = 60
                excess = (end.close / start.close - spy_end.close / spy_start.close) * 100
            bucket = bucket_of(Decimal(record["buy_score"]))
            rows.append((record["ticker"], start_day, excess, bucket))
        horizons[horizon] = ForwardHorizon(
            evaluated=len(rows),
            pending=pending,
            stats={
                name: bucket_stats([(t, v) for t, _, v, b in rows if b == name])
                for name in ("high", "mid", "low")
            },
            spread=spread_interval(rows),
        )
    weights = []
    for record in scored:
        w = SignalWeights(**json.loads(record["weights"]))
        if w not in weights:
            weights.append(w)
    dates = [r["as_of"] for r in records]
    return ForwardSummary(
        records=len(records),
        scored=len(scored),
        first_as_of=min(dates) if dates else None,
        last_as_of=max(dates) if dates else None,
        weights_used=weights,
        horizons=horizons,
    )


def forward_summary(signal_db: Path, market_db: Path) -> ForwardSummary:
    records = load_forward(signal_db)
    tickers = {r["ticker"] for r in records}
    bars = {t: load_bars(market_db, t) for t in tickers} if Path(market_db).exists() else {}
    benchmark = load_bars(market_db, BENCHMARK) if Path(market_db).exists() else []
    return summarize(records, bars, benchmark)
