"""Fundamental quality and price scores from annual 10-K metrics.

Rules: docs/done/financial-score-draft.md.

Finiy's own unvalidated yardstick: not a fair value, a forecast or a trading signal.
"""

from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from statistics import median
from typing import NamedTuple

SCALE = (0, 25, 50, 75, 100)
LATEST, LONG_TERM = D("0.6"), D("0.4")
MIN_YEARS = 3
MIN_COVERAGE = 80
STRONG, WEAK = 75, 25
TOP = 3
STATE_SCORES = {"흑자 전환": 60, "손익분기": 30, "적자 전환": 0, "적자 지속": 0}
AREA_LABELS = {
    "growth": "성장",
    "profitability": "수익성",
    "stability": "안정성",
    "cash": "현금",
    "price": "가격",
}


class Rule(NamedTuple):
    key: str
    label: str
    axis: str  # "quality" | "price"
    area: str
    weight: int
    bounds: tuple[int, ...]  # empty for fcf_persistence
    higher_is_better: bool
    long_term: bool


RULES = (
    Rule("revenue_growth", "매출 성장률", "quality", "growth", 8, (-10, 0, 5, 10, 15), True, True),
    Rule(
        "operating_income_growth",
        "영업이익 성장률",
        "quality",
        "growth",
        6,
        (-10, 0, 5, 10, 20),
        True,
        True,
    ),
    Rule(
        "diluted_eps_growth",
        "희석 EPS 성장률",
        "quality",
        "growth",
        6,
        (-10, 0, 5, 10, 20),
        True,
        True,
    ),
    Rule(
        "operating_margin",
        "영업이익률",
        "quality",
        "profitability",
        15,
        (0, 10, 15, 20, 30),
        True,
        True,
    ),
    Rule("roa", "ROA", "quality", "profitability", 10, (0, 3, 6, 10, 15), True, True),
    Rule(
        "debt_ratio", "부채비율", "quality", "stability", 8, (50, 100, 150, 200, 300), False, False
    ),
    Rule(
        "current_ratio",
        "유동비율",
        "quality",
        "stability",
        7,
        (70, 100, 120, 150, 200),
        True,
        False,
    ),
    Rule("fcf_persistence", "FCF 지속성", "quality", "cash", 10, (), True, False),
    Rule("fcf_margin", "FCF 마진", "quality", "cash", 10, (0, 10, 15, 20, 25), True, True),
    Rule("per", "PER", "price", "price", 9, (10, 15, 20, 30, 40), False, False),
    Rule("pbr", "PBR", "price", "price", 2, (1, 2, 3, 5, 10), False, False),
    Rule("p_fcf", "P/FCF", "price", "price", 9, (10, 15, 20, 30, 40), False, False),
)


def interpolate(value: D, bounds: tuple[int, ...], higher_is_better: bool) -> D:
    points = SCALE if higher_is_better else SCALE[::-1]
    if value <= bounds[0]:
        return D(points[0])
    for i in range(1, len(bounds)):
        if value <= bounds[i]:
            share = (value - bounds[i - 1]) / (bounds[i] - bounds[i - 1])
            return points[i - 1] + (points[i] - points[i - 1]) * share
    return D(points[-1])


def _one_decimal(value):
    return None if value is None else str(value.quantize(D("0.1"), rounding=ROUND_HALF_UP))


def _raw(year, key):
    value = year["values"].get(key)
    return None if value is None else D(value)


def _year_score(rule, year):
    value = year["metrics"][rule.key]
    if value is not None:
        return interpolate(D(value), rule.bounds, rule.higher_is_better)
    state = STATE_SCORES.get(year["states"].get(rule.key))
    return None if state is None else D(state)


def _nonpositive(rule, year, price_usable):
    """Why a ratio without a value is a real zero score rather than missing data."""
    equity = _raw(year, "equity")
    if rule.key == "debt_ratio":
        if equity is not None and equity <= 0 and _raw(year, "total_liabilities") is not None:
            return "자기자본 0 이하"
    elif rule.axis == "price" and price_usable:
        fcf = year["metrics"]["fcf"]
        base, reason = {
            "per": (_raw(year, "diluted_eps"), "EPS 0 이하"),
            "pbr": (equity, "자기자본 0 이하"),
            "p_fcf": (None if fcf is None else D(fcf), "FCF 0 이하"),
        }[rule.key]
        if base is not None and base <= 0:
            return reason
    return None


