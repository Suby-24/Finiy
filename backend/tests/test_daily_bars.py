"""Daily bar storage and the Massive Custom Bars parser. Synthetic data only; no network."""

from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from app.providers.massive import ProviderError
from app.schemas.chart import DailyBar
from app.services.daily_bars import last_bar_fetch, load_bars, refresh_bars, replace_bars
from app.services.market_cache import initialize_market_db
from tests.test_prices import client

# 2025-11-24 05:00 UTC = 00:00 ET, the start of that US/Eastern trading day.
T_1124 = 1763960400000
T_1125 = T_1124 + 86_400_000
BARS_PAYLOAD = {
    "ticker": "AAPL",
    "results": [
        {"o": 10, "h": 12.5, "l": 9.5, "c": 12, "v": 1500.0, "vw": 11.2, "t": T_1125},
        {"o": 11, "h": 11.5, "l": 10, "c": 10.5, "v": 1000, "t": T_1124},
    ],
}


def make_bar(day: date, close: str, ticker: str = "AAPL") -> DailyBar:
    price = D(close)
    return DailyBar(
        ticker=ticker, bar_date=day, open=price, high=price, low=price, close=price, volume=D(1)
    )


@pytest.fixture
def market_db(tmp_path: Path) -> Path:
    path = tmp_path / "private" / "market_cache.sqlite3"
    initialize_market_db(path)
    return path


class FakeBars:
    def __init__(self, bars=None, error: Exception | None = None):
        self.bars, self.error, self.calls = bars or [], error, []

    def daily_bars(self, ticker, start, end):
        self.calls.append((ticker, start, end))
        if self.error:
            raise self.error
        return self.bars


def test_custom_bars_request_and_parse_sorted_by_date() -> None:
    massive, http = client([(200, BARS_PAYLOAD)])
    bars = massive.daily_bars("aapl", date(2024, 12, 1), date(2026, 12, 1))
    url, headers = http.calls[0]
    parsed = urlparse(url)
    assert parsed.path == "/v2/aggs/ticker/AAPL/range/1/day/2024-12-01/2026-12-01"
    assert parse_qs(parsed.query) == {"adjusted": ["true"], "sort": ["asc"], "limit": ["50000"]}
    assert "test-key" not in url and headers["Authorization"] == "Bearer test-key"
    assert [b.bar_date for b in bars] == [date(2025, 11, 24), date(2025, 11, 25)]
    first, second = bars
    assert (first.close, first.volume, first.vwap) == (D("10.5"), D(1000), None)
    assert (second.high, second.vwap) == (D("12.5"), D("11.2"))


@pytest.mark.parametrize(
    "result",
    [
        {"o": 10, "h": 12, "l": 9, "c": 11, "t": T_1124},  # no volume
        {"o": 10, "h": 9, "l": 9.5, "c": 11, "v": 1, "t": T_1124},  # high < low
        {"o": 10, "h": 12, "l": 9, "c": 0, "v": 1, "t": T_1124},  # zero close
        "bad",
    ],
)
def test_malformed_bar_rejects_whole_response(result) -> None:
    massive, _ = client([(200, {"results": [result]})])
    with pytest.raises(ProviderError):
        massive.daily_bars("AAPL", date(2026, 1, 1), date(2026, 2, 1))


def test_missing_results_means_no_bars() -> None:
    massive, _ = client([(200, {"resultsCount": 0})])
    assert massive.daily_bars("AAPL", date(2026, 1, 1), date(2026, 2, 1)) == []


