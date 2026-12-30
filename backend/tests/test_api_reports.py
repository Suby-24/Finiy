"""Publishing the daily report with a fake provider and temporary databases (no network)."""

import threading
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from app.providers.massive import ProviderError, ProviderNotConfigured, ProviderRateLimited
from app.schemas.balance import BalanceInput
from app.schemas.market import NewsItem
from app.services.balance_store import initialize_balance_db, save_balance
from app.services.daily_bars import load_bars, replace_bars
from app.services.market_cache import initialize_market_db, list_refresh_log
from tests.api_helpers import ApiClient
from tests.test_daily_report import series

TODAY = datetime.now(UTC).date()
LAST = TODAY - timedelta(days=2)
while LAST.weekday() >= 5:
    LAST -= timedelta(days=1)
CLOSES = {
    "SPY": ["500", "502"],
    "AAA": ["80", "72"],
    "BBB": ["40", "42"],
    "CCC": ["10", "11"],
    "DDD": ["10", "11"],
}


def save(api, tickers=("AAA", "BBB"), cost="50") -> None:
    data = {
        "currency": "USD",
        "balance_date": "2025-01-02",
        "cash": "1000",
        "holdings": [{"ticker": t, "quantity": "10", "average_cost": cost} for t in tickers],
    }
    save_balance(api.settings.balance_db, BalanceInput.model_validate(data), confirm=True)


class FakeProvider:
    def __init__(self, fail=None, closes=None, gate=None):
        self.fail, self.closes, self.gate = fail or {}, CLOSES | (closes or {}), gate
        self.bar_calls, self.news_calls = [], []

    def daily_bars(self, ticker, start, end):
        if self.gate:
            self.gate.wait(5)
        assert isinstance(start, date) and isinstance(end, date)
        self.bar_calls.append(ticker)
        if ticker in self.fail:
            raise self.fail[ticker]
        return series(ticker, self.closes[ticker], last=LAST)

    def news(self, ticker, since, until):
        assert isinstance(since, datetime) and isinstance(until, datetime)
        self.news_calls.append(ticker)
        if "news" in self.fail:
            raise self.fail["news"]
        return [
            NewsItem(
                provider_id=f"{ticker}-{i}",
                tickers=[ticker],
                title=f"[합성] {ticker} 기사 {i}",
                description=None,
                content_scope="title_only",
                publisher="Example",
                url=f"https://example.com/{ticker}/{i}",
                published_at=until - timedelta(hours=i + 1),
                source="massive",
                fetched_at=until,
            )
            for i in range(5)
        ]


@pytest.fixture
def api(tmp_path: Path) -> ApiClient:
    client = ApiClient(tmp_path / "private")
    initialize_balance_db(client.settings.balance_db)
    save(client)
    client.app.state.gemini_factory = lambda: pytest.fail("Gemini must not be used")
    return client


def publish(api, provider) -> dict:
    api.app.state.provider_factory = lambda: provider
    response = api.post("/api/reports/daily", json={})
    assert response.status_code == 200, response.text
    return api.app.state.jobs.wait(response.json()["job"]["id"])


def read(api, day=LAST) -> dict:
    return api.get(f"/api/reports/daily/{day}").json()["report"]


def test_publish_and_read(api) -> None:
    provider = FakeProvider()
    job = publish(api, provider)
    assert job["status"] == "succeeded", job["error"]
    assert job["result"] == {"report_date": LAST.isoformat(), "status": "complete"}
    assert (job["done"], job["total"]) == (4, 4)
    assert provider.bar_calls == ["SPY", "AAA", "BBB"]
    assert provider.news_calls == ["AAA", "BBB"]  # -10% and +5%, larger impact first
    report = read(api)
    assert report["change"]["amount"] == "-60.00" and report["version"] == 1
    assert [len(n["items"]) for n in report["news"]] == [3, 3]
    listed = api.get("/api/reports/daily").json()["reports"]
    assert [r["report_date"] for r in listed] == [LAST.isoformat()]
    kinds = [(e["kind"], e["note"]) for e in list_refresh_log(api.settings.market_db)]
    assert kinds == [("news", "daily report"), ("bars", "daily report")]


def test_publishing_again_only_checks_spy_and_replaces(api) -> None:
    publish(api, FakeProvider())
    save(api, cost="40")
    again = FakeProvider()
    job = publish(api, again)
    assert again.bar_calls == ["SPY"] and again.news_calls == []  # news cached for 6 hours
    assert [i.get("status") for i in job["items"]] == ["updated", "skipped", "skipped", "news"]
    assert read(api)["holdings"][0]["average_cost"] == "40"
    assert len(api.get("/api/reports/daily").json()["reports"]) == 1