def _score_item(rule, years, price_usable):
    """(score or None, text for strengths and risks, note)."""
    latest = years[0]
    if rule.key == "fcf_persistence":
        fcfs = [D(y["metrics"]["fcf"]) for y in years if y["metrics"]["fcf"] is not None]
        if len(fcfs) < MIN_YEARS:
            return None, None, "유효 연도 3개 미만"
        positive = sum(x > 0 for x in fcfs)
        return D(100 * positive) / len(fcfs), f"{len(fcfs)}개년 중 {positive}개년 양수", None
    if rule.axis == "price" and not price_usable:
        return None, None, "사용 가능한 주가 없음"
    reason = _nonpositive(rule, latest, price_usable)
    if reason:
        return D(0), reason, reason
    state = latest["states"].get(rule.key)
    current = _year_score(rule, latest)
    if current is None:
        return None, None, state
    value = latest["metrics"][rule.key]
    text = state if value is None else value + ("배" if rule.axis == "price" else "%")
    if not rule.long_term:
        return current, text, state
    scores = [s for s in (_year_score(rule, y) for y in years) if s is not None]
    if len(scores) < MIN_YEARS:
        return current, text, " · ".join(x for x in (state, "장기 자료 부족") if x)
    return current * LATEST + median(scores) * LONG_TERM, text, state


def _weighted(pairs):
    weight = sum(rule.weight for rule, _ in pairs)
    return sum(rule.weight * value for rule, value in pairs) / weight if weight else None


def _axis(axis, scores, price_usable):
    rules = [r for r in RULES if r.axis == axis]
    valid = [(r, scores[r.key]) for r in rules if scores[r.key] is not None]
    coverage = D(100 * sum(r.weight for r, _ in valid)) / sum(r.weight for r in rules)
    areas = {
        area: _weighted([(r, s) for r, s in valid if r.area == area])
        for area in dict.fromkeys(r.area for r in rules)
    }
    held = []
    if axis == "price" and not price_usable:
        held.append("사용 가능한 주가 없음")
    elif coverage < MIN_COVERAGE:
        held.append(f"충족도 {MIN_COVERAGE}% 미만")
    if axis == "quality":
        held += [AREA_LABELS[a] + " 영역 자료 없음" for a, s in areas.items() if s is None]
    return dict(
        score=None if held else _one_decimal(_weighted(valid)),
        coverage=_one_decimal(coverage),
        held_reasons=held,
        missing=[r.key for r in rules if scores[r.key] is None],
        areas={area: _one_decimal(s) for area, s in areas.items()},
    )


def score(years: list[dict], price_usable: bool) -> dict:
    """years: newest first, at most five, each with values, metrics and states."""
    results = {r.key: _score_item(r, years, price_usable) for r in RULES}
    scores = {key: result[0] for key, result in results.items()}
    known = [r for r in RULES if scores[r.key] is not None]
    # sorted() is stable, so ties keep the RULES order.
    strong = sorted(
        (r for r in known if scores[r.key] >= STRONG), key=lambda r: -r.weight * scores[r.key]
    )
    weak = sorted(
        (r for r in known if scores[r.key] <= WEAK), key=lambda r: -r.weight * (100 - scores[r.key])
    )
    equity = _raw(years[0], "equity")
    impaired = ["자본잠식 (자기자본 0 이하)"] if equity is not None and equity <= 0 else []
    return dict(
        version="v1",
        quality=_axis("quality", scores, price_usable),
        price=_axis("price", scores, price_usable),
        items=[
            dict(
                key=r.key,
                axis=r.axis,
                area=r.area,
                weight=r.weight,
                score=_one_decimal(scores[r.key]),
                note=results[r.key][2],
            )
            for r in RULES
        ],
        strengths=[f"{r.label} {results[r.key][1]}" for r in strong[:TOP]],
        risks=impaired + [f"{r.label} {results[r.key][1]}" for r in weak[:TOP]],
    )
