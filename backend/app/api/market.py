from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import settings
from app.api.errors import ApiError
from app.config import Settings
from app.services.market_cache import (
    add_refresh_log,
    initialize_market_db,
    list_refresh_log,
    set_manual_price,
)
from app.services.news import MAX_DAYS
from app.services.overview import held_tickers, news_payload, report_payload
from app.services.prices import price_overview
from app.services.stock_price import price_card

router = APIRouter(prefix="/api")


@router.get("/report")
def report(cfg: Settings = Depends(settings)) -> dict:
    return report_payload(cfg.balance_db, cfg.market_db)


@router.get("/prices")
def prices(cfg: Settings = Depends(settings)) -> dict:
    return {"prices": price_overview(cfg.market_db, held_tickers(cfg.balance_db))}


@router.get("/prices/{ticker}")
def stock_price(ticker: str, cfg: Settings = Depends(settings)) -> dict:
    """The chat price card for one stock, held or not. Local data only."""
    try:
        return {"price": price_card(cfg, ticker)}
    except ValueError as error:
        raise ApiError(422, "validation_error", str(error)) from None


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


@router.get("/news")
def news(
    days: int = Query(7, ge=1, le=MAX_DAYS),
    ticker: str | None = Query(None, max_length=16),
    cfg: Settings = Depends(settings),
) -> dict:
    try:
        return news_payload(cfg.balance_db, cfg.market_db, days, ticker)
    except ValueError as error:
        raise ApiError(422, "validation_error", str(error)) from None


@router.get("/refresh-log")
def refresh_log(limit: int = Query(20, ge=1, le=100), cfg: Settings = Depends(settings)) -> dict:
    return {"entries": list_refresh_log(cfg.market_db, limit)}
