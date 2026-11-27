"""Explicit, on-request price refresh into the local cache. No schedules or background jobs."""

from collections.abc import Iterable
from pathlib import Path
from typing import Protocol

from app.providers.massive import ProviderError, ProviderRateLimited
from app.schemas.market import PriceQuote, TickerPriceResult
from app.services.market_cache import latest_price, store_price
from app.services.tickers import normalize_ticker


class PriceProvider(Protocol):
    def previous_close(self, ticker: str) -> PriceQuote: ...


def refresh_prices(
    db_path: Path, tickers: Iterable[str], provider: PriceProvider
) -> list[TickerPriceResult]:
    """Fetch each ticker once; failures keep the previous cached price (with its date)."""
    results = []
    seen: set[str] = set()
    rate_limited: str | None = None
    for raw in tickers:
        ticker = normalize_ticker(raw)
        if ticker in seen:
            continue
        seen.add(ticker)
        try:
            if rate_limited is not None:
                # Do not keep hitting a provider that already refused for rate limits.
                raise ProviderRateLimited(f"Skipped after rate limit: {rate_limited}")
            quote = provider.previous_close(ticker)
        except ProviderError as error:
            if isinstance(error, ProviderRateLimited) and rate_limited is None:
                rate_limited = str(error)
            results.append(
                TickerPriceResult(
                    ticker=ticker,
                    status="failed",
                    error=str(error),
                    cached=latest_price(db_path, ticker),
                )
            )
            continue
        store_price(db_path, quote)
        results.append(TickerPriceResult(ticker=ticker, status="updated", quote=quote))
    return results
