"""Massive (formerly Polygon.io) REST adapter for end-of-day prices and news metadata.

Free "Stocks Basic" plan per official docs read on 2026-11-27: 5 requests/minute,
end-of-day data, 2 years of history, personal/non-professional use only, no redistribution.
Live check 2026-11-28 (user-approved, AAPL): base URL, Bearer header, /prev and /reference/news
response shapes confirmed. Only the ticker (and a date window for news) is sent.
Custom Bars (/v2/aggs/ticker/{T}/range/1/day/...) live check 2026-12-03 (user-approved, AAPL):
501 bars for 2 years in one response (no next_url), fields o/h/l/c/v/vw/n/t.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation

from app.schemas.chart import DailyBar
from app.schemas.market import NewsItem, PriceQuote
from app.services.tickers import normalize_ticker

BASE_URL = "https://api.massive.com"
API_KEY_ENV = "MASSIVE_API_KEY"
FREE_PLAN_MIN_INTERVAL_SECONDS = 12.5  # 5 requests per minute, with a small margin


class ProviderError(RuntimeError):
    """A provider call failed; the message never includes the API key."""


class ProviderNotConfigured(ProviderError):
    pass


class ProviderRateLimited(ProviderError):
    pass


# (url, headers, timeout) -> (HTTP status, body bytes)
HttpGet = Callable[[str, dict[str, str], float], tuple[int, bytes]]


def urllib_get(url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(2_000_000)
    except urllib.error.HTTPError as error:
        return error.code, error.read(10_000)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise ProviderError(f"Network error: {type(error).__name__}") from None


@dataclass
class MassiveClient:
    api_key: str = field(repr=False)
    http_get: HttpGet = urllib_get
    timeout: float = 15.0
    min_interval: float = FREE_PLAN_MIN_INTERVAL_SECONDS
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    _last_call: float | None = field(default=None, init=False, repr=False)

    @classmethod
    def from_env(cls, **kwargs) -> "MassiveClient":
        key = os.environ.get(API_KEY_ENV, "").strip()
        if not key:
            raise ProviderNotConfigured(f"Set {API_KEY_ENV} to use Massive (free key required)")
        return cls(api_key=key, **kwargs)

    def _get(self, path: str, params: dict[str, str] | None = None) -> dict:
        if self._last_call is not None:
            wait = self.min_interval - (self.monotonic() - self._last_call)
            if wait > 0:
                self.sleep(wait)
        url = BASE_URL + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        # Key goes in a header, not the URL, so it does not end up in URL logs.
        headers = {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"}
        try:
            status, body = self.http_get(url, headers, self.timeout)
        finally:
            self._last_call = self.monotonic()
        if status == 429:
            raise ProviderRateLimited("Massive rate limit reached (HTTP 429)")
        if status in (401, 403):
            raise ProviderError(f"Massive rejected the request (HTTP {status}); check the key/plan")
        if status != 200:
            raise ProviderError(f"Massive returned HTTP {status}")
        try:
            payload = json.loads(body)
        except ValueError:
            raise ProviderError("Massive returned invalid JSON") from None
        if not isinstance(payload, dict):
            raise ProviderError("Massive returned an unexpected payload")
        return payload

    def previous_close(self, ticker: str) -> PriceQuote:
        """Previous trading day's close: GET /v2/aggs/ticker/{ticker}/prev (adjusted)."""
        ticker = normalize_ticker(ticker)
        payload = self._get(
            f"/v2/aggs/ticker/{urllib.parse.quote(ticker, safe='')}/prev", {"adjusted": "true"}
        )
        results = payload.get("results")
        if not isinstance(results, list) or not results:
            raise ProviderError(f"No daily price returned for {ticker}")
        bar = results[0]
        if not isinstance(bar, dict) or bar.get("T", ticker) != ticker:
            raise ProviderError(f"Unexpected price payload for {ticker}")
        try:
            close = Decimal(str(bar["c"]))
            bar_start_ms = int(bar["t"])
        except (KeyError, TypeError, ValueError, InvalidOperation):
            raise ProviderError(f"Price payload for {ticker} lacks close/timestamp") from None
        if not close.is_finite() or close <= 0:
            raise ProviderError(f"Invalid close price for {ticker}")
        trading_day = _trading_day(bar_start_ms, ticker)
        return PriceQuote(
            ticker=ticker,
            price=close,
            price_date=trading_day,
            source="massive",
            fetched_at=self.now(),
        )

    def daily_bars(self, ticker: str, start: date, end: date) -> list[DailyBar]:
        """Split-adjusted daily bars in [start, end], oldest first (one request).

        GET /v2/aggs/ticker/{ticker}/range/1/day/{start}/{end}. Only the ticker and dates are sent.
        """
        ticker = normalize_ticker(ticker)
        payload = self._get(
            f"/v2/aggs/ticker/{urllib.parse.quote(ticker, safe='')}/range/1/day/"
            f"{start.isoformat()}/{end.isoformat()}",
            {"adjusted": "true", "sort": "asc", "limit": "50000"},
        )
        results = payload.get("results")
        if results is None:
            return []
        if not isinstance(results, list):
            raise ProviderError(f"Unexpected daily bar payload for {ticker}")
        bars: dict[date, DailyBar] = {}
        for raw in results:
            bar = _parse_bar(raw, ticker)
            bars[bar.bar_date] = bar
        return [bars[day] for day in sorted(bars)]

    def news(
        self, ticker: str, since: datetime, until: datetime, limit: int = 100
    ) -> list[NewsItem]:
        """GET /v2/reference/news for one ticker within [since, until] (one page only)."""
        ticker = normalize_ticker(ticker)
        payload = self._get(
            "/v2/reference/news",
            {
                "ticker": ticker,
                "published_utc.gte": since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "published_utc.lte": until.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "order": "desc",
                "sort": "published_utc",
                "limit": str(limit),
            },
        )
        results = payload.get("results")
        if results is None:
            return []
        if not isinstance(results, list):
            raise ProviderError(f"Unexpected news payload for {ticker}")
        fetched_at = self.now()
        items = []
        for raw in results:
            item = _parse_news(raw, ticker, fetched_at)
            if item is not None:
                items.append(item)
        return items


