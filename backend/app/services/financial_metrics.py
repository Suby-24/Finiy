from datetime import date
from decimal import ROUND_HALF_UP
from decimal import Decimal as D


def number(x):
    return None if x is None else str(x.quantize(D(".01"), rounding=ROUND_HALF_UP))


def ratio(a, b, factor=100):
    return a * factor / b if a is not None and b is not None and b > 0 else None


def compute(year, prev=None, price=None):
    def get(row, k):
        v = row["values"].get(k) if row else None
        return D(v) if v is not None else None

    if (
        prev
        and not 350
        <= (date.fromisoformat(year["end"]) - date.fromisoformat(prev["end"])).days
        <= 381
    ):
        prev = None
    out = {}
    states = {}
    for k in ("revenue", "operating_income", "diluted_eps"):
        a, b = get(year, k), get(prev, k)
        key = k + "_growth"
        out[key] = None
        if a is None or b is None:
            continue
        if k != "revenue" and (a < 0 or b <= 0):
            states[key] = (
                "흑자 전환"
                if a > 0
                else "손익분기"
                if a == 0
                else "적자 전환"
                if b >= 0
                else "적자 지속"
            )
        elif b > 0:
            out[key] = ratio(a - b, b)
    sales = get(year, "revenue")
    eq, prior = get(year, "equity"), get(prev, "equity")
    avg = (eq + prior) / 2 if eq and eq > 0 and prior and prior > 0 else None
    assets, prior_assets = get(year, "total_assets"), get(prev, "total_assets")
    avg_assets = (
        (assets + prior_assets) / 2 if assets is not None and prior_assets is not None else None
    )
    cash, capex = get(year, "operating_cash_flow"), get(year, "capex")
    fcf = cash - capex if cash is not None and capex is not None and capex >= 0 else None
    shares = get(year, "shares_outstanding")
    market = price * shares if price and shares and shares > 0 else None
    out.update(
        operating_margin=ratio(get(year, "operating_income"), sales),
        roe=ratio(get(year, "net_income"), avg),
        roa=ratio(get(year, "net_income"), avg_assets),
        debt_ratio=ratio(get(year, "total_liabilities"), eq),
        current_ratio=ratio(get(year, "current_assets"), get(year, "current_liabilities")),
        fcf=fcf,
        fcf_margin=ratio(fcf, sales),
        per=ratio(price, get(year, "diluted_eps"), 1),
        pbr=ratio(market, eq, 1),
        p_fcf=ratio(market, fcf, 1),
    )
    return {k: number(v) for k, v in out.items()}, states
