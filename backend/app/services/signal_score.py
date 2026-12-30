"""Buy/sell rule scores from stored daily bars. Pure functions: no I/O, no network.

Rules agreed with the user on 2026-12-04 (docs/done/signal-score-draft.md):
- Buy score = weighted sum of five 0-100 variable scores. Default weights A1/A3/B1/B2/C1 =
  0/0/0/30/70 (user decision 2026-12-05 after backtest run 5; was 25/25/25/10/15):
  A1 position in the 52-week (252-bar) high..low range from daily highs/lows: low 100, high 0.
  A3 close vs SMA200: -20% or lower 100, +20% or higher 0.
  B1 12-month return minus SPY's over the same calendar dates: -30%p 100, +30%p 0.
  B2 20-bar / 252-bar average volume: 0.5x or lower 100, 1.5x or higher 0.
  C1 distance down to the nearest swing support in the last 252 bars: 0% 100, 10%+ 0;
     no support below scores 0.
  Scores are linear between the two ends and clamped to 0..100.
- If any variable cannot be computed, there is no buy score and no verdict.
- Verdict: 70+ buy_candidate, 50-70 watch, else none. E1 (52-week low set within the last
  20 bars) lowers buy_candidate to watch only.
- Sell score = mean of (100 - A1 score) and (100 - A3 score); 70+ sell_review.
- ROUND_HALF_UP: scores 1 decimal, percents 2, volume ratio 4. Totals use rounded scores.
These are results of user-defined rules, never investment advice.
"""

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext

from app.schemas.chart import DailyBar
from app.schemas.signal import SignalScore, SignalVariable, VariableScore
from app.services.chart_indicators import STALE_AFTER_DAYS, months_back, sma, swing_levels

DEFAULT_WEIGHTS: dict[SignalVariable, int] = {"A1": 0, "A3": 0, "B1": 0, "B2": 30, "C1": 70}
VARIABLES: tuple[SignalVariable, ...] = ("A1", "A3", "B1", "B2", "C1")
YEAR_BARS = 252
SMA_WINDOW = 200
RECENT_VOLUME_BARS = 20
NEW_LOW_BARS = 20
RETURN_MONTHS = 12
# (raw value scoring 0, raw value scoring 100)
SCORE_ENDS: dict[SignalVariable, tuple[Decimal, Decimal]] = {
    "A1": (Decimal(100), Decimal(0)),
    "A3": (Decimal(20), Decimal(-20)),
    "B1": (Decimal(30), Decimal(-30)),
    "B2": (Decimal("1.5"), Decimal("0.5")),
    "C1": (Decimal(10), Decimal(0)),
}
BUY_CANDIDATE_AT = Decimal(70)
WATCH_AT = Decimal(50)
SELL_REVIEW_AT = Decimal(70)

_SCORE = Decimal("0.1")
_PCT = Decimal("0.01")
_RATIO = Decimal("0.0001")
_HUNDRED = Decimal(100)


def _q(value: Decimal, step: Decimal) -> Decimal:
    return value.quantize(step, rounding=ROUND_HALF_UP)


def scale(key: SignalVariable, raw: Decimal) -> Decimal:
    """Linear 0..100 score between the variable's two ends, clamped, 1 decimal."""
    zero, full = SCORE_ENDS[key]
    with localcontext() as context:
        context.prec = 60
        value = (raw - zero) / (full - zero) * _HUNDRED
    return _q(min(max(value, Decimal(0)), _HUNDRED), _SCORE)


def _close_on_or_before(bars: Sequence[DailyBar], day: date) -> DailyBar | None:
    return next((bar for bar in reversed(bars) if bar.bar_date <= day), None)


def _return_pct(bars: Sequence[DailyBar], end: DailyBar, months: int) -> Decimal | None:
    base = _close_on_or_before(bars, months_back(end.bar_date, months))
    if base is None:
        return None
    return (end.close / base.close - 1) * _HUNDRED


