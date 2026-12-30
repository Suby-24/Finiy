"""Read-only views shared by the screen API and chat tools (no network).

Moved from app/api so that chat tools depend on services, not on HTTP routers.
"""

from datetime import UTC, datetime
from pathlib import Path

from app.services.balance_store import load_balance
from app.services.limits_store import load_limits
from app.services.news import collect_news, deduplicate
from app.services.portfolio_report import build_portfolio_report
from app.services.rebalance import empty_plan, plan_rebalance
from app.services.targets_store import load_targets
from app.services.tickers import normalize_ticker


def held_tickers(balance_db: Path) -> list[str]:
    balance = load_balance(balance_db)
    return [h.ticker for h in balance.holdings] if balance else []


def limits_json(balance_db: Path) -> dict:
    default, per_ticker = load_limits(balance_db).as_strings()
    return {"default_pct": default, "per_ticker": per_ticker}


def report_payload(balance_db: Path, market_db: Path) -> dict:
    limits = limits_json(balance_db)
    result = build_portfolio_report(
        balance_db,
        market_db,
        weight_limits=limits["per_ticker"],
        default_limit=limits["default_pct"],
    )
    return {"report": result.model_dump(mode="json"), "limits": limits}


def rebalance_payload(balance_db: Path, market_db: Path) -> dict:
    """6a plan from the saved balance, cached prices, caps and targets."""
    limits = load_limits(balance_db)
    default, per_ticker = limits.as_strings()
    report = build_portfolio_report(
        balance_db, market_db, weight_limits=per_ticker, default_limit=default
    )
    if report.status != "complete" or report.valuation is None:
        plan = empty_plan(report.status if report.status == "no_balance" else "incomplete")
        return {"plan": plan.model_dump(mode="json"), "missing_prices": report.missing_prices}
    plan = plan_rebalance(
        report.valuation, limits.default_pct, limits.per_ticker, load_targets(balance_db)
    )
    return {"plan": plan.model_dump(mode="json"), "missing_prices": []}


def news_payload(
    balance_db: Path, market_db: Path, days: int = 7, ticker: str | None = None
) -> dict:
    """Cached news only (no network). Items shared by several tickers appear once."""
    tickers = held_tickers(balance_db)
    if ticker:
        tickers = [normalize_ticker(ticker)]
    results = collect_news(market_db, tickers, None, days=days, now=datetime.now(UTC))
    items = deduplicate(item for result in results for item in result.items)
    window = results[0] if results else None
    return {
        "days": days,
        "window_start": window.window_start.isoformat() if window else None,
        "window_end": window.window_end.isoformat() if window else None,
        "items": [item.model_dump(mode="json") for item in items],
        "tickers": [
            {
                "ticker": r.ticker,
                "count": len(r.items),
                "fetched_at": r.fetched_at.isoformat() if r.fetched_at else None,
                "never_fetched": r.fetched_at is None,
            }
            for r in results
        ],
    }
