"""Explicit, on-request price refresh into the local cache. No schedules or background jobs."""

from collections.abc import Callable, Iterable
from decimal import ROUND_HALF_UP, Decimal, localcontext
from pathlib import Path
from typing import Protocol

from app.providers.massive import ProviderError, ProviderRateLimited
from app.schemas.market import PriceQuote, TickerPriceResult
from app.services.market_cache import latest_price, previous_price, store_price
from app.services.tickers import normalize_ticker


class PriceProvider(Protocol):
    def previous_close(self, ticker: str) -> PriceQuote: ...


def refresh_prices(
    db_path: Path,
    tickers: Iterable[str],
    provider: PriceProvider,
    on_progress: Callable[[TickerPriceResult], None] | None = None,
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
        else:
            store_price(db_path, quote)
            results.append(TickerPriceResult(ticker=ticker, status="updated", quote=quote))
        if on_progress is not None:
            on_progress(results[-1])
    return results


def price_overview(db_path: Path, tickers: Iterable[str]) -> list[dict]:
    """Latest and previous cached price per ticker, with change. Dates are always included."""
    rows = []
    for raw in tickers:
        ticker = normalize_ticker(raw)
        latest = latest_price(db_path, ticker)
        previous = previous_price(db_path, ticker) if latest else None
        change = change_pct = None
        if latest and previous:
            change = latest.price - previous.price
            with localcontext() as context:
                context.prec = 60
                change_pct = (change / previous.price * 100).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
        rows.append(
            {
                "ticker": ticker,
                "latest": latest.model_dump(mode="json") if latest else None,
                "previous": previous.model_dump(mode="json") if previous else None,
                "change": str(change) if change is not None else None,
                "change_pct": str(change_pct) if change_pct is not None else None,
            }
        )
    return rows
