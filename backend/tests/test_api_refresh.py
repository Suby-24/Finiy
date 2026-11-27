import threading
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from app.providers.massive import ProviderError, ProviderNotConfigured
from app.schemas.balance import BalanceInput
from app.schemas.market import PriceQuote
from app.services.balance_store import initialize_balance_db, save_balance
from app.services.market_cache import latest_price
from tests.api_helpers import ApiClient

BALANCE = {
    "currency": "USD",
    "balance_date": "2026-11-20",
    "cash": "1",
    "holdings": [
        {"ticker": "AAPL", "quantity": "1", "average_cost": "1"},
        {"ticker": "MSFT", "quantity": "1", "average_cost": "1"},
    ],
}


class FakeProvider:
    """Synthetic provider: no network."""

    def __init__(self, fail=(), gate: threading.Event | None = None):
        self.fail, self.gate, self.calls = set(fail), gate, []

    def previous_close(self, ticker):
        if self.gate:
            self.gate.wait(5)
        self.calls.append(ticker)
        if ticker in self.fail:
            raise ProviderError("HTTP 500")
        return PriceQuote(
            ticker=ticker,
            price=Decimal("10.5"),
            price_date=date(2026, 11, 26),
            source="massive",
            fetched_at=datetime.now(UTC),
        )

    def news(self, ticker, since, until):
        self.calls.append(ticker)
        return []


@pytest.fixture
def api(tmp_path: Path) -> ApiClient:
    client = ApiClient(tmp_path / "private")
    initialize_balance_db(client.settings.balance_db)
    save_balance(client.settings.balance_db, BalanceInput.model_validate(BALANCE), confirm=True)
    return client


def _use(api, provider):
    api.app.state.provider_factory = lambda: provider


def test_price_refresh_job_progress_and_log(api) -> None:
    provider = FakeProvider(fail={"MSFT"})
    _use(api, provider)
    job = api.post("/api/prices/refresh", json={}).json()["job"]
    assert job["total"] == 2
    done = api.app.state.jobs.wait(job["id"])
    assert done["status"] == "succeeded" and done["done"] == 2
    assert [i["status"] for i in done["items"]] == ["updated", "failed"]
    polled = api.get(f"/api/jobs/{job['id']}").json()["job"]
    assert polled["result"] == {"updated": 1}
    assert latest_price(api.settings.market_db, "AAPL").price == Decimal("10.5")
    log = api.get("/api/refresh-log").json()["entries"][0]
    assert (log["kind"], log["succeeded"], log["failed"]) == ("price", ["AAPL"], ["MSFT"])


def test_only_one_job_at_a_time(api) -> None:
    gate = threading.Event()
    _use(api, FakeProvider(gate=gate))
    first = api.post("/api/prices/refresh", json={}).json()["job"]
    second = api.post("/api/news/refresh", json={})
    assert second.status_code == 409 and second.json()["error"]["code"] == "job_running"
    gate.set()
    assert api.app.state.jobs.wait(first["id"])["status"] == "succeeded"
    assert api.post("/api/news/refresh", json={}).status_code == 200


def test_news_refresh_job(api) -> None:
    provider = FakeProvider()
    _use(api, provider)
    job = api.post("/api/news/refresh", json={"days": 7, "force": True}).json()["job"]
    done = api.app.state.jobs.wait(job["id"])
    assert done["status"] == "succeeded" and provider.calls == ["AAPL", "MSFT"]
    assert api.get("/api/refresh-log").json()["entries"][0]["kind"] == "news"


def test_missing_key_reported_before_job(api) -> None:
    def factory():
        raise ProviderNotConfigured("Set MASSIVE_API_KEY")

    api.app.state.provider_factory = factory
    response = api.post("/api/prices/refresh", json={})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "provider_not_configured"


def test_demo_mode_blocks_external_refresh(tmp_path) -> None:
    demo = ApiClient(tmp_path / "demo", demo=True)
    _use(demo, FakeProvider())
    assert demo.post("/api/prices/refresh", json={}).json()["error"]["code"] == "demo_mode"
    assert demo.post("/api/news/refresh", json={}).status_code == 403


def test_no_tickers_and_bad_tickers(tmp_path, api) -> None:
    empty = ApiClient(tmp_path / "empty")
    _use(empty, FakeProvider())
    assert empty.post("/api/prices/refresh", json={}).json()["error"]["code"] == "no_tickers"
    _use(api, FakeProvider())
    assert api.post("/api/prices/refresh", json={"tickers": ["../x"]}).status_code == 422


def test_job_errors_are_reported(api) -> None:
    class Broken(FakeProvider):
        def previous_close(self, ticker):
            raise RuntimeError("boom")

    _use(api, Broken())
    job = api.post("/api/prices/refresh", json={}).json()["job"]
    done = api.app.state.jobs.wait(job["id"])
    assert done["status"] == "failed" and "boom" in done["error"]


def test_unknown_job(api) -> None:
    assert api.get("/api/jobs/nope").status_code == 404
