"""Explicit news collection per ticker: provider metadata only, deduplicated and cached.

No LLM summarization. Items carry `content_scope` so callers never imply the article
body was read. Text inside articles is data, never instructions.
"""

import re
import unicodedata
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.providers.massive import ProviderError, ProviderRateLimited
from app.schemas.market import NewsItem, TickerNewsResult
from app.services.market_cache import cached_news, last_news_fetch, store_news
from app.services.tickers import normalize_ticker

DEFAULT_DAYS = 7
MAX_DAYS = 30
DEFAULT_CACHE_TTL = timedelta(hours=6)


class NewsProvider(Protocol):
    def news(self, ticker: str, since: datetime, until: datetime) -> list[NewsItem]: ...


def _url_key(url: str) -> str:
    parts = urlsplit(url.strip())
    query = urlencode(
        sorted(
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if not k.lower().startswith("utm_")
        )
    )
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), query, "")
    )


def _title_key(title: str) -> str:
    text = unicodedata.normalize("NFKC", title).casefold()
    return re.sub(r"[\W_]+", " ", text).strip()


def deduplicate(items: Iterable[NewsItem]) -> list[NewsItem]:
    """Drop repeats by provider id, normalized URL, or normalized title. Newest first.

    When duplicates collide, the copy with a description is kept.
    """
    ordered = sorted(items, key=lambda i: i.published_at, reverse=True)
    kept: list[NewsItem] = []
    index_by_key: dict[str, int] = {}
    for item in ordered:
        keys = [
            f"id:{item.source}:{item.provider_id}",
            f"url:{_url_key(item.url)}",
            f"title:{_title_key(item.title)}",
        ]
        hit = next((index_by_key[k] for k in keys if k in index_by_key), None)
        if hit is None:
            index_by_key.update(dict.fromkeys(keys, len(kept)))
            kept.append(item)
            continue
        if kept[hit].description is None and item.description is not None:
            kept[hit] = item
        index_by_key.update(dict.fromkeys(keys, hit))
    return kept


def collect_news(
    market_db: Path,
    tickers: Iterable[str],
    provider: NewsProvider | None,
    *,
    days: int = DEFAULT_DAYS,
    now: datetime | None = None,
    cache_ttl: timedelta = DEFAULT_CACHE_TTL,
    force: bool = False,
    on_progress: Callable[[TickerNewsResult], None] | None = None,
) -> list[TickerNewsResult]:
    """Return deduplicated news per ticker for the last `days` days.

    A recent cached fetch covering the window is reused unless `force`. With `provider=None`
    only the cache is read (no network). On provider failure, cached items are returned with
    the error so the caller can show what is known.
    """
    if not 1 <= days <= MAX_DAYS:
        raise ValueError(f"days must be between 1 and {MAX_DAYS}")
    now = (now or datetime.now(UTC)).astimezone(UTC)
    since = now - timedelta(days=days)
    results: list[TickerNewsResult] = []

    def emit(result: TickerNewsResult) -> None:
        results.append(result)
        if on_progress is not None:
            on_progress(result)

    seen: set[str] = set()
    rate_limited: str | None = None
    for raw in tickers:
        ticker = normalize_ticker(raw)
        if ticker in seen:
            continue
        seen.add(ticker)
        last = last_news_fetch(market_db, ticker)
        fresh = (
            last is not None
            and now - last[2] <= cache_ttl
            and last[0] <= since + timedelta(minutes=1)
        )
        if provider is None or (fresh and not force):
            items = deduplicate(cached_news(market_db, ticker, since, now))
            emit(
                TickerNewsResult(
                    ticker=ticker,
                    status="cached",
                    window_start=since,
                    window_end=now,
                    items=items,
                    fetched_at=last[2] if last else None,
                    error=None if last else "Not fetched yet; cache is empty",
                )
            )
            continue
        try:
            if rate_limited is not None:
                raise ProviderRateLimited(f"Skipped after rate limit: {rate_limited}")
            fetched = provider.news(ticker, since, now)
        except ProviderError as error:
            if isinstance(error, ProviderRateLimited) and rate_limited is None:
                rate_limited = str(error)
            emit(
                TickerNewsResult(
                    ticker=ticker,
                    status="failed",
                    window_start=since,
                    window_end=now,
                    items=deduplicate(cached_news(market_db, ticker, since, now)),
                    error=str(error),
                    fetched_at=last[2] if last else None,
                )
            )
            continue
        in_window = [i for i in fetched if since <= i.published_at.astimezone(UTC) <= now]
        store_news(market_db, ticker, in_window, window_start=since, window_end=now, fetched_at=now)
        emit(
            TickerNewsResult(
                ticker=ticker,
                status="fetched",
                window_start=since,
                window_end=now,
                items=deduplicate(cached_news(market_db, ticker, since, now)),
                fetched_at=now,
            )
        )
    return results
