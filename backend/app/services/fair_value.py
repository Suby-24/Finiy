"""What the current price assumes, and the price range filed earnings support.

Rules: docs/done/fair-value-draft.md section 27. Reference values from past filings, not a buy price
and not a forecast. All arithmetic is Decimal; no storage and no network.
"""

from decimal import ROUND_HALF_UP
from decimal import Decimal as D

from app.services.fair_value_inputs import VERSION as INPUT_VERSION

VERSION = "1"
DISCOUNT = D("0.09")
TAIL_GROWTH = {"sound": D("0.03"), "peak": D(0)}  # yearly growth after year 5
RATIOS = {  # earnings five years later / now: 20th, 50th and 80th percentile
    "sound": (D("0.93"), D("1.54"), D("2.39")),
    "peak": (D("0.27"), D("1.10"), D("2.01")),
}
PEAK = D("1.3")  # margin against the company's own five-year average
CYCLE = D(2)  # above this the peak record says nothing useful, so no value is given
INTEREST_COVER = 3
YEARS = 5
MIN_YEARS = 3
UTILITIES = range(4900, 5000)  # regulated returns do not fit these rules
AMORTIZATION_KEPT = D("0.85")  # after 15% tax, as in the study behind RATIOS
DEFAULT_TAX, MAX_TAX = D("0.21"), D("0.35")
RETURN_LIMITS = (D("0.10"), D("0.50"))
RATIO_LIMITS = (D("0.01"), D(60))
# Every observation behind RATIOS: SEC filings, fiscal years 2012-2021, companies still listed.
HISTORY = {
    "sound": (
        "-3.674 -2.529 -1.822 -1.469 -0.999 -0.379 -0.276 -0.247 0.301 0.305 0.317 0.396 "
        "0.456 0.463 0.571 0.645 0.656 0.739 0.752 0.773 0.920 0.921 0.927 0.930 0.963 0.976 "
        "0.981 0.996 1.126 1.150 1.158 1.162 1.178 1.197 1.202 1.218 1.237 1.247 1.265 1.265 "
        "1.275 1.294 1.313 1.321 1.326 1.346 1.372 1.374 1.399 1.412 1.428 1.445 1.464 1.476 "
        "1.487 1.491 1.505 1.533 1.538 1.540 1.567 1.569 1.575 1.614 1.665 1.665 1.666 1.689 "
        "1.699 1.734 1.862 1.892 1.898 1.916 1.926 1.979 1.986 1.992 1.993 2.081 2.095 2.118 "
        "2.123 2.227 2.273 2.278 2.280 2.283 2.286 2.323 2.326 2.336 2.388 2.410 2.471 2.536 "
        "2.558 2.563 2.593 2.607 2.655 2.661 2.662 2.718 2.743 2.787 2.791 2.801 2.833 2.872 "
        "2.963 2.963 3.054 3.068 3.317 3.559"
    ),
    "peak": (
        "-10.238 -8.222 -0.421 0.100 0.270 0.322 0.489 0.581 0.931 1.005 1.093 1.109 1.362 "
        "1.583 1.726 1.918 1.959 2.007 2.038 2.258 3.813 4.408"
    ),
}
HISTORY = {k: tuple(D(x) for x in v.split()) for k, v in HISTORY.items()}
HISTORY_FIRMS = {"sound": 21, "peak": 13}
# Section 29: sound companies priced above the middle value that later closed at or below it.
REACHED = ((D(20), 12, 15), (D(40), 10, 25), (D(100), 2, 29))  # (fall needed up to %, hits, cases)
# Heavy investment (section 23)
HEAVY_VS_DEPRECIATION, HEAVY_VS_REVENUE = D("1.5"), D("0.1")
ASSET_LIFE = 6

REASONS = {
    "refresh": "이전 형식으로 저장된 자료입니다. 재무 갱신이 필요합니다.",
    "utility": "전력·가스·수도처럼 요금이 규제되는 업종은 계산하지 않습니다.",
    "years": "연간 자료가 3개 미만이라 계산하지 않습니다.",
    "missing": "계산에 필요한 공시 항목이 없어 계산하지 않습니다.",
    "loss": "현재 본업에서 돈을 벌고 있지 않아 계산하지 않습니다.",
    "no_cash": "최근 5년 이익이 현금으로 남지 않아 계산하지 않습니다.",
    "history": "최근 5년 합계로 이익이 남지 않아 비교할 기준이 없습니다.",
    "cycle": "이익률이 5년 평균의 2배를 넘어 호황 정점일 수 있어 계산하지 않습니다.",
    "shares": "복수 종목 코드 또는 주식분할로 주당 기준 확인이 필요해 계산하지 않습니다.",
}


def _q(value, places="0.01"):
    return None if value is None else str(value.quantize(D(places), rounding=ROUND_HALF_UP))