def test_bars_fetched_before_the_close_are_fetched_again(api) -> None:
    initialize_market_db(api.settings.market_db)
    noon = datetime(LAST.year, LAST.month, LAST.day, 17, tzinfo=UTC)
    intraday = series("AAA", ["80", "1"], last=LAST)
    replace_bars(api.settings.market_db, "AAA", intraday, LAST, LAST, noon)
    provider = FakeProvider()
    publish(api, provider)
    assert "AAA" in provider.bar_calls and read(api)["split_tickers"] == []
    assert read(api)["holdings"][0]["close"] == "72"


def test_spy_failure_publishes_nothing_and_keeps_old_reports(api) -> None:
    publish(api, FakeProvider())
    before = read(api)
    provider = FakeProvider(fail={"SPY": ProviderError("HTTP 500")})
    job = publish(api, provider)
    assert job["status"] == "failed" and provider.bar_calls == ["SPY"]
    assert read(api) == before
    assert list_refresh_log(api.settings.market_db)[0]["failed"] == ["SPY"]


def test_one_failure_is_partial(api) -> None:
    job = publish(api, FakeProvider(fail={"AAA": ProviderError("HTTP 500")}))
    assert job["result"]["status"] == "partial"
    report = read(api)
    data = next(c for c in report["checks"] if c["kind"] == "data")
    assert (data["ticker"], data["fetch_error"]) == ("AAA", "provider_error")
    assert report["change"]["pct"] is None and report["change"]["covered"] == 1
    retry = FakeProvider()
    publish(api, retry)
    assert retry.bar_calls == ["SPY", "AAA"] and read(api)["status"] == "complete"


def test_rate_limit_stops_every_later_call(api) -> None:
    save(api, ("AAA", "BBB", "CCC"))
    provider = FakeProvider(fail={"BBB": ProviderRateLimited("HTTP 429")})
    publish(api, provider)
    assert provider.bar_calls == ["SPY", "AAA", "BBB"] and provider.news_calls == []
    report = read(api)
    assert report["news"] == [{"ticker": "AAA", "items": [], "failed": True}]
    errors = {c["ticker"]: c["fetch_error"] for c in report["checks"] if c["kind"] == "data"}
    assert errors == {"BBB": "rate_limited", "CCC": "rate_limited"}


def test_news_failure_keeps_a_complete_report_and_at_most_three(api) -> None:
    save(api, ("AAA", "BBB", "CCC", "DDD"))
    provider = FakeProvider(fail={"news": ProviderError("HTTP 500")})
    job = publish(api, provider)
    assert job["result"]["status"] == "complete" and len(provider.news_calls) == 3
    assert all(n["failed"] for n in read(api)["news"])


def test_split_warning_stays_until_the_cost_changes(api) -> None:
    initialize_market_db(api.settings.market_db)
    old = series("AAA", ["160", "160"], last=LAST - timedelta(days=7))
    replace_bars(api.settings.market_db, "AAA", old, LAST, LAST, datetime.now(UTC))
    day = old[-1].bar_date
    closes = ["80"] * 12
    provider = FakeProvider(closes={"AAA": closes})
    publish(api, provider)
    assert any(b.bar_date == day for b in load_bars(api.settings.market_db, "AAA"))
    assert read(api)["split_tickers"] == ["AAA"]
    publish(api, provider)
    assert read(api)["split_tickers"] == ["AAA"]
    save(api, cost="25")
    publish(api, provider)
    assert read(api)["split_tickers"] == []


def test_refused_before_any_call(api, tmp_path: Path) -> None:
    def code(client, **kw):
        response = client.post("/api/reports/daily", json={}, **kw)
        return response.status_code, response.json()["error"]["code"]

    provider = FakeProvider()
    api.app.state.provider_factory = lambda: provider
    assert code(api, origin="https://evil.example")[0] == 403
    assert api.post("/api/reports/daily", json={"tickers": ["AAA"]}).status_code == 422

    def missing():
        raise ProviderNotConfigured("no key")

    api.app.state.provider_factory = missing
    assert code(api) == (400, "provider_not_configured")
    assert code(ApiClient(tmp_path / "empty")) == (400, "no_tickers")
    assert code(ApiClient(tmp_path / "demo", demo=True)) == (403, "demo_mode")
    assert provider.bar_calls == []


def test_one_job_at_a_time(api) -> None:
    gate = threading.Event()
    api.app.state.provider_factory = lambda: FakeProvider(gate=gate)
    job = api.post("/api/reports/daily", json={}).json()["job"]
    assert api.post("/api/reports/daily", json={}).status_code == 409
    gate.set()
    assert api.app.state.jobs.wait(job["id"])["status"] == "succeeded"


def test_unknown_or_bad_date(api) -> None:
    assert api.get("/api/reports/daily").json() == {"reports": []}
    response = api.get("/api/reports/daily/2026-01-06")
    assert (response.status_code, response.json()["error"]["code"]) == (404, "report_not_found")
    assert api.get("/api/reports/daily/nope").status_code == 422
