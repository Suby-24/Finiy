"""Fetch, calculate and save one daily report. Shared by the API job and app.report_cli.

Contacts Massive only (tickers and date windows). Nothing here is sent to an LLM.
"""

from collections.abc import Callable
from datetime import UTC, datetime

from app.config import Settings
from app.providers.massive import ProviderRateLimited
from app.schemas.chart import DailyBar
from app.schemas.daily_report import DailyReport, FetchError, ReportNews, ReportNewsItem
from app.services.balance_store import load_balance
from app.services.daily_bars import eastern_date, last_bar_fetch, load_bars, refresh_bars
from app.services.daily_report import (
    BENCHMARK,
    big_movers,
    build_daily_report,
    finished_bars,
    history_changed,
)
from app.services.limits_store import load_limits
from app.services.market_cache import add_refresh_log, initialize_market_db
from app.services.news import DEFAULT_DAYS, collect_news
from app.services.profit_marks import handled_steps
from app.services.report_store import load_report, report_before, save_report

NEWS_PER_TICKER = 3


def report_tickers(held: list[str]) -> list[str]:
    return [BENCHMARK, *(t for t in held if t != BENCHMARK)]


def load_finished_bars(cfg: Settings, ticker: str) -> list[DailyBar]:
    """Stored daily bars without one fetched before its own trading day was over."""
    fetch = last_bar_fetch(cfg.market_db, ticker)
    fetched_at = datetime.fromisoformat(fetch["fetched_at"]) if fetch else None
    return finished_bars(load_bars(cfg.market_db, ticker), fetched_at)


def _news(cfg: Settings, tickers: list[str], provider) -> list[ReportNews]:
    """Titles for the big movers. A failure keeps what is stored and is marked as such."""
    results = collect_news(cfg.market_db, tickers, provider, days=DEFAULT_DAYS)
    if provider is not None and results:
        add_refresh_log(
            cfg.market_db,
            "news",
            requested=tickers,
            succeeded=[r.ticker for r in results if r.status != "failed"],
            failed=[r.ticker for r in results if r.status == "failed"],
            note="daily report",
        )
    return [
        ReportNews(
            ticker=r.ticker,
            failed=provider is None or r.status == "failed",
            items=[
                ReportNewsItem(
                    title=i.title, publisher=i.publisher, url=i.url, published_at=i.published_at
                )
                for i in r.items[:NEWS_PER_TICKER]
            ],
        )
        for r in results
    ]


def publish_daily_report(
    cfg: Settings,
    provider,
    held: list[str],
    *,
    record: Callable[[Settings, list[str]], dict],
    progress: Callable[[dict], None] = lambda item: None,
) -> DailyReport:
    """`record` adds the weekly score records. Raises, saving nothing, when SPY is unavailable."""
    tickers = report_tickers(held)
    initialize_market_db(cfg.market_db)
    bars: dict[str, list[DailyBar]] = {}
    errors: dict[str, FetchError] = {}
    updated: list[str] = []
    splits: set[str] = set()
    limited = False

    def fetch(ticker: str) -> None:
        """force=True: refresh_bars alone would skip a ticker fetched earlier today, even
        if that was before the close."""
        old = load_finished_bars(cfg, ticker)
        refresh_bars(cfg.market_db, ticker, provider, datetime.now(UTC), force=True)
        updated.append(ticker)
        bars[ticker] = load_finished_bars(cfg, ticker)
        if history_changed(old, bars[ticker]):
            splits.add(ticker)

    try:
        for ticker in tickers:
            if ticker == BENCHMARK:
                try:
                    fetch(ticker)  # the calendar: without it the report date is unknown
                except Exception:
                    errors[ticker] = "provider_error"
                    raise
                if not bars[ticker]:
                    raise ValueError("No finished SPY bar; the report date is unknown")
                progress({"ticker": ticker, "status": "updated"})
                continue
            bars[ticker] = load_finished_bars(cfg, ticker)
            day = bars[BENCHMARK][-1].bar_date
            if any(b.bar_date == day for b in bars[ticker]):
                progress({"ticker": ticker, "status": "skipped"})
                continue
            if limited:
                errors[ticker] = "rate_limited"
            else:
                try:
                    fetch(ticker)
                except ProviderRateLimited:
                    limited = True
                    errors[ticker] = "rate_limited"
                except Exception:  # keep going; stored bars stay as they were
                    errors[ticker] = "provider_error"
            progress({"ticker": ticker, "status": "failed" if ticker in errors else "updated"})
    finally:
        if updated or errors:
            add_refresh_log(
                cfg.market_db,
                "bars",
                requested=[*updated, *errors],
                succeeded=updated,
                failed=list(errors),
                note="daily report",
            )
    record(cfg, [t for t in tickers if t not in errors])

    balance = load_balance(cfg.balance_db)
    if balance is None:
        raise ValueError("No stored balance")
    now = datetime.now(UTC)
    day = bars[BENCHMARK][-1].bar_date
    replaced = load_report(cfg.report_db, day)
    if replaced:  # a split warning stays until the average cost is updated
        costs = {h.ticker: h.average_cost for h in balance.holdings}
        splits |= {
            h.ticker
            for h in replaced.holdings
            if h.ticker in replaced.split_tickers and costs.get(h.ticker) == h.average_cost
        }
    report = build_daily_report(
        balance,
        bars,
        load_limits(cfg.balance_db).as_strings(),
        eastern_date(now),
        previous=report_before(cfg.report_db, day),
        split_tickers=splits,
        fetch_errors=errors,
        handled={t: mark.stage for t, mark in handled_steps(cfg.balance_db).items()},
    )
    report.news = _news(cfg, big_movers(report), None if limited else provider)
    progress({"status": "news"})
    save_report(cfg.report_db, report, now)
    return report
