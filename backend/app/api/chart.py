"""Stock chart analysis (6b): indicators from stored daily bars, plus an explicit bar refresh.

GET reads only the local cache. POST .../refresh is the only route here that contacts Massive,
and it sends the ticker and a date window only. Disabled in demo mode.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict

from app.api.deps import settings
from app.api.errors import ApiError
from app.config import Settings
from app.providers.massive import ProviderNotConfigured
from app.schemas.chart import ChartPeriod
from app.services.chart_indicators import analyze
from app.services.daily_bars import eastern_date, last_bar_fetch, load_bars, refresh_bars
from app.services.forward_record import record_tickers
from app.services.market_cache import add_refresh_log, initialize_market_db
from app.services.overview import held_tickers
from app.services.signal_store import initialize_signal_db
from app.services.tickers import normalize_ticker

router = APIRouter(prefix="/api")


class BarRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    force: bool = False


def record_forward(cfg: Settings, tickers: list[str]) -> dict:
    """Weekly forward record (6e) after a bar refresh. A failure here never fails the refresh."""
    try:
        initialize_signal_db(cfg.signal_db)
        now = datetime.now(UTC)
        return {"forward_recorded": record_tickers(cfg.signal_db, cfg.market_db, tickers, now)}
    except Exception as error:  # reported in the job result; the bars stay stored
        return {"forward_error": str(error)}


def _ticker(cfg: Settings, raw: str) -> str:
    if cfg.demo:
        raise ApiError(403, "demo_mode", "Stock analysis is disabled in demo mode")
    try:
        return normalize_ticker(raw)
    except ValueError as error:
        raise ApiError(422, "validation_error", str(error)) from None


@router.get("/chart/{ticker}")
def chart(
    ticker: str,
    period: ChartPeriod = Query("1y"),
    cfg: Settings = Depends(settings),
) -> dict:
    ticker = _ticker(cfg, ticker)
    bars = load_bars(cfg.market_db, ticker)
    fetch = last_bar_fetch(cfg.market_db, ticker)
    held = ticker in held_tickers(cfg.balance_db)
    if not bars:
        raise ApiError(404, "no_bars", f"No daily bars stored for {ticker}; fetch them first")
    result = analyze(bars, period, eastern_date(datetime.now(UTC)))
    return {"analysis": result.model_dump(mode="json"), "held": held, "fetch": fetch}


@router.post("/chart/{ticker}/refresh")
def refresh_chart_bars(
    ticker: str,
    body: BarRefreshRequest,
    request: Request,
    cfg: Settings = Depends(settings),
) -> dict:
    ticker = _ticker(cfg, ticker)
    try:
        provider = request.app.state.provider_factory()
    except ProviderNotConfigured as error:
        raise ApiError(400, "provider_not_configured", str(error)) from None
    initialize_market_db(cfg.market_db)

    def work(progress):
        try:
            outcome = refresh_bars(
                cfg.market_db, ticker, provider, datetime.now(UTC), force=body.force
            )
        except Exception:
            add_refresh_log(
                cfg.market_db, "bars", requested=[ticker], succeeded=[], failed=[ticker]
            )
            raise
        progress(outcome)
        if outcome["status"] == "updated":
            add_refresh_log(
                cfg.market_db,
                "bars",
                requested=[ticker],
                succeeded=[ticker],
                failed=[],
                note=f"{outcome['count']} daily bars",
            )
        return {**outcome, **record_forward(cfg, [ticker])}

    return {"job": request.app.state.jobs.start("bars", 1, work)}
