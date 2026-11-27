import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from app.providers.massive import (
    MassiveClient,
    ProviderError,
    ProviderNotConfigured,
    ProviderRateLimited,
)
from app.schemas.market import PriceQuote
from app.services.market_cache import (
    initialize_market_db,
    latest_price,
    set_manual_price,
    store_price,
)
from app.services.prices import refresh_prices

FIXED_NOW = datetime(2026, 11, 27, 22, 0, tzinfo=UTC)
# Fixture payloads mimic the documented /prev shape; values are synthetic.
# 1764046800000 ms = 2025-11-25T05:00:00Z = 2025-11-25 00:00 US/Eastern.
PREV_OK = {
    "ticker": "AAPL",
    "status": "OK",
    "resultsCount": 1,
    "results": [{"T": "AAPL", "c": 101.25, "o": 100, "t": 1764046800000}],
}


class FakeHttp:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, url, headers, timeout):
        self.calls.append((url, headers))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        status, payload = response
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return status, body


def client(responses, sleeps=None) -> tuple[MassiveClient, FakeHttp]:
    http = FakeHttp(responses)
    clock = iter(range(0, 10_000))
    return (
        MassiveClient(
            api_key="test-key",
            http_get=http,
            sleep=(sleeps.append if sleeps is not None else lambda _: None),
            monotonic=lambda: float(next(clock)),
            now=lambda: FIXED_NOW,
        ),
        http,
    )


@pytest.fixture
def market_db(tmp_path: Path) -> Path:
    path = tmp_path / "private" / "market_cache.sqlite3"
    initialize_market_db(path)
    return path


def test_previous_close_parses_price_date_and_sends_only_ticker() -> None:
    massive, http = client([(200, PREV_OK)])
    quote = massive.previous_close(" aapl ")
    assert quote.price == Decimal("101.25")
    assert quote.price_date == date(2025, 11, 25)
    assert quote.source == "massive" and quote.currency == "USD"
    assert quote.fetched_at == FIXED_NOW
    url, headers = http.calls[0]
    assert url == "https://api.massive.com/v2/aggs/ticker/AAPL/prev?adjusted=true"
    assert "test-key" not in url
    assert headers["Authorization"] == "Bearer test-key"


@pytest.mark.parametrize(
    "response, error",
    [
        ((429, {}), ProviderRateLimited),
        ((401, {}), ProviderError),
        ((500, {}), ProviderError),
        ((200, b"not json"), ProviderError),
        ((200, {"results": []}), ProviderError),
        ((200, {"results": [{"T": "AAPL", "c": -1, "t": 1}]}), ProviderError),
        ((200, {"results": [{"T": "MSFT", "c": 1, "t": 1}]}), ProviderError),
        ((200, {"results": [{"T": "AAPL"}]}), ProviderError),
    ],
)
def test_previous_close_errors_never_expose_key(response, error) -> None:
    massive, _ = client([response])
    with pytest.raises(error) as info:
        massive.previous_close("AAPL")
    assert "test-key" not in str(info.value)


def test_network_error_is_wrapped() -> None:
    massive, _ = client([ProviderError("Network error: URLError")])
    with pytest.raises(ProviderError):
        massive.previous_close("AAPL")


def test_rejects_unsafe_ticker_before_network() -> None:
    massive, http = client([])
    with pytest.raises(ValueError):
        massive.previous_close("../v3?x=1")
    assert http.calls == []


def test_free_plan_pacing_between_calls() -> None:
    sleeps: list[float] = []
    massive, _ = client([(200, PREV_OK), (200, PREV_OK)], sleeps)
    massive.previous_close("AAPL")
    massive.previous_close("AAPL")
    assert len(sleeps) == 1 and sleeps[0] > 10


def test_from_env_requires_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
    with pytest.raises(ProviderNotConfigured):
        MassiveClient.from_env()
    monkeypatch.setenv("MASSIVE_API_KEY", "abc")
    assert MassiveClient.from_env().api_key == "abc"
    assert "abc" not in repr(MassiveClient.from_env())


def test_manual_price_roundtrip_and_validation(market_db: Path) -> None:
    quote = set_manual_price(market_db, " voo ", "512.3456", "2026-11-26")
    assert latest_price(market_db, "VOO") == quote
    assert str(latest_price(market_db, "VOO").price) == "512.3456"
    for price, day in [
        ("0", "2026-11-26"),
        ("abc", "2026-11-26"),
        ("1", "2026-1-1"),
        ("1", "2999-01-01"),
        ("NaN", "2026-11-26"),
    ]:
        with pytest.raises(ValueError):
            set_manual_price(market_db, "VOO", price, day)


def test_latest_price_prefers_newest_date_then_newest_record(market_db: Path) -> None:
    def q(day, source, price, minute):
        return PriceQuote(
            ticker="AAPL",
            price=Decimal(price),
            price_date=date.fromisoformat(day),
            source=source,
            fetched_at=datetime(2026, 11, 27, 12, minute, tzinfo=UTC),
        )

    store_price(market_db, q("2026-11-25", "massive", "10", 0))
    store_price(market_db, q("2026-11-26", "massive", "11", 1))
    store_price(market_db, q("2026-11-26", "manual", "12", 2))
    assert latest_price(market_db, "AAPL").price == Decimal("12")
    store_price(market_db, q("2026-11-24", "manual", "9", 3))
    assert latest_price(market_db, "AAPL").price == Decimal("12")


def test_cache_missing_file_returns_none_and_store_requires_init(tmp_path: Path) -> None:
    missing = tmp_path / "missing.sqlite3"
    assert latest_price(missing, "AAPL") is None
    assert not missing.exists()
    with pytest.raises(FileNotFoundError):
        set_manual_price(missing, "AAPL", "1", "2026-11-26")


def test_refresh_partial_failure_keeps_cached_price_and_date(market_db: Path) -> None:
    old = set_manual_price(market_db, "MSFT", "300", "2026-11-20")
    msft_fail = (500, {})
    massive, _ = client([(200, PREV_OK), msft_fail, (200, {"results": []})])
    results = refresh_prices(market_db, ["AAPL", "MSFT", "aapl", "NVDA"], massive)
    assert [(r.ticker, r.status) for r in results] == [
        ("AAPL", "updated"),
        ("MSFT", "failed"),
        ("NVDA", "failed"),
    ]
    assert results[1].cached == old and results[1].cached.price_date == date(2026, 11, 20)
    assert results[2].cached is None
    assert latest_price(market_db, "AAPL").source == "massive"


def test_refresh_stops_calling_after_rate_limit(market_db: Path) -> None:
    massive, http = client([(429, {})])
    results = refresh_prices(market_db, ["AAPL", "MSFT", "VOO"], massive)
    assert [r.status for r in results] == ["failed"] * 3
    assert len(http.calls) == 1
    assert "Skipped after rate limit" in results[2].error
