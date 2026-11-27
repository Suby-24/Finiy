from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import settings
from app.api.errors import ApiError
from app.api.limits import limits_json
from app.config import Settings
from app.services.balance_store import load_balance
from app.services.market_cache import (
    add_refresh_log,
    initialize_market_db,
    list_refresh_log,
    set_manual_price,
)
from app.services.news import MAX_DAYS, collect_news, deduplicate
from app.services.portfolio_report import build_portfolio_report
from app.services.prices import price_overview
from app.services.tickers import normalize_ticker

router = APIRouter(prefix="/api")


def held_tickers(cfg: Settings) -> list[str]:
    balance = load_balance(cfg.balance_db)
    return [h.ticker for h in balance.holdings] if balance else []


def report_payload(cfg: Settings) -> dict:
    limits = limits_json(cfg)
    result = build_portfolio_report(
        cfg.balance_db,
        cfg.market_db,
        weight_limits=limits["per_ticker"],
        default_limit=limits["default_pct"],
    )
    return {"report": result.model_dump(mode="json"), "limits": limits}


@router.get("/report")
def report(cfg: Settings = Depends(settings)) -> dict:
    return report_payload(cfg)


@router.get("/prices")
def prices(cfg: Settings = Depends(settings)) -> dict:
    return {"prices": price_overview(cfg.market_db, held_tickers(cfg))}


class ManualPriceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = Field(max_length=16)
    price: str = Field(max_length=40)
    price_date: str = Field(max_length=10)


@router.post("/prices/manual")
def manual_price(body: ManualPriceRequest, cfg: Settings = Depends(settings)) -> dict:
    initialize_market_db(cfg.market_db)
    try:
        quote = set_manual_price(cfg.market_db, body.ticker, body.price, body.price_date)
    except ValueError as error:
        raise ApiError(422, "validation_error", str(error)) from None
    add_refresh_log(
        cfg.market_db,
        "manual",
        requested=[quote.ticker],
        succeeded=[quote.ticker],
        failed=[],
        note=f"{quote.price} USD on {quote.price_date}",
    )
    return {"quote": quote.model_dump(mode="json")}


def news_payload(cfg: Settings, days: int = 7, ticker: str | None = None) -> dict:
    """Cached news only (no network). Items shared by several tickers appear once."""
    tickers = held_tickers(cfg)
    if ticker:
        tickers = [normalize_ticker(ticker)]
    results = collect_news(cfg.market_db, tickers, None, days=days, now=datetime.now(UTC))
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


@router.get("/news")
def news(
    days: int = Query(7, ge=1, le=MAX_DAYS),
    ticker: str | None = Query(None, max_length=16),
    cfg: Settings = Depends(settings),
) -> dict:
    try:
        return news_payload(cfg, days, ticker)
    except ValueError as error:
        raise ApiError(422, "validation_error", str(error)) from None


@router.get("/refresh-log")
def refresh_log(limit: int = Query(20, ge=1, le=100), cfg: Settings = Depends(settings)) -> dict:
    return {"entries": list_refresh_log(cfg.market_db, limit)}
