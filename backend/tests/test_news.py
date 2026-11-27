import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.providers.massive import MassiveClient, ProviderError, ProviderRateLimited
from app.schemas.market import NewsItem
from app.services.market_cache import initialize_market_db
from app.services.news import collect_news, deduplicate

NOW = datetime(2026, 11, 27, 15, 0, tzinfo=UTC)


def item(pid, title, url, days_ago=1, description="Provided summary.", tickers=("AAPL",)):
    return NewsItem(
        provider_id=pid,
        tickers=list(tickers),
        title=title,
        description=description,
        content_scope="title_and_description" if description else "title_only",
        publisher="Example Wire",
        url=url,
        published_at=NOW - timedelta(days=days_ago),
        source="massive",
        fetched_at=NOW,
    )


class FakeNews:
    def __init__(self, batches):
        self.batches = list(batches)
        self.calls = []

    def news(self, ticker, since, until):
        self.calls.append((ticker, since, until))
        batch = self.batches.pop(0)
        if isinstance(batch, Exception):
            raise batch
        return batch


@pytest.fixture
def market_db(tmp_path: Path) -> Path:
    path = tmp_path / "private" / "market_cache.sqlite3"
    initialize_market_db(path)
    return path


def test_deduplicate_by_id_url_and_title_prefers_description() -> None:
    a = item("1", "Apple unveils thing", "https://ex.com/a?utm_source=x", description=None)
    b = item("2", "Apple Unveils Thing!", "https://ex.com/other")  # same title
    c = item("3", "Different", "https://EX.com/a/")  # same URL as a
    d = item("1", "Totally different", "https://ex.com/z")  # same id as a
    e = item("4", "Unique story", "https://ex.com/u", days_ago=2)
    result = deduplicate([a, b, c, d, e])
    assert len(result) == 2
    assert result[0].description is not None
    assert result[1].provider_id == "4"


def test_collect_fetches_filters_window_and_caches(market_db: Path) -> None:
    provider = FakeNews(
        [
            [
                item("1", "Recent", "https://ex.com/1", days_ago=1),
                item("2", "Too old", "https://ex.com/2", days_ago=8),
                item("3", "Recent dup", "https://ex.com/1", days_ago=1),
            ]
        ]
    )
    [result] = collect_news(market_db, ["aapl"], provider, now=NOW)
    assert result.status == "fetched"
    assert [i.title for i in result.items] == ["Recent"]
    assert result.window_start == NOW - timedelta(days=7)
    _, since, until = provider.calls[0]
    assert until - since == timedelta(days=7)

    # Within TTL: served from cache without calling the provider.
    [cached] = collect_news(market_db, ["AAPL"], provider, now=NOW + timedelta(hours=1))
    assert cached.status == "cached" and [i.title for i in cached.items] == ["Recent"]
    assert len(provider.calls) == 1


def test_force_and_expired_cache_refetch(market_db: Path) -> None:
    provider = FakeNews([[], [], []])
    collect_news(market_db, ["AAPL"], provider, now=NOW)
    collect_news(market_db, ["AAPL"], provider, now=NOW, force=True)
    collect_news(market_db, ["AAPL"], provider, now=NOW + timedelta(hours=7))
    assert len(provider.calls) == 3


def test_longer_window_than_cached_refetches(market_db: Path) -> None:
    provider = FakeNews([[], []])
    collect_news(market_db, ["AAPL"], provider, now=NOW, days=3)
    collect_news(market_db, ["AAPL"], provider, now=NOW, days=7)
    assert len(provider.calls) == 2


def test_no_articles_is_a_successful_empty_result(market_db: Path) -> None:
    [result] = collect_news(market_db, ["VOO"], FakeNews([[]]), now=NOW)
    assert result.status == "fetched" and result.items == [] and result.error is None


def test_provider_error_returns_cached_items_and_error(market_db: Path) -> None:
    provider = FakeNews([[item("1", "Kept", "https://ex.com/1")], ProviderError("HTTP 500")])
    collect_news(market_db, ["AAPL"], provider, now=NOW)
    [result] = collect_news(market_db, ["AAPL"], provider, now=NOW, force=True)
    assert result.status == "failed" and result.error == "HTTP 500"
    assert [i.title for i in result.items] == ["Kept"]


def test_rate_limit_skips_remaining_tickers(market_db: Path) -> None:
    provider = FakeNews([ProviderRateLimited("429")])
    results = collect_news(market_db, ["AAPL", "VOO"], provider, now=NOW)
    assert [r.status for r in results] == ["failed", "failed"]
    assert len(provider.calls) == 1


def test_cache_only_mode_never_calls_network(market_db: Path) -> None:
    [result] = collect_news(market_db, ["AAPL"], None, now=NOW)
    assert result.status == "cached" and result.items == []
    assert result.error == "Not fetched yet; cache is empty"


@pytest.mark.parametrize("days", [0, 31])
def test_days_out_of_range(market_db: Path, days: int) -> None:
    with pytest.raises(ValueError):
        collect_news(market_db, ["AAPL"], None, days=days, now=NOW)


def test_shared_article_is_cached_once_and_visible_for_each_ticker(market_db: Path) -> None:
    shared = item("9", "Both", "https://ex.com/9", tickers=("AAPL", "VOO"))
    provider = FakeNews([[shared], [shared]])
    results = collect_news(market_db, ["AAPL", "VOO"], provider, now=NOW)
    assert [len(r.items) for r in results] == [1, 1]


def test_massive_news_parsing_marks_scope_and_drops_malformed() -> None:
    payload = {
        "results": [
            {
                "id": "n1",
                "title": "  Title  with   spaces ",
                "description": "Provider summary",
                "article_url": "https://ex.com/n1",
                "published_utc": "2026-11-26T10:00:00Z",
                "publisher": {"name": "Wire"},
                "tickers": ["aapl", "MSFT"],
            },
            {
                "id": "n2",
                "title": "No description",
                "article_url": "https://ex.com/n2",
                "published_utc": "2026-11-26T09:00:00Z",
            },
            {"id": "n3", "title": "No URL", "published_utc": "2026-11-26T09:00:00Z"},
            {
                "id": "n4",
                "title": "Bad URL",
                "article_url": "javascript:x",
                "published_utc": "2026-11-26T09:00:00Z",
            },
            {
                "id": "n5",
                "title": "Naive date",
                "article_url": "https://ex.com/5",
                "published_utc": "2026-11-26T09:00:00",
            },
            "garbage",
        ]
    }
    calls = []

    def http(url, headers, timeout):
        calls.append(url)
        return 200, json.dumps(payload).encode()

    client = MassiveClient(api_key="k", http_get=http, now=lambda: NOW, sleep=lambda _: None)
    items = client.news("AAPL", NOW - timedelta(days=7), NOW)
    assert [i.provider_id for i in items] == ["n1", "n2"]
    assert items[0].title == "Title with spaces"
    assert items[0].content_scope == "title_and_description"
    assert items[1].content_scope == "title_only" and items[1].description is None
    assert items[0].tickers == ["AAPL", "MSFT"] and items[0].publisher == "Wire"
    assert "ticker=AAPL" in calls[0] and "published_utc.gte=2026-11-20T15" in calls[0]
    assert "apiKey" not in calls[0]


def test_massive_news_without_results_key_is_empty() -> None:
    client = MassiveClient(
        api_key="k", http_get=lambda *a: (200, b'{"status":"OK"}'), sleep=lambda _: None
    )
    assert client.news("AAPL", NOW - timedelta(days=7), NOW) == []
