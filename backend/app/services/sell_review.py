"""One opinion on selling a holding, from rules the user already set. No network, no LLM.

docs/done/sell-review-chat-draft.md (approved 2026-12-30). Four checks: support break, weight cap,
take-profit step, worsening financials (a warning only). Losses, the sell score, fair value and
news never change the opinion. The sentences are made here so that tests cover them.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, localcontext
from typing import Literal

from app.config import Settings
from app.schemas.balance import BalanceHolding, StoredBalance
from app.schemas.chart import DailyBar
from app.services.balance_store import load_balance
from app.services.chart_indicators import swing_levels
from app.services.combined import deterioration
from app.services.daily_bars import eastern_date
from app.services.financial_report import report as financial_report
from app.services.overview import rebalance_payload, report_payload
from app.services.profit_marks import (
    STAGE_PCT,
    Handled,
    handled_steps,
    holding_pnl_pct,
    stage_of,
    third_of,
)
from app.services.report_publish import load_finished_bars
from app.services.sell_price import recent_support_break, support_judgeable
from app.services.signal_score import YEAR_BARS
from app.services.tickers import normalize_ticker

State = Literal["hit", "clear", "unknown", "not_set"]
Opinion = Literal["sell_review", "trim_review", "check_financials", "pending", "none"]

STALE_DAYS = 7
HEADLINE: dict[Opinion, str] = {
    "sell_review": "매도를 검토할 기준에 걸렸습니다.",
    "trim_review": "일부 줄이는 것을 검토할 기준에 걸렸습니다.",
    "check_financials": "재무가 나빠진 점을 먼저 확인하세요.",
    "pending": "자료가 부족해 의견을 보류합니다.",
    "none": "지금 걸린 매도 기준은 없습니다.",
}
LABEL: dict[Opinion, str] = {
    "sell_review": "매도 검토",
    "trim_review": "일부 줄이기 검토",
    "check_financials": "재무 확인",
    "pending": "보류",
    "none": "걸린 기준 없음",
}
_ORDER = list(HEADLINE)
CHECK_NAME = {
    "support": "지지선",
    "weight": "비중 상한",
    "profit": "익절 단계",
    "financials": "재무",
}
ALWAYS_LEFT_OUT = ["최근 뉴스", "세금과 수수료", "판 돈의 사용 계획"]
_CENT = Decimal("0.01")


def decide(support: State, weight: State, profit: State, financials: State) -> Opinion:
    """The first rule that applies wins; every hit is still listed as a reason."""
    if support == "hit":
        return "sell_review"
    if "hit" in (weight, profit):
        return "trim_review"
    if financials == "hit":
        return "check_financials"
    if "unknown" in (support, profit):
        return "pending"
    return "none"


@dataclass
class _Check:
    """One rule's result. `data` goes to the screen, the texts are shown as they are."""

    state: State
    data: dict = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    clear: str | None = None
    changes_if: str | None = None
    missing: str | None = None  # why it could not be checked


