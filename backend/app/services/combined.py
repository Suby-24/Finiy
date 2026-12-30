"""Read-only candidate screening. No orders or changes to the underlying signals."""

from datetime import UTC, date, datetime
from decimal import Decimal

from app.config import Settings
from app.schemas.signal import SignalScore
from app.services.balance_store import load_balance
from app.services.daily_bars import BarClose, eastern_date, load_bars
from app.services.fair_value import usable
from app.services.financial_report import build_report
from app.services.financial_store import load
from app.services.signal_score import score_signal

QUALITY_MIN = 75
SIGNAL_MISSING = "종목과 SPY의 일봉이 충분한지 확인하세요."  # about the buy signal only


def deterioration(years) -> tuple[str, list[str], list[str]]:
    """Worsening annual financials: (state, what got worse, what could not be checked).

    "unknown" when nothing got worse but something could not be checked.
    """
    if len(years) < 2:
        return "unknown", [], ["연간 자료가 2개년 미만이라 재무 악화를 확인할 수 없습니다."]
    current, prior = years[:2]
    days = (date.fromisoformat(current["end"]) - date.fromisoformat(prior["end"])).days
    if not 350 <= days <= 381:
        return "unknown", [], ["연속된 두 회계연도의 자료가 필요합니다."]
    worse, missing = [], []
    for label, values, test in (
        (
            "영업이익",
            [y["values"].get("operating_income") for y in years[:2]],
            lambda now, prev: now < 0 <= prev,
        ),
        ("FCF", [y["metrics"]["fcf"] for y in years[:2]], lambda now, prev: now < 0 and prev < 0),
    ):
        if None in values:
            missing.append(f"{label} 자료가 부족해 악화 여부를 확인할 수 없습니다.")
        elif test(*map(Decimal, values)):
            worse.append(
                "연간 영업이익이 적자로 전환됐습니다."
                if label == "영업이익"
                else "FCF가 2년 연속 음수입니다."
            )
    return "hit" if worse else "unknown" if missing else "clear", worse, missing


def _warnings(years):
    _, worse, missing = deterioration(years)
    return worse + missing


def summarize(financial: dict | None, signal: SignalScore | None, filed: str | None, held: bool):
    years = financial["years"] if financial else []
    fair = financial["fair_value"] if financial else {}
    quality = financial["score"]["quality"]["score"] if financial else None
    candidate = Decimal(quality) >= QUALITY_MIN if quality is not None else None
    buy = signal.buy_verdict if signal else None
    conflict = buy == "buy_candidate" and signal.sell_verdict == "sell_review"
    before = bool(signal and filed and signal.as_of.isoformat() < filed)
    if before:
        verdict = "before_filing"
    elif candidate is None:
        verdict = "quality_missing"
    elif not candidate:
        verdict = "observe"
    elif held:
        verdict = "held"
    elif conflict:
        verdict = "conflict"
    elif buy is None:
        verdict = "signal_missing"
    else:
        verdict = {"buy_candidate": "review", "watch": "watch", "none": "wait"}[buy]

    warnings = _warnings(years) if years else ["재무 분석 탭에서 연간 공시를 갱신하세요."]
    if not signal:
        warnings.append("기술적 분석 탭에서 일봉을 받아 주세요.")
    elif buy is None:
        warnings.append(SIGNAL_MISSING)
    if signal and "stale_bars" in signal.warnings and (not financial or before):
        warnings.append("일봉이 오래됐습니다. 표시된 날짜 기준의 결과입니다.")
    if financial:
        if signal and not before:
            warnings.extend(financial["warnings"])
        warnings.extend(fair["warnings"])
        if quality is None:
            warnings.extend(financial["score"]["quality"]["held_reasons"])
        if fair["reason"]:
            warnings.append(fair["reason"])
    compare = signal is not None and not before
    return dict(
        verdict=verdict,
        quality=quality,
        candidate=candidate,
        held=held,
        annual_end=years[0]["end"] if years else None,
        filed=filed,
        earnings_end=(fair.get("basis") or {}).get("end"),
        as_of=signal.as_of if signal else None,
        close=str(signal.close) if signal else None,
        buy_score=str(signal.buy_score) if signal and signal.buy_score is not None else None,
        buy=buy,
        conflict=conflict,
        sell=signal.sell_verdict if held and signal else None,
        price_range=fair.get("range") if not before else None,
        position=(fair.get("position") or {}).get("place") if compare else None,
        price_score=financial["score"]["price"]["score"] if financial and compare else None,
        warnings=list(dict.fromkeys(warnings)),
    )


def analyze(cfg: Settings, ticker: str):
    bars = load_bars(cfg.market_db, ticker)
    signal = None
    if bars:
        benchmark = bars if ticker == "SPY" else load_bars(cfg.market_db, "SPY")
        signal = score_signal(bars, benchmark, eastern_date(datetime.now(UTC)))
    data = load(cfg.financial_db, ticker)
    financial = filed = None
    if data:
        filed = data["years"][0]["filed"]
        inputs = data.get("fair_value_inputs")
        quarter = inputs.get("quarter") if usable(inputs) else None
        if quarter and quarter["complete"]:
            filed = max(filed, quarter["filed"])
        quote = (
            BarClose(signal.as_of, signal.close)
            if signal and signal.as_of.isoformat() >= filed
            else None
        )
        financial = build_report(cfg, data, quote)
    balance = load_balance(cfg.balance_db)
    held = bool(balance and any(h.ticker == ticker for h in balance.holdings))
    return {"ticker": ticker, **summarize(financial, signal, filed, held)}