def test_replace_bars_swaps_one_ticker_and_keeps_others(market_db: Path) -> None:
    fetched = datetime(2026, 12, 3, 15, tzinfo=UTC)
    replace_bars(
        market_db,
        "AAPL",
        [make_bar(date(2026, 1, 2), "1"), make_bar(date(2026, 1, 5), "2")],
        date(2024, 12, 3),
        date(2026, 12, 3),
        fetched,
    )
    replace_bars(
        market_db,
        "MSFT",
        [make_bar(date(2026, 1, 2), "3", "MSFT")],
        date(2024, 12, 3),
        date(2026, 12, 3),
        fetched,
    )
    replace_bars(
        market_db,
        "AAPL",
        [make_bar(date(2026, 1, 6), "4")],
        date(2024, 12, 3),
        date(2026, 12, 3),
        fetched,
    )
    assert [b.close for b in load_bars(market_db, "aapl")] == [D(4)]
    assert [b.close for b in load_bars(market_db, "MSFT")] == [D(3)]
    assert last_bar_fetch(market_db, "AAPL")["fetched_at"] == fetched.isoformat()
    with pytest.raises(ValueError):
        replace_bars(
            market_db,
            "AAPL",
            [make_bar(date(2026, 1, 6), "4", "MSFT")],
            date(2024, 12, 3),
            date(2026, 12, 3),
            fetched,
        )
    assert [b.close for b in load_bars(market_db, "AAPL")] == [D(4)]


def test_missing_cache_reads_as_empty(tmp_path: Path) -> None:
    assert load_bars(tmp_path / "none.sqlite3", "AAPL") == []
    assert last_bar_fetch(tmp_path / "none.sqlite3", "AAPL") is None


def test_refresh_requests_two_years_and_skips_same_eastern_day(market_db: Path) -> None:
    provider = FakeBars([make_bar(date(2026, 12, 2), "5")])
    now = datetime(2026, 12, 3, 4, tzinfo=UTC)  # 23:00 ET on 12-02
    assert refresh_bars(market_db, "AAPL", provider, now)["status"] == "updated"
    assert provider.calls == [("AAPL", date(2024, 12, 2), date(2026, 12, 2))]
    later_same_day = datetime(2026, 12, 3, 4, 30, tzinfo=UTC)
    assert refresh_bars(market_db, "AAPL", provider, later_same_day) == {
        "ticker": "AAPL",
        "status": "skipped",
        "count": 1,
    }
    assert len(provider.calls) == 1
    refresh_bars(market_db, "AAPL", provider, later_same_day, force=True)
    next_day = datetime(2026, 12, 3, 15, tzinfo=UTC)
    refresh_bars(market_db, "AAPL", provider, next_day)
    assert len(provider.calls) == 3


def test_refresh_failure_or_empty_keeps_stored_bars(market_db: Path) -> None:
    now = datetime(2026, 12, 3, 15, tzinfo=UTC)
    refresh_bars(market_db, "AAPL", FakeBars([make_bar(date(2026, 12, 2), "5")]), now)
    for provider in (FakeBars(error=ProviderError("HTTP 500")), FakeBars([])):
        with pytest.raises(ProviderError):
            refresh_bars(market_db, "AAPL", provider, now, force=True)
    assert [b.close for b in load_bars(market_db, "AAPL")] == [D(5)]


@pytest.mark.parametrize(
    ("stamp", "day"),
    [
        (datetime(2026, 10, 30, 4, tzinfo=UTC), date(2026, 10, 30)),  # midnight ET, summer time
        (datetime(2026, 12, 4, 5, tzinfo=UTC), date(2026, 12, 4)),  # midnight ET, winter time
        (datetime(2026, 12, 7, 2, tzinfo=UTC), date(2026, 12, 7)),  # since 2026-12-07: 21:00 ET
    ],
)
def test_bar_and_price_dates_are_the_utc_date(stamp: datetime, day: date) -> None:
    t = int(stamp.timestamp() * 1000)
    raw = {"o": 10, "h": 12, "l": 9, "c": 11, "v": 1, "t": t}
    massive, _ = client([(200, {"results": [raw]}), (200, {"results": [{"T": "AAPL", **raw}]})])
    assert massive.daily_bars("AAPL", day, day)[0].bar_date == day
    assert massive.previous_close("AAPL").price_date == day


def test_weekend_bar_date_is_rejected() -> None:
    t = int(datetime(2026, 12, 6, 2, tzinfo=UTC).timestamp() * 1000)  # Sunday
    raw = {"T": "AAPL", "o": 10, "h": 12, "l": 9, "c": 11, "v": 1, "t": t}
    massive, _ = client([(200, {"results": [raw]})] * 2)
    with pytest.raises(ProviderError, match="weekend"):
        massive.daily_bars("AAPL", date(2026, 12, 1), date(2026, 12, 7))
    with pytest.raises(ProviderError, match="weekend"):
        massive.previous_close("AAPL")
