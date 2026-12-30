"""Daily report of the saved balance (docs/done/daily-report-draft.md, approved 2026-12-30).

Pure functions: no network, database or LLM.

- SPY's daily bars are the trading calendar. The report date D is its last finished bar and the
  previous day P the one before. A bar counts as finished only if it was fetched at or after
  18:00 US/Eastern of its own date.
- A holding's change needs its own bars on both D and P; another date never stands in.
- The saved balance is assumed to have been held on P too: there is no trade history.
- Money and percentages: 2 decimals, ROUND_HALF_UP. Results of user rules, not advice.
"""

from collections.abc import Collection, Mapping, Sequence
from datetime import date, datetime, time
from decimal import ROUND_HALF_UP, Decimal, localcontext
from zoneinfo import ZoneInfo

from app.schemas.balance import BalanceHolding, StoredBalance
from app.schemas.chart import DailyBar
from app.schemas.daily_report import (
    DailyReport,
    FetchError,
    ReportChange,
    ReportCheck,
    ReportHolding,
)
from app.schemas.portfolio import ValuationRequest, ValuationResponse
from app.services.portfolio import calculate_portfolio_valuation
from app.services.portfolio_report import check_weight_limits, pnl_rate
from app.services.profit_marks import stage_of
from app.services.sell_price import recent_support_break, support_judgeable
from app.services.signal_score import YEAR_BARS
from app.services.stock_price import last_weekday_before

BENCHMARK = "SPY"
BAR_FINAL_AT = time(18)  # US/Eastern; not verified against the provider's publishing time
MOVE_PCT = Decimal(3)
MAX_NEWS_TICKERS = 3
SPLIT_PCT = Decimal(2)
_CENT = Decimal("0.01")
_EASTERN = ZoneInfo("America/New_York")


def finished_bars(bars: Sequence[DailyBar], fetched_at: datetime | None) -> list[DailyBar]:
    """Drop bars fetched before their own trading day was over."""
    if fetched_at is None:
        return list(bars)
    return [
        b for b in bars if fetched_at >= datetime.combine(b.bar_date, BAR_FINAL_AT, tzinfo=_EASTERN)
    ]


def history_changed(old: Sequence[DailyBar], new: Sequence[DailyBar]) -> bool:
    """True when the last shared close moved by more than 2%: probably a stock split.

    Pass finished bars only, so an intraday bar replaced by its close does not count.
    """
    closes = {b.bar_date: b.close for b in new}
    before = next((b for b in reversed(old) if b.bar_date in closes), None)
    if before is None:
        return False
    return abs(closes[before.bar_date] / before.close - 1) * 100 > SPLIT_PCT


def _pct(value: Decimal, base: Decimal) -> Decimal | None:
    if base == 0:
        return None
    return (value / base * 100).quantize(_CENT, rounding=ROUND_HALF_UP)


def _change(price: Decimal, base: Decimal) -> Decimal | None:
    return _pct(price - base, base)


def _value(balance: StoredBalance, closes: Mapping[str, Decimal], day: date) -> ValuationResponse:
    """Existing valuation over the holdings that have a close."""
    return calculate_portfolio_valuation(
        ValuationRequest.model_validate(
            {
                "currency": "USD",
                "as_of": day.isoformat(),
                "cash": str(balance.cash),
                "holdings": [
                    {
                        "ticker": h.ticker,
                        "quantity": str(h.quantity),
                        "average_cost": str(h.average_cost),
                        "price": str(closes[h.ticker]),
                    }
                    for h in balance.holdings
                    if h.ticker in closes
                ],
            }
        )
    )


def _stage(
    holding: BalanceHolding, pnl: Decimal | None, previous: ReportHolding | None, handled: int
) -> tuple[int | None, bool]:
    """+50% steps, and whether this one is new since the previous report and not handled yet."""
    if pnl is None:
        return None, False
    stage = stage_of(pnl)
    known = (
        previous.stage
        if previous is not None and previous.average_cost == holding.average_cost
        else None
    )
    return stage, stage > max(known or 0, handled)


def _money(value: Decimal) -> str:
    return f"${abs(value):,.2f}"


def _summary(day: date, change: ReportChange, holdings: Sequence[ReportHolding]) -> str:
    label = f"{day.month}월 {day.day}일"
    if change.amount is None:
        return f"{label} 하루 변화를 계산할 수 없습니다."
    verb = "늘었습니다" if change.amount > 0 else "줄었습니다"
    if change.covered < change.holdings:
        text = f"{change.holdings}개 중 {change.covered}개 종목 기준, 평가액"
        text += f"이 {_money(change.amount)} {verb}." if change.amount else "에 변화가 없습니다."
    elif change.amount:
        rate = f"({abs(change.pct)}%)" if change.pct is not None else ""
        text = f"{label} 총자산은 {_money(change.amount)}{rate} {verb}."
    else:
        text = f"{label} 총자산에 변화가 없습니다."
    top = next((h for h in holdings if h.impact), None)  # sorted by impact already
    if top:
        sign = "+" if top.impact > 0 else "−"
        text += f" 가장 큰 영향을 준 종목은 {top.ticker}({sign}{_money(top.impact)})입니다."
    return text


def _limit_checks(
    valuation: ValuationResponse | None, limits: tuple[str | None, dict[str, str]]
) -> list[ReportCheck]:
    default, per_ticker = limits
    if default is None and not per_ticker:
        return []
    if valuation is None:  # weights need every holding
        return [ReportCheck(kind="limit", ticker=None, state="unknown", reason="no_report_bar")]
    return [
        ReportCheck(
            kind="limit",
            ticker=c.ticker,
            state="hit",
            weight_pct=c.weight_pct,
            limit_pct=c.limit_pct,
        )
        for c in check_weight_limits(valuation, per_ticker, default).checks
        if c.status == "exceeded"
    ]


