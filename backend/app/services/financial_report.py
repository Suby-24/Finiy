from datetime import date
from decimal import Decimal as D

from app.services.financial_metrics import compute
from app.services.financial_score import score
from app.services.financial_store import load
from app.services.market_cache import latest_price


def report(cfg, ticker):
    data = load(cfg.financial_db, ticker)
    if not data:
        return None
    years = data["years"]
    q = latest_price(cfg.market_db, ticker)
    warnings = []
    price = None
    split = data["splits"]
    if not q:
        warnings.append("저장된 주가가 없어 가치평가 배수를 계산하지 않았습니다.")
    elif q.price_date.isoformat() < years[0]["filed"]:
        warnings.append("주가가 공시일보다 오래되었습니다.")
    elif data["multiple_classes"] or any(x > years[0]["end"] for x in split):
        warnings.append("복수 종목 코드 또는 주식분할로 주당 기준 확인이 필요합니다.")
    else:
        price = q.price
        if (date.today() - q.price_date).days > 7:
            warnings.append("주가 기준일이 7일 이상 지났습니다.")
    if (date.today() - date.fromisoformat(years[0]["end"])).days > 460:
        warnings.append("최근 결산일이 460일 이상 지났습니다.")
    for i, y in enumerate(years[:5]):
        prev = years[i + 1] if i + 1 < len(years) else None
        metrics, states = compute(y, prev, price if i == 0 else None)
        if prev and (
            any(prev["end"] < x <= y["end"] for x in split)
            or any("EPS" in issue for issue in prev["issues"] + y["issues"])
        ):
            metrics["diluted_eps_growth"] = None
            states["diluted_eps_growth"] = "분할 확인 필요"
        y.update(metrics=metrics, states=states)
    data["years"] = years[:5]
    summary = []
    latest = years[0]["metrics"]
    for k, label in [
        ("revenue_growth", "매출"),
        ("operating_income_growth", "영업이익"),
        ("diluted_eps_growth", "희석 EPS"),
    ]:
        if latest[k] is not None:
            summary.append(f"{label} 전년 대비 {D(latest[k]):+.2f}%")
        elif k in years[0]["states"]:
            summary.append(label + " · " + years[0]["states"][k])
    fcfs = [D(y["metrics"]["fcf"]) for y in data["years"] if y["metrics"]["fcf"] is not None]
    if fcfs:
        summary.append(f"FCF 양수 · 확인 가능한 {len(fcfs)}개년 중 {sum(x > 0 for x in fcfs)}개년")
    return dict(
        data,
        summary=summary,
        score=score(data["years"], price is not None),
        warnings=warnings,
        price=str(q.price) if q else None,
        price_date=q.price_date.isoformat() if q else None,
    )
