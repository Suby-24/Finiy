"""What Gemini may read from a tool result (docs/agent-loop-context-draft.md, section 6).

Only annual figures the company filed with the SEC, picked from fixed lists, so a new field in a
result never leaves the computer by itself. Prices, ratios built on prices, scores, warnings and
whether the user holds the stock are left out. Every value carries its unit: with bare numbers the
model wrote a wrong unit in a live check. Year-over-year changes and the operating costs that are
not listed are calculated here because the model is told not to calculate.
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

MAX_YEARS = 5
CHANGE = "전년 대비 증감"
OTHER_COSTS = "그 밖의 영업비용"

_AMOUNTS = {
    "revenue": "매출",
    "gross_profit": "매출총이익",
    "research_expense": "연구개발비",
    "operating_income": "영업이익",
    "net_income": "순이익",
    "operating_cash_flow": "영업현금흐름",
    "capex": "설비투자",
    "total_assets": "총자산",
    "total_liabilities": "총부채",
    "equity": "자기자본",
    "current_assets": "유동자산",
    "current_liabilities": "유동부채",
}
_PERCENTS = {
    "revenue_growth": "매출 성장률",
    "operating_income_growth": "영업이익 성장률",
    "diluted_eps_growth": "희석 EPS 성장률",
    "operating_margin": "영업이익률",
    "roe": "ROE",
    "roa": "ROA",
    "debt_ratio": "부채비율",
    "current_ratio": "유동비율",
    "fcf_margin": "FCF 이익률",
}


def _round(value: Decimal, places: str) -> Decimal:
    return value.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def amount(value: str) -> str:
    """Dollars as 억 달러 with one decimal, or as 만 달러 below that."""
    dollars = Decimal(value)
    if abs(dollars) >= 100_000_000:
        return f"{_round(dollars / 100_000_000, '0.1')}억 달러"
    if abs(dollars) >= 10_000:
        return f"{_round(dollars / 10_000, '1')}만 달러"
    return f"{_round(dollars, '1')}달러"


def _change(now: str, before: str) -> str:
    """Signed change, from the filed values rather than the rounded ones."""
    change = Decimal(now) - Decimal(before)
    return ("+" if change > 0 else "") + amount(str(change))


def _other_costs(values: dict) -> str | None:
    """Operating costs below gross profit, other than research when the filing lists it."""
    gross, operating = values.get("gross_profit"), values.get("operating_income")
    if gross is None or operating is None:
        return None
    return str(Decimal(gross) - Decimal(values.get("research_expense") or 0) - Decimal(operating))


def _consecutive(year: dict, previous: dict) -> bool:
    """Whether the fiscal years are next to each other (the same range as the growth rates)."""
    days = (date.fromisoformat(year["end"]) - date.fromisoformat(previous["end"])).days
    return 350 <= days <= 381


def _years(ticker: str, data: dict | None, pick) -> dict:
    if not data:
        return {"status": "no_data", "ticker": ticker}
    years = data["years"][:MAX_YEARS]  # newest first
    return {
        "status": "ok",
        "ticker": ticker,
        "years": [
            {"결산일": year["end"], "공시일": year["filed"], **pick(year, previous)}
            for year, previous in zip(years, [*years[1:], None], strict=True)
        ],
    }


def ratios_digest(ticker: str, data: dict | None) -> dict:
    def pick(year: dict, _: dict | None) -> dict:
        metrics, states = year["metrics"], year["states"]
        found = {}
        for key, label in _PERCENTS.items():
            if metrics.get(key) is not None:
                found[label] = f"{metrics[key]}%"
            elif key in states:  # a fixed phrase such as 적자 전환
                found[label] = states[key]
        if metrics.get("fcf") is not None:
            found["FCF"] = amount(metrics["fcf"])
        return found

    return _years(ticker, data, pick)


def statements_digest(ticker: str, data: dict | None) -> dict:
    def filed(year: dict) -> dict[str, str]:
        amounts = {label: year["values"].get(key) for key, label in _AMOUNTS.items()}
        amounts[OTHER_COSTS] = _other_costs(year["values"])
        amounts["FCF"] = year["metrics"].get("fcf")
        return {label: value for label, value in amounts.items() if value is not None}

    def pick(year: dict, previous: dict | None) -> dict:
        now = filed(year)
        found: dict = {label: amount(value) for label, value in now.items()}
        if year["values"].get("diluted_eps") is not None:
            found["희석 EPS"] = f"{year['values']['diluted_eps']}달러"
        if previous and _consecutive(year, previous):
            # EPS is left out: a stock split would make the change meaningless.
            before = filed(previous)
            if ("연구개발비" in now) != ("연구개발비" in before):
                before.pop(OTHER_COSTS, None)  # research is inside it in one year only
            found[CHANGE] = {
                label: _change(value, before[label])
                for label, value in now.items()
                if label in before
            }
        return found

    return _years(ticker, data, pick)