def _variables(
    bars: Sequence[DailyBar], benchmark: Sequence[DailyBar]
) -> tuple[dict[SignalVariable, tuple[Decimal | None, str | None]], Decimal | None, date | None]:
    """Raw values (unrounded) or a reason code per variable, the C1 support and SPY date."""
    last = bars[-1]
    close = last.close
    year = bars[-YEAR_BARS:]
    full_year = len(bars) >= YEAR_BARS
    out: dict[SignalVariable, tuple[Decimal | None, str | None]] = {}
    support = benchmark_as_of = None
    with localcontext() as context:
        context.prec = 60
        # A1
        if not full_year:
            out["A1"] = (None, "short_history")
        else:
            high, low = max(b.high for b in year), min(b.low for b in year)
            out["A1"] = (
                (None, "flat_range")
                if high == low
                else ((close - low) / (high - low) * _HUNDRED, None)
            )
        # A3
        average = sma(bars, SMA_WINDOW)
        out["A3"] = (
            (None, "short_history") if average is None else ((close / average - 1) * _HUNDRED, None)
        )
        # B1
        own = _return_pct(bars, last, RETURN_MONTHS)
        spy_end = _close_on_or_before(benchmark, last.bar_date)
        if own is None:
            out["B1"] = (None, "short_history")
        elif spy_end is None:
            out["B1"] = (None, "no_benchmark")
        elif spy_end.bar_date != last.bar_date:
            out["B1"] = (None, "benchmark_not_aligned")
        else:
            spy = _return_pct(benchmark, spy_end, RETURN_MONTHS)
            benchmark_as_of = spy_end.bar_date
            out["B1"] = (None, "benchmark_short_history") if spy is None else (own - spy, None)
        # B2
        if not full_year:
            out["B2"] = (None, "short_history")
        else:
            year_avg = sum((b.volume for b in year), Decimal(0)) / YEAR_BARS
            recent = bars[-RECENT_VOLUME_BARS:]
            recent_avg = sum((b.volume for b in recent), Decimal(0)) / len(recent)
            out["B2"] = (None, "zero_volume") if year_avg == 0 else (recent_avg / year_avg, None)
        # C1
        if not full_year:
            out["C1"] = (None, "short_history")
        else:
            supports = swing_levels(year, close).supports
            if supports:
                support = supports[0].price
                out["C1"] = ((close - support) / close * _HUNDRED, None)
            else:
                out["C1"] = (None, "no_support")
    return out, support, benchmark_as_of


def _buy_verdict(total: Decimal, new_low: bool) -> str:
    if total >= BUY_CANDIDATE_AT:
        return "watch" if new_low else "buy_candidate"
    return "watch" if total >= WATCH_AT else "none"


def score_signal(
    bars: Sequence[DailyBar],
    benchmark: Sequence[DailyBar],
    today: date,
    weights: Mapping[SignalVariable, int] = DEFAULT_WEIGHTS,
) -> SignalScore:
    """Scores for one ticker as of its last bar. `bars`/`benchmark` oldest first (SPY bars)."""
    if not bars:
        raise ValueError("No daily bars")
    last = bars[-1]
    raws, support, benchmark_as_of = _variables(bars, benchmark)
    variables = []
    for key in VARIABLES:
        raw, reason = raws[key]
        if raw is not None:
            step = _RATIO if key == "B2" else _PCT
            variables.append(
                VariableScore(
                    key=key, raw=_q(raw, step), score=scale(key, raw), weight=weights[key]
                )
            )
        elif reason == "no_support":
            variables.append(
                VariableScore(
                    key=key, raw=None, score=Decimal("0.0"), weight=weights[key], reason=reason
                )
            )
        else:
            variables.append(
                VariableScore(key=key, raw=None, score=None, weight=weights[key], reason=reason)
            )
    by_key = {v.key: v for v in variables}

    new_low = None
    if len(bars) >= YEAR_BARS:
        year_low = min(b.low for b in bars[-YEAR_BARS:])
        new_low = min(b.low for b in bars[-NEW_LOW_BARS:]) <= year_low

    buy_score = buy_verdict = None
    if all(v.score is not None for v in variables):
        with localcontext() as context:
            context.prec = 60
            weighted = sum((v.score * v.weight for v in variables), Decimal(0)) / _HUNDRED
        buy_score = _q(weighted, _SCORE)
        buy_verdict = _buy_verdict(buy_score, bool(new_low))

    sell_score = sell_verdict = None
    a1, a3 = by_key["A1"].score, by_key["A3"].score
    if a1 is not None and a3 is not None:
        sell_score = _q((_HUNDRED - a1 + _HUNDRED - a3) / 2, _SCORE)
        sell_verdict = "sell_review" if sell_score >= SELL_REVIEW_AT else "none"

    warnings = []
    if (today - last.bar_date).days > STALE_AFTER_DAYS:
        warnings.append("stale_bars")
    return SignalScore(
        ticker=last.ticker,
        as_of=last.bar_date,
        close=last.close,
        variables=variables,
        buy_score=buy_score,
        buy_verdict=buy_verdict,
        new_low=new_low,
        sell_score=sell_score,
        sell_verdict=sell_verdict,
        support_price=support,
        benchmark_as_of=benchmark_as_of,
        warnings=warnings,
    )