def _support_check(ticker: str, bars: Sequence[DailyBar]) -> ReportCheck | None:
    if not support_judgeable(bars):
        reason = "short_history" if len(bars) <= YEAR_BARS else "no_support"
        return ReportCheck(kind="support", ticker=ticker, state="unknown", reason=reason)
    found = recent_support_break(bars)
    if found is None:
        return None
    return ReportCheck(
        kind="support",
        ticker=ticker,
        state="hit",
        break_date=found.break_date,
        support=found.support,
        close=found.close,
    )


def build_daily_report(
    balance: StoredBalance,
    bars: Mapping[str, Sequence[DailyBar]],
    limits: tuple[str | None, dict[str, str]],
    today: date,
    *,
    previous: DailyReport | None = None,
    split_tickers: Collection[str] = (),
    fetch_errors: Mapping[str, FetchError] | None = None,
    handled: Mapping[str, int] | None = None,
) -> DailyReport:
    """`bars`: finished bars, oldest first, for SPY and the holdings. `today` is US/Eastern.

    `previous` is the latest report saved for an earlier date. `handled` holds the take-profit
    step the user marked as handled, by ticker. News is added by the caller.
    """
    spy = bars.get(BENCHMARK) or []
    if not spy:
        raise ValueError("No finished SPY bar; the report date is unknown")
    day = spy[-1].bar_date
    before = spy[-2].bar_date if len(spy) > 1 else None
    errors = fetch_errors or {}
    old = {h.ticker: h for h in previous.holdings} if previous else {}

    history = {
        h.ticker: [b for b in bars.get(h.ticker, []) if b.bar_date <= day] for h in balance.holdings
    }
    by_date = {t: {b.bar_date: b.close for b in rows} for t, rows in history.items()}
    now_close = {t: closes[day] for t, closes in by_date.items() if day in closes}
    old_close = {t: closes[before] for t, closes in by_date.items() if before in closes}
    covered = now_close.keys() & old_close.keys()
    count = len(balance.holdings)
    full = before is not None and len(covered) == count

    with localcontext() as context:
        context.prec = 60
        now_value = _value(balance, now_close, day)
        old_value = _value(balance, old_close, before) if before else None
        now_at = {p.ticker: p for p in now_value.positions}
        old_at = {p.ticker: p for p in old_value.positions} if old_value else {}

        rows, checks = [], []
        for holding in balance.holdings:
            ticker = holding.ticker
            row = ReportHolding(ticker=ticker, average_cost=holding.average_cost)
            rows.append(row)
            own = history[ticker]
            if ticker not in covered:
                row.reason = "no_previous_bar" if ticker in now_close else "no_report_bar"
                checks.append(
                    ReportCheck(
                        kind="data",
                        ticker=ticker,
                        state="unknown",
                        reason=row.reason,
                        last_bar=own[-1].bar_date if own else None,
                        fetch_error=errors.get(ticker),
                    )
                )
            if ticker not in now_close:
                continue
            close, position = now_close[ticker], now_at[ticker]
            row.close = close
            if ticker in covered:
                row.change_pct = _change(close, old_close[ticker])
                row.impact = position.market_value - old_at[ticker].market_value
                if full:
                    row.impact_pct = _pct(row.impact, old_value.total_value)
            year = own[-YEAR_BARS:]
            peak = max(year, key=lambda b: (b.close, b.bar_date))
            row.pnl_pct = pnl_rate(position.unrealized_pnl, position.cost_basis)
            row.peak_close, row.peak_date, row.peak_bars = peak.close, peak.bar_date, len(year)
            row.peak_pnl_pct = _change(peak.close, holding.average_cost)
            row.from_peak_pct = _change(close, peak.close)
            row.stage, row.stage_new = _stage(
                holding, row.pnl_pct, old.get(ticker), (handled or {}).get(ticker, 0)
            )
            support = _support_check(ticker, own)
            if support:
                checks.append(support)

        amount = sum((r.impact for r in rows if r.impact is not None), Decimal("0.00"))
        pct = _pct(amount, old_value.total_value) if full else None
        spy_pct = _change(spy[-1].close, spy[-2].close) if full else None
        everything = len(now_close) == count
        change = ReportChange(
            total=now_value.total_value if everything else None,
            amount=amount if covered else None,
            pct=pct,
            spy_pct=spy_pct,
            vs_spy=pct - spy_pct if pct is not None and spy_pct is not None else None,
            covered=len(covered),
            holdings=count,
        )
        checks = _limit_checks(now_value if everything else None, limits) + checks

    rows.sort(key=lambda r: (r.impact is None, -abs(r.impact or 0), r.ticker))
    notes = ["same_balance_assumed"]
    if before is not None and balance.balance_date > before:
        notes.append("balance_newer")
    if day < last_weekday_before(today):
        notes.append("before_expected")
    held = {h.ticker for h in balance.holdings}
    return DailyReport(
        report_date=day,
        previous_date=before,
        status="complete" if full else "partial",
        balance_date=balance.balance_date,
        summary=_summary(day, change, rows),
        change=change,
        holdings=rows,
        checks=checks,
        notes=notes,
        split_tickers=sorted(held & set(split_tickers)),
    )


def big_movers(report: DailyReport) -> list[str]:
    """Up to 3 holdings that moved 3% or more, largest impact first."""
    moved = [
        h.ticker
        for h in report.holdings
        if h.change_pct is not None and abs(h.change_pct) >= MOVE_PCT
    ]
    return moved[:MAX_NEWS_TICKERS]
