"""Explicit price/news refresh. These are the only routes that contact Massive (tickers only)."""

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import settings
from app.api.errors import ApiError
from app.config import Settings
from app.providers.massive import ProviderNotConfigured
from app.services.market_cache import add_refresh_log, initialize_market_db
from app.services.news import DEFAULT_DAYS, MAX_DAYS, collect_news
from app.services.overview import held_tickers
from app.services.prices import refresh_prices
from app.services.tickers import normalize_ticker

router = APIRouter(prefix="/api")


class PriceRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tickers: list[str] | None = Field(None, max_length=20)


class NewsRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: int = Field(DEFAULT_DAYS, ge=1, le=MAX_DAYS)
    force: bool = False


def _prepare(app, cfg: Settings, tickers: list[str] | None):
    if cfg.demo:
        raise ApiError(403, "demo_mode", "External refresh is disabled in demo mode")
    try:
        chosen = [normalize_ticker(t) for t in tickers] if tickers else held_tickers(cfg.balance_db)
    except ValueError as error:
        raise ApiError(422, "validation_error", str(error)) from None
    chosen = list(dict.fromkeys(chosen))
    if not chosen:
        raise ApiError(400, "no_tickers", "No tickers to refresh; save a balance first")
    try:
        provider = app.state.provider_factory()
    except ProviderNotConfigured as error:
        raise ApiError(400, "provider_not_configured", str(error)) from None
    initialize_market_db(cfg.market_db)
    return chosen, provider


def start_price_refresh(app, cfg: Settings, tickers: list[str] | None) -> dict:
    """Start the price refresh job (Massive, tickers only). Shared by the API and chat."""
    tickers, provider = _prepare(app, cfg, tickers)

    def work(progress):
        results = refresh_prices(
            cfg.market_db,
            tickers,
            provider,
            on_progress=lambda r: progress(r.model_dump(mode="json")),
        )
        add_refresh_log(
            cfg.market_db,
            "price",
            requested=tickers,
            succeeded=[r.ticker for r in results if r.status == "updated"],
            failed=[r.ticker for r in results if r.status == "failed"],
        )
        return {"updated": sum(r.status == "updated" for r in results)}

    return app.state.jobs.start("price", len(tickers), work)


def start_news_refresh(app, cfg: Settings, days: int, force: bool) -> dict:
    tickers, provider = _prepare(app, cfg, None)

    def work(progress):
        results = collect_news(
            cfg.market_db,
            tickers,
            provider,
            days=days,
            force=force,
            on_progress=lambda r: progress(
                {"ticker": r.ticker, "status": r.status, "count": len(r.items), "error": r.error}
            ),
        )
        add_refresh_log(
            cfg.market_db,
            "news",
            requested=tickers,
            succeeded=[r.ticker for r in results if r.status != "failed"],
            failed=[r.ticker for r in results if r.status == "failed"],
            note=f"last {days} days",
        )
        return {"items": sum(len(r.items) for r in results)}

    return app.state.jobs.start("news", len(tickers), work)


@router.post("/prices/refresh")
def refresh_price_job(
    body: PriceRefreshRequest, request: Request, cfg: Settings = Depends(settings)
) -> dict:
    return {"job": start_price_refresh(request.app, cfg, body.tickers)}


@router.post("/news/refresh")
def refresh_news_job(
    body: NewsRefreshRequest, request: Request, cfg: Settings = Depends(settings)
) -> dict:
    return {"job": start_news_refresh(request.app, cfg, body.days, body.force)}


@router.get("/jobs/{job_id}")
def job_status(job_id: str, request: Request) -> dict:
    return {"job": request.app.state.jobs.get(job_id)}
