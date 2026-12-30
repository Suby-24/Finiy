from datetime import UTC, date, datetime
from decimal import Decimal as D

from app.services.chart_indicators import analyze
from app.services.daily_bars import eastern_date, latest_close, load_bars
from app.services.fair_value import REASONS, basis_end, evaluate, held, usable
from app.services.financial_metrics import compute
from app.services.financial_score import score
from app.services.financial_store import load
from app.services.market_cache import latest_price

STALE_EARNINGS_DAYS = 200


def _market_levels(cfg, ticker):
    """Nearest support and resistance from stored daily bars; never part of the value itself."""
    today = eastern_date(datetime.now(UTC))
    bars = load_bars(cfg.market_db, ticker)
    if not bars:
        return None
    analysis = analyze(bars, "1y", today)
    swing = analysis.swing
    return {
        "as_of": analysis.as_of.isoformat(),
        "support": str(swing.supports[0].price) if swing.supports else None,
        "resistance": str(swing.resistances[0].price) if swing.resistances else None,
    }


def _finances(years, reason):
    """Plain facts from the stored annual filings, for companies whose price is not interpreted."""
    latest = years[0]

    def positive(values):
        known = [D(v) > 0 for v in values if v is not None]
        return {"good": sum(known), "years": len(known)}

    operating, cash = latest["values"]["operating_income"], latest["metrics"]["fcf"]
    if reason == REASONS["loss"]:
        verdict = "losing"
    elif reason == REASONS["cycle"]:
        verdict = "cycle"
    elif operating is None:
        verdict = None
    elif D(operating) <= 0:
        verdict = "losing"
    elif cash is None:
        verdict = "earning"
    else:
        verdict = "earning_cash" if D(cash) > 0 else "earning_no_cash"
    return {
        "end": latest["end"],
        "verdict": verdict,
        "operating": positive(y["values"]["operating_income"] for y in years),
        "cash": positive(y["metrics"]["fcf"] for y in years),
        "revenue_growth": latest["metrics"]["revenue_growth"],
    }


def _fair_value(cfg, data, inputs, quote):
    warnings = []
    price = quote.price if quote else None
    if not usable(inputs):
        result = held("refresh")
    elif data["multiple_classes"] or any(x > basis_end(inputs) for x in data["splits"]):
        # Totals still describe the business; only figures per share are unreliable.
        result = evaluate(inputs)
        kept = {k: result[k] for k in ("checks", "sales", "margin", "investment")}
        if result["status"] == "held":
            result |= {"basis": None}
        else:
            result = held("shares", **kept)
    else:
        if quote and quote.price_date.isoformat() < basis_end(inputs):
            price = None  # may be on another split basis
            warnings.append("주가가 실적 기준일보다 오래되어 비교하지 않았습니다.")
        result = evaluate(inputs, price)
    basis = result["basis"]
    if basis:
        if (date.today() - date.fromisoformat(basis["end"])).days > STALE_EARNINGS_DAYS:
            warnings.append("이익 기준일이 200일 넘게 지났습니다.")
        if inputs["quarter"] and not basis["quarters"]:
            warnings.append("최근 분기 자료가 부족해 연간 이익으로 계산했습니다.")
    if result["state"] == "peak":
        warnings.append("이익률이 평소보다 높은 기업의 과거 기록은 표본이 적어 참고만 하세요.")
    return result | {
        "price": str(price) if price is not None else None,
        "price_date": quote.price_date.isoformat() if price is not None else None,
        "market": _market_levels(cfg, data["ticker"]) if result["status"] != "held" else None,
        "finances": (
            _finances(data["years"], result["reason"]) if result["status"] == "held" else None
        ),
        "warnings": warnings,
    }


def _quote(cfg, ticker):
    """Newer of the stored price and the last daily close; the stored price wins a tie."""
    stored, bar = latest_price(cfg.market_db, ticker), latest_close(cfg.market_db, ticker)
    if stored and bar:
        return bar if bar.price_date > stored.price_date else stored
    return stored or bar


def report(cfg, ticker):
    data = load(cfg.financial_db, ticker)
    if not data:
        return None
    return build_report(cfg, data, _quote(cfg, ticker))


def build_report(cfg, data, q):
    """Calculate from a fresh financial snapshot and the caller's chosen quote."""
    inputs = data.pop("fair_value_inputs", None)
    years = data["years"]
    warnings = []
    price = None
    split = data["splits"]
    if not q:
        warnings.append(
            "저장된 주가와 일봉이 없어 가치평가 배수를 계산하지 않았습니다. "
            "기술적 분석 탭에서 일봉을 받으세요."
        )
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
        fair_value=_fair_value(cfg, data, inputs, q),
        warnings=warnings,
        price=str(q.price) if q else None,
        price_date=q.price_date.isoformat() if q else None,
        price_source=q.source if q else None,
    )