def _numbers(row):
    return {k: D(v) if v is not None else None for k, v in row.items() if k not in _LABELS}


_LABELS = ("end", "filed", "complete")


def present_value(earnings, ratio, return_on_capital, tail_growth):
    """Discounted cash per share: earnings reach `ratio` in five years, then grow at the tail rate.

    Growth has to be paid for: growth / return on capital of each year's earnings is reinvested.
    """
    growth = ratio ** (D(1) / YEARS) - 1

    def paid_out(rate):
        return 1 - rate / max(return_on_capital, rate) if rate > 0 else D(1)

    total = D(0)
    for year in range(1, YEARS + 1):
        earnings *= 1 + growth
        total += earnings * paid_out(growth) / (1 + DISCOUNT) ** year
    after = earnings * (1 + tail_growth) * paid_out(tail_growth) / (DISCOUNT - tail_growth)
    return total + after / (1 + DISCOUNT) ** YEARS


def required_ratio(price, earnings, return_on_capital, tail_growth):
    """Five-year earnings ratio at which present_value equals the price; None outside the limits."""
    low, high = RATIO_LIMITS

    def value(ratio):
        return present_value(earnings, ratio, return_on_capital, tail_growth)

    if not value(low) <= price <= value(high):
        return None
    for _ in range(50):
        middle = (low + high) / 2
        if value(middle) < price:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def _core(row):
    """Operating profit after interest and tax: leaves out investment gains."""
    operating, net, tax = row["operating_income"], row["net_income"], row["tax"]
    if operating is None:
        return None
    rate = DEFAULT_TAX
    if tax is not None and net is not None and net + tax > 0:
        rate = min(MAX_TAX, max(D(0), tax / (net + tax)))
    return (operating - (row["interest"] or 0)) * (1 - rate)


def _amortization(row):
    return (row["amortization"] or 0) * AMORTIZATION_KEPT


def _upkeep_cash(row):
    """Operating cash left after replacing worn-out assets; growth investment is not deducted."""
    cash, capex, worn = row["operating_cash_flow"], row["capex"], row["depreciation"]
    return None if None in (cash, capex, worn) else cash - min(capex, worn)


def _last_four_quarters(annual, quarter):
    if not quarter:
        return annual
    changes = _numbers(quarter)
    out = dict(annual, shares=changes["shares"])
    for key, change in changes.items():
        if key == "shares":
            continue
        if annual[key] is not None and change is not None:
            out[key] = annual[key] + change
        elif key == "tax":
            out[key] = None  # half a year of tax would distort the rate
    return out


def _check(key, values):
    known = [v for v in values if v is not None]
    passed = all(v > 0 for v in known) if len(known) >= MIN_YEARS else None
    return {"key": key, "passed": passed, "detail": f"{sum(v > 0 for v in known)}/{len(known)}"}


def _checks(years):
    latest = years[0]
    interest = {
        "key": "interest",
        "passed": True,
        "detail": None,
    }  # none filed
    if latest["interest"] and latest["interest"] > 0:
        cover = (latest["operating_income"] or 0) / latest["interest"]
        interest |= {"passed": cover >= INTEREST_COVER, "detail": _q(cover, "0.1")}
    return [
        _check("operating", [y["operating_income"] for y in years]),
        _check("cash", [_upkeep_cash(y) for y in years]),
        interest,
    ]


def _sales(rows):
    pairs = [
        (a["revenue"], b["revenue"])
        for a, b in zip(rows, rows[1:], strict=False)
        if a["revenue"] is not None and b["revenue"] is not None
    ]
    return {"grew": sum(a > b for a, b in pairs), "years": len(pairs)}


def _return_on_capital(latest, balance):
    equity = balance["equity"]
    if equity is None:
        return None
    capital = equity + (balance["debt"] or 0)
    capital -= (balance["goodwill"] or 0) + (balance["intangibles"] or 0)
    low, high = RETURN_LIMITS
    if capital <= 0:
        return high
    return min(high, max(low, (_core(latest) + _amortization(latest)) / capital))


def _investment(flows):
    capex, worn, sales = flows["capex"], flows["depreciation"], flows["revenue"]
    if not worn or not sales or capex is None:
        return None
    if capex < worn * HEAVY_VS_DEPRECIATION or capex < sales * HEAVY_VS_REVENUE:
        return None
    extra = capex - worn
    needed = extra * (DISCOUNT / AMORTIZATION_KEPT + D(1) / ASSET_LIFE)
    operating, cash = flows["operating_income"], flows["operating_cash_flow"]
    return {
        "extra": _q(extra, "1"),
        "needed_profit": _q(needed, "1"),
        "needed_pct": _q(needed / operating * 100, "0.1") if operating > 0 else None,
        "capex_to_cash_pct": _q(capex / cash * 100, "0.1") if cash and cash > 0 else None,
    }