def _trading_day(start_ms: int, ticker: str) -> date:
    """Trading day of a daily bar: the UTC date of its "t" (user decision 2026-12-22).

    Live SPY bars were stamped 04:00 or 05:00 UTC (midnight US/Eastern) through 2026-12-04 and
    02:00 UTC from 2026-12-07, which is the evening before in US/Eastern. The UTC date is the
    trading day in all three cases. A weekend date means the stamp changed again: reject it.
    """
    day = datetime.fromtimestamp(start_ms / 1000, UTC).date()
    if day.weekday() >= 5:
        raise ProviderError(f"Daily bar for {ticker} is dated on a weekend ({day})")
    return day


def _parse_bar(raw: object, ticker: str) -> DailyBar:
    """Reject the whole response on a malformed bar, so indicators never use partial data."""
    if not isinstance(raw, dict):
        raise ProviderError(f"Unexpected daily bar for {ticker}")
    try:
        values = {key: Decimal(str(raw[key])) for key in ("o", "h", "l", "c", "v")}
        vwap = Decimal(str(raw["vw"])) if raw.get("vw") is not None else None
        start_ms = int(raw["t"])
    except (KeyError, TypeError, ValueError, InvalidOperation):
        raise ProviderError(f"Daily bar for {ticker} lacks OHLCV/timestamp") from None
    if not all(value.is_finite() for value in values.values()):
        raise ProviderError(f"Invalid daily bar values for {ticker}")
    trading_day = _trading_day(start_ms, ticker)
    try:
        return DailyBar(
            ticker=ticker,
            bar_date=trading_day,
            open=values["o"],
            high=values["h"],
            low=values["l"],
            close=values["c"],
            volume=values["v"],
            vwap=vwap if vwap is not None and vwap.is_finite() and vwap > 0 else None,
        )
    except ValueError:
        raise ProviderError(f"Inconsistent daily bar for {ticker} on {trading_day}") from None


def _text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    return cleaned or None


def _parse_news(raw: object, ticker: str, fetched_at: datetime) -> NewsItem | None:
    """Keep only well-formed items; article text is never fetched or followed."""
    if not isinstance(raw, dict):
        return None
    title = _text(raw.get("title"))
    url = _text(raw.get("article_url"))
    published = _text(raw.get("published_utc"))
    if not title or not url or not published or not url.startswith(("https://", "http://")):
        return None
    try:
        published_at = datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        return None
    if published_at.tzinfo is None:
        return None
    tickers = sorted({t.upper() for t in raw.get("tickers", []) if isinstance(t, str)} | {ticker})
    description = _text(raw.get("description"))
    publisher = raw.get("publisher")
    return NewsItem(
        provider_id=_text(raw.get("id")) or url,
        tickers=tickers,
        title=title,
        description=description,
        content_scope="title_and_description" if description else "title_only",
        publisher=_text(publisher.get("name")) if isinstance(publisher, dict) else None,
        url=url,
        published_at=published_at,
        source="massive",
        fetched_at=fetched_at,
    )