def _q(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _usd(value: Decimal) -> str:
    return f"${value:,.2f}"


def _number(value: Decimal | str) -> str:
    """A limit as the user would write it: 30, not 30.00."""
    text = f"{Decimal(value):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _support(bars: Sequence[DailyBar], fresh: bool) -> _Check:
    if not bars:
        return _Check("unknown", missing="지지선: 저장된 일봉이 없음")
    if not fresh:
        return _Check("unknown", missing=f"지지선: 마지막 일봉이 {STALE_DAYS}일보다 오래됨")
    if not support_judgeable(bars):
        why = (
            f"일봉이 {YEAR_BARS + 1}거래일보다 적음"
            if len(bars) <= YEAR_BARS
            else "종가 아래에 지지선이 없음"
        )
        return _Check("unknown", missing=f"지지선: {why}")
    close = bars[-1].close
    found = recent_support_break(bars)
    if found:
        reason = (
            f"{found.break_date} 종가 {_usd(found.close)}가 "
            f"지지선 {_usd(found.support)} 아래로 마감"
        )
        if close >= found.support:
            reason += ". 현재 종가는 다시 그 지지선 이상"
        return _Check(
            "hit",
            {"break_date": found.break_date.isoformat(), "support": str(found.support)},
            [reason],
        )
    supports = swing_levels(bars[-YEAR_BARS:], close).supports
    nearest = supports[0].price if supports else None
    return _Check(
        "clear",
        {"next_support": str(nearest) if nearest is not None else None},
        clear="최근 5거래일 종가가 지지선 아래로 내려가지 않음",
        changes_if=f"종가가 {_usd(nearest)} 아래로 마감하면 매도 검토로 바뀜"
        if nearest is not None
        else None,
    )


def _profit(
    holding: BalanceHolding, bars: Sequence[DailyBar], fresh: bool, handled: Handled | None
) -> _Check:
    if not bars or not fresh:
        why = "저장된 일봉이 없음" if not bars else f"마지막 일봉이 {STALE_DAYS}일보다 오래됨"
        return _Check("unknown", missing=f"익절 단계: {why}")
    pnl = holding_pnl_pct(holding, bars[-1].close)
    if pnl is None:
        return _Check("unknown", missing="익절 단계: 평단가가 0이라 수익률을 계산할 수 없음")
    stage = stage_of(pnl)
    with localcontext() as context:
        context.prec = 60
        target = holding.average_cost * (1 + Decimal(STAGE_PCT * (stage + 1)) / 100)
        target = target.quantize(_CENT, rounding=ROUND_CEILING)
    shares = third_of(holding.quantity)
    done = handled.stage if handled else 0
    hit = stage > done
    check = _Check(
        "hit" if hit else "clear",
        {
            "pnl_pct": str(pnl),
            "stage": stage,
            "handled": done,
            "shares": shares if hit else None,
            "next_price": str(target),
        },
        changes_if=f"다음 익절 단계는 {_usd(target)}(+{STAGE_PCT * (stage + 1)}%)",
    )
    if hit:
        size = f"남은 주식의 1/3이면 {shares}주" if shares else "3주 미만이라 1/3이 1주가 되지 않음"
        check.reasons = [
            f"수익률 {pnl:+}%로 +{STAGE_PCT * stage}% 단계에 도달했고 아직 처리하지 않음. {size}"
        ]
    elif stage:
        day = handled.marked_at.astimezone().date()
        check.clear = f"+{STAGE_PCT * done}% 단계까지 처리함({day})"
    else:
        check.clear = f"수익률이 +{STAGE_PCT}%에 도달하지 않음"
    return check


def _weight(ticker: str, portfolio: dict, plan: dict) -> _Check:
    limits = portfolio["weight_limits"]
    checks = limits["checks"] if portfolio["status"] == "complete" and limits else []
    found = next((c for c in checks if c["ticker"] == ticker), None)
    if found is None:
        missing = ", ".join(portfolio["missing_prices"])
        return _Check("unknown", missing=f"비중 상한: 가격이 없는 종목이 있음({missing})")
    weight = Decimal(found["weight_pct"])
    data = {"weight_pct": str(_q(weight)), "limit_pct": found["limit_pct"]}
    if found["status"] == "not_set":
        return _Check("not_set", data, missing="비중 상한: 상한 미설정")
    limit = Decimal(found["limit_pct"])
    if found["status"] == "within":
        return _Check("clear", data, clear=f"비중이 상한 {_number(limit)}% 이내")
    over = weight - limit
    action = next((a for a in plan["plan"]["actions"] if a["ticker"] == ticker), None)
    shares = action["quantity"] if action and action["action"] == "sell" else None
    by = f"{_q(over)}%p" if over >= _CENT else f"{_CENT}%p 미만"
    reason = f"비중 {_q(weight)}%로 내가 정한 상한 {_number(limit)}%를 {by} 넘음"
    if shares:
        goal = "목표 비중까지" if action["reason"].startswith("target") else "상한에"
        reason += f". {goal} 맞추려면 {shares}주"
        if action["reason"].endswith("_fraction"):
            reason += "(소수 주는 제외)"
    return _Check("hit", data | {"over_pct": str(_q(over)), "shares": shares}, [reason])


def _financials(cfg: Settings, ticker: str) -> _Check:
    saved = financial_report(cfg, ticker)
    if not saved:
        return _Check("unknown", missing="재무: 저장된 연간 공시가 없음")
    data = {"annual_end": saved["years"][0]["end"]}
    state, worse, missing = deterioration(saved["years"])
    return _Check(
        state,
        data,
        worse,
        clear="연간 영업이익 적자 전환과 2년 연속 FCF 적자가 없음",
        missing="재무: " + " ".join(missing) if missing else None,
    )


def _from_peak(bars: Sequence[DailyBar]) -> tuple[Decimal, int]:
    year = bars[-YEAR_BARS:]
    peak = max(b.close for b in year)
    with localcontext() as context:
        context.prec = 60
        return _q((bars[-1].close - peak) / peak * 100), len(year)


class _Portfolio:
    """What every holding's review shares, read once."""

    def __init__(self, cfg: Settings, balance: StoredBalance, now: datetime) -> None:
        self.cfg, self.today = cfg, eastern_date(now)
        self.held = {h.ticker: h for h in balance.holdings}
        self.report = report_payload(cfg.balance_db, cfg.market_db)["report"]
        self.plan = rebalance_payload(cfg.balance_db, cfg.market_db)
        self.handled = handled_steps(cfg.balance_db)

    def _price_date(self, ticker: str) -> str | None:
        return next((p["price_date"] for p in self.report["prices"] if p["ticker"] == ticker), None)

    def review(self, ticker: str) -> dict:
        holding = self.held[ticker]
        bars = load_finished_bars(self.cfg, ticker)
        fresh = bool(bars) and (self.today - bars[-1].bar_date).days <= STALE_DAYS
        checks = {
            "support": _support(bars, fresh),
            "weight": _weight(ticker, self.report, self.plan),
            "profit": _profit(holding, bars, fresh, self.handled.get(ticker)),
            "financials": _financials(self.cfg, ticker),
        }
        opinion = decide(*(c.state for c in checks.values()))
        close_date = bars[-1].bar_date.isoformat() if bars else None
        weight_date = self._price_date(ticker)

        situation = []
        profit, weight = checks["profit"], checks["weight"]
        if profit.state == "clear":
            situation.append(f"수익률 {Decimal(profit.data['pnl_pct']):+}%")
        if weight.state in ("clear", "not_set"):
            situation.append(f"비중 {weight.data['weight_pct']}%")
        if bars:
            fall, days = _from_peak(bars)
            span = "최근 1년" if days == YEAR_BARS else f"최근 {days}거래일"
            situation.append(f"{span} 고점 대비 {fall}%")

        warnings = []
        if weight.state in ("hit", "clear") and weight_date:
            if weight_date != close_date and close_date:
                warnings.append("비중과 종가의 기준일이 다릅니다.")
            if (self.today - date.fromisoformat(weight_date)).days > STALE_DAYS:
                warnings.append(f"비중 계산 가격이 {STALE_DAYS}일보다 오래됐습니다.")
        if profit.data.get("shares") and weight.data.get("shares"):
            warnings.append("두 수량은 각각 계산한 값이며 더하지 않습니다.")

        return {
            "status": "ok",
            "ticker": ticker,
            "opinion": opinion,
            "label": LABEL[opinion],
            "headline": HEADLINE[opinion],
            "checks": {name: {"state": c.state, **c.data} for name, c in checks.items()},
            "reasons": [r for c in checks.values() if c.state == "hit" for r in c.reasons],
            "clear": [c.clear for c in checks.values() if c.state == "clear" and c.clear],
            "situation": situation,
            "changes_if": [c.changes_if for c in checks.values() if c.changes_if],
            "unchecked": [c.missing for c in checks.values() if c.missing],
            "left_out": ALWAYS_LEFT_OUT,
            "close": str(bars[-1].close) if bars else None,
            "dates": {
                "close": close_date,
                "weight_price": weight_date,
                "annual_end": checks["financials"].data.get("annual_end"),
            },
            "warnings": warnings,
        }

    def row(self, ticker: str) -> dict:
        """One line of the check of all holdings."""
        full = self.review(ticker)
        states = {name: check["state"] for name, check in full["checks"].items()}
        return {
            "ticker": ticker,
            "opinion": full["opinion"],
            "label": full["label"],
            "hits": [CHECK_NAME[name] for name, state in states.items() if state == "hit"],
            "unchecked": [CHECK_NAME[name] for name, state in states.items() if state == "unknown"],
        }


def review_sell(cfg: Settings, ticker: str = "", now: datetime | None = None) -> dict:
    """Review one holding, or every holding when `ticker` is empty."""
    ticker = normalize_ticker(ticker) if ticker else ""
    if cfg.demo:  # stock analysis is disabled in demo mode, as on the analysis screen
        return {"status": "demo", "ticker": ticker}
    balance = load_balance(cfg.balance_db)
    if balance is None or not (ticker or balance.holdings):
        return {"status": "no_balance", "ticker": ticker}
    if ticker and ticker not in {h.ticker for h in balance.holdings}:
        return {"status": "not_held", "ticker": ticker}
    portfolio = _Portfolio(cfg, balance, now or datetime.now(UTC))
    if ticker:
        return portfolio.review(ticker)
    rows = [portfolio.row(t) for t in portfolio.held]
    rows.sort(key=lambda r: (_ORDER.index(r["opinion"]), r["ticker"]))
    return {"status": "all", "ticker": "", "items": rows}