def _result(status, reason=None, **found):
    empty = dict.fromkeys(
        "state basis checks sales margin range position other expectation reach investment".split()
    )
    return {"version": VERSION, "status": status, "reason": reason} | empty | found


def held(reason, **found):
    return _result("held", REASONS[reason], **found)


def usable(inputs):
    """False for companies stored before these figures were collected, or in an older format."""
    return bool(inputs) and inputs.get("version") == INPUT_VERSION


def basis_end(inputs):
    """Balance date of the share count and earnings in use."""
    quarter = inputs["quarter"]
    return quarter["end"] if quarter and quarter["complete"] else inputs["years"][0]["end"]


def evaluate(inputs, price=None):
    if not usable(inputs):
        return held("refresh")
    if inputs["sic"] in UTILITIES:
        return held("utility")
    if len(inputs["years"]) < MIN_YEARS:
        return held("years")
    rows = [_numbers(y) for y in inputs["years"]]
    years, latest = rows[:YEARS], rows[0]
    if None in (latest[k] for k in ("revenue", "net_income", "operating_income", "shares")):
        return held("missing")
    if latest["revenue"] <= 0:
        return held("missing")
    quarter = inputs["quarter"] if inputs["quarter"] and inputs["quarter"]["complete"] else None
    flows = _last_four_quarters(latest, quarter)

    backed = [
        (y["net_income"], cash)
        for y in years
        if (cash := _upkeep_cash(y)) is not None and y["net_income"] is not None
    ]
    margins = [
        (_core(y) + _amortization(y)) / y["revenue"]
        for y in years
        if _core(y) is not None and y["revenue"]
    ]
    return_on_capital = _return_on_capital(latest, _numbers(inputs["balance"]))
    if len(backed) < MIN_YEARS or len(margins) < MIN_YEARS or return_on_capital is None:
        return held("missing")
    profit = sum(net for net, _ in backed)
    cash_ratio = (
        min(D(1), max(D(0), sum(cash for _, cash in backed) / profit)) if profit > 0 else None
    )
    shares = flows["shares"]
    before_cash = min(_core(flows), flows["net_income"]) + _amortization(flows)
    earnings = before_cash / shares * cash_ratio if cash_ratio is not None else None
    left = (
        None
        if None in (flows["operating_cash_flow"], flows["capex"])
        else (flows["operating_cash_flow"] - flows["capex"]) / shares
    )
    average = sum(margins) / len(margins)
    margin = before_cash / flows["revenue"]
    checks = _checks(years)
    found = {
        "basis": {
            "end": basis_end(inputs),
            "quarters": quarter is not None,
            "eps": _q(flows["net_income"] / shares),
            "earnings": _q(earnings),
            "cash_ratio": _q(cash_ratio),
            "free_cash": _q(left),
        },
        "checks": checks,
        "sales": _sales(rows),
        "margin": {"now": _q(margin * 100, "0.1"), "average": _q(average * 100, "0.1")},
        "investment": _investment(flows),
    }
    if before_cash <= 0:
        return held("loss", **found)
    if cash_ratio is None or average <= 0:
        return held("history", **found)
    if cash_ratio == 0:
        return held("no_cash", **found)
    if margin > average * CYCLE:
        return held("cycle", **found)

    found["other"] = {"current": _q(earnings / DISCOUNT), "weaker": None}
    if margin >= average * PEAK:
        state = "peak"
    elif all(c["passed"] for c in checks):
        state = "sound"
    else:
        return _result("current_only", state="weak", **found)

    tail = TAIL_GROWTH[state]
    weaker, middle, stronger = (
        present_value(earnings, ratio, return_on_capital, tail) for ratio in RATIOS[state]
    )
    found["other"]["weaker"] = _q(weaker)
    found["range"] = {"low": _q(middle), "high": _q(stronger)}
    if price is not None:
        found["position"] = _position(price, middle, stronger)
        ratio = required_ratio(price, earnings, return_on_capital, tail)
        if ratio is not None:
            found["expectation"] = {
                "ratio": _q(ratio),
                "reached": sum(x >= ratio for x in HISTORY[state]),
                "total": len(HISTORY[state]),
                "firms": HISTORY_FIRMS[state],
                "discount_pct": _q(DISCOUNT * 100, "1"),
                "growth_after_pct": _q(tail * 100, "1"),
            }
        if state == "sound" and price > middle:
            fall = (1 - middle / price) * 100
            _, reached, total = next(r for r in REACHED if fall <= r[0])
            found["reach"] = {"fall_pct": _q(-fall, "0.1"), "reached": reached, "total": total}
    return _result("ok", state=state, **found)


def _position(price, low, high):
    if low <= price <= high:
        return {"place": "inside", "gap_pct": None}
    place, edge = ("below", low) if price < low else ("above", high)
    return {"place": place, "gap_pct": _q((price / edge - 1) * 100, "0.1")}
