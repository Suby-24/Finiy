"""Market data kept in the local cache: daily prices and news metadata."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

# "demo" marks synthetic demo-mode data; it is never real market data.
PriceSource = Literal["massive", "manual", "demo"]


class PriceQuote(BaseModel):
    """One daily price. `price_date` is the trading day the price belongs to (US/Eastern)."""

    model_config = ConfigDict(extra="forbid")

    ticker: str
    price: Decimal = Field(gt=0)
    currency: Literal["USD"] = "USD"
    price_date: date
    source: PriceSource
    # When the price was fetched from the provider, or entered manually.
    fetched_at: AwareDatetime


class TickerPriceResult(BaseModel):
    """Outcome of an explicit refresh for one ticker."""

    model_config = ConfigDict(extra="forbid")

    ticker: str
    status: Literal["updated", "failed"]
    quote: PriceQuote | None = None
    error: str | None = None
    # Latest cached price kept after a failure, so the caller can show its date.
    cached: PriceQuote | None = None


ContentScope = Literal["title_only", "title_and_description"]


class NewsItem(BaseModel):
    """Provider-supplied metadata only. The article body has not been read."""

    model_config = ConfigDict(extra="forbid")

    provider_id: str
    tickers: list[str]
    title: str
    description: str | None
    content_scope: ContentScope
    publisher: str | None
    url: str
    published_at: AwareDatetime
    source: Literal["massive", "demo"]
    fetched_at: AwareDatetime


class TickerNewsResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str
    status: Literal["fetched", "cached", "failed"]
    window_start: datetime
    window_end: datetime
    items: list[NewsItem]
    error: str | None = None
    fetched_at: AwareDatetime | None = None
