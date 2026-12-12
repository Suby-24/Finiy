"""Volatility-based recommended caps on synthetic bars (not real prices)."""

import math
import random
import statistics
from decimal import Decimal as D

from app.services.recommended_limits import annual_volatility, recommend_limit
from tests.test_signal_score import make_bars


def _walk(n: int, sd: float, seed: int = 1) -> list[float]:
    r, p, out = random.Random(seed), 100.0, []
    for _ in range(n):
        p *= math.exp(r.gauss(0, sd))
        out.append(round(p, 2))
    return out


def test_volatility_matches_float_formula() -> None:
    bars = make_bars("AAA", _walk(300, 0.02))
    closes = [float(b.close) for b in bars[-253:]]
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    expected = statistics.stdev(rets) * math.sqrt(252)
    assert abs(float(annual_volatility(bars)) - expected) < 1e-9


def test_recommendation_and_clamps() -> None:
    r = recommend_limit("AAA", make_bars("AAA", _walk(300, 0.02)))
    sigma = float(r.sigma_pct) / 100
    assert r.recommended_pct == max(2, min(40, math.floor(3 / (sigma * 100) * 100)))
    calm = recommend_limit("CALM", make_bars("CALM", [100] * 300))
    assert calm.sigma_pct == D("0.00") and calm.recommended_pct == 40
    wild = recommend_limit("WILD", make_bars("WILD", _walk(300, 0.2)))
    assert wild.recommended_pct == 2


def test_short_history() -> None:
    r = recommend_limit("AAA", make_bars("AAA", [100] * 200))
    assert r.recommended_pct is None and r.reason == "short_history" and r.bars == 200
