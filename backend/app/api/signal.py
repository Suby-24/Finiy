"""Buy/sell rule scores for the analysis screen (docs/done/signal-score-draft.md).

Disabled in demo mode.

Only POST /api/signal/bars/refresh contacts Massive (tickers and a date window only); it also
adds the weekly forward records in signal.sqlite3. Scores read the local cache. Backtests,
validation and the forward record are viewed with app.history_cli, not here (user decision
2026-12-22). Results of user-defined rules, not investment advice; the user places all trades.
"""

from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.chart import _ticker, record_forward
from app.api.deps import settings
from app.api.errors import ApiError
from app.config import Settings
from app.providers.massive import ProviderNotConfigured
from app.schemas.signal import MAX_BACKTEST_TICKERS
from app.services.balance_store import load_balance
from app.services.daily_bars import eastern_date, last_bar_fetch, load_bars, refresh_bars
from app.services.market_cache import add_refresh_log, initialize_market_db
from app.services.overview import report_payload
from app.services.sell_price import recent_support_break, sell_prices
from app.services.signal_score import score_signal
from app.services.support_strength import history, summarize
from app.services.technical import diagnostics
from app.services.tickers import normalize_ticker

router = APIRouter(prefix="/api")

BENCHMARK = "SPY"


def _weight_limit(cfg: Settings, ticker: str) -> dict:
    """F1 from the existing weight-limit check; 'unknown' when the valuation is incomplete."""
    report = report_payload(cfg.balance_db, cfg.market_db)["report"]
    limits = report.get("weight_limits")
    if report["status"] != "complete" or limits is None:
        return {"status": "unknown", "weight_pct": None, "limit_pct": None}
    check = next((c for c in limits["checks"] if c["ticker"] == ticker), None)
    if check is None:
        return {"status": "unknown", "weight_pct": None, "limit_pct": None}
    return {k: check[k] for k in ("status", "weight_pct", "limit_pct")}


class BarsRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tickers: list[str] = Field(min_length=1, max_length=MAX_BACKTEST_TICKERS + 1)
    force: bool = False


def _tickers(cfg: Settings, raw: list[str]) -> list[str]:
    if cfg.demo:
        raise ApiError(403, "demo_mode", "Stock analysis is disabled in demo mode")
    try:
        return list(dict.fromkeys(normalize_ticker(t) for t in raw))
    except ValueError as error:
        raise ApiError(422, "validation_error", str(error)) from None


@router.post("/signal/bars/refresh")
def refresh_many_bars(
    body: BarsRefreshRequest, request: Request, cfg: Settings = Depends(settings)
) -> dict:
    """One job, one Massive client, so the free-plan spacing holds across tickers."""
    tickers = _tickers(cfg, body.tickers)
    try:
        provider = request.app.state.provider_factory()
    except ProviderNotConfigured as error:
        raise ApiError(400, "provider_not_configured", str(error)) from None
    initialize_market_db(cfg.market_db)

    def work(progress):
        succeeded, failed = [], []
        for ticker in tickers:
            try:
                outcome = refresh_bars(
                    cfg.market_db, ticker, provider, datetime.now(UTC), force=body.force
                )
            except Exception as error:  # keep going; stored bars stay as they were
                failed.append(ticker)
                progress({"ticker": ticker, "status": "failed", "error": str(error)})
                continue
            if outcome["status"] == "updated":
                succeeded.append(ticker)
            progress(outcome)
        add_refresh_log(
            cfg.market_db,
            "bars",
            requested=tickers,
            succeeded=succeeded,
            failed=failed,
            note="backtest list",
        )
        outcome = {"updated": len(succeeded), "failed": len(failed)}
        outcome.update(record_forward(cfg, [t for t in tickers if t not in failed]))
        return outcome

    return {"job": request.app.state.jobs.start("bars", len(tickers), work)}


@router.get("/signal/{ticker}")
def signal(ticker: str, cfg: Settings = Depends(settings)) -> dict:
    ticker = _ticker(cfg, ticker)
    bars = load_bars(cfg.market_db, ticker)
    if not bars:
        raise ApiError(404, "no_bars", f"No daily bars stored for {ticker}; fetch them first")
    benchmark = bars if ticker == BENCHMARK else load_bars(cfg.market_db, BENCHMARK)
    result = score_signal(bars, benchmark, eastern_date(datetime.now(UTC)))
    balance = load_balance(cfg.balance_db)
    holding = next((h for h in balance.holdings if h.ticker == ticker), None) if balance else None
    held = holding is not None
    prices = support_break = None
    if held:
        prices = sell_prices(bars, holding.average_cost).model_dump(mode="json")
        found = recent_support_break(bars)
        support_break = found.model_dump(mode="json") if found else None
    else:  # sell scores, sell prices and support breaks are shown for holdings only
        result = result.model_copy(update={"sell_score": None, "sell_verdict": None})
    return {
        "signal": result.model_dump(mode="json"),
        "support_strength": summarize(history(bars), len(bars) - 1, result.support_price)
        if result.support_price is not None
        else None,
        "technical": {
            k: float(v) if isinstance(v, Decimal) else v
            for k, v in diagnostics(
                bars, {b.bar_date: b.close for b in benchmark}, result.support_price
            ).items()
        },
        "held": held,
        "sell_prices": prices,
        "support_break": support_break,
        "weight_limit": _weight_limit(cfg, ticker) if held else None,
        "benchmark": {"ticker": BENCHMARK, "fetch": last_bar_fetch(cfg.market_db, BENCHMARK)},
    }
