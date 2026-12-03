"""/api/chart routes with a fake provider (synthetic bars, no network)."""

from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest

from app.providers.massive import ProviderError, ProviderNotConfigured
from app.schemas.balance import BalanceInput
from app.schemas.chart import DailyBar
from app.services.balance_store import initialize_balance_db, save_balance
from app.services.market_cache import list_refresh_log
from tests.api_helpers import ApiClient
from tests.test_api_refresh import BALANCE


def synthetic_bars(ticker: str, count: int = 260) -> list[DailyBar]:
    bars, day = [], date.today() - timedelta(days=count * 7 // 5 + 3)
    while len(bars) < count:
        if day.weekday() < 5:
            close = D(100 + len(bars) % 20)
            bars.append(
                DailyBar(
                    ticker=ticker,
                    bar_date=day,
                    open=close,
                    high=close + 1,
                    low=close - 1,
                    close=close,
                    volume=D(1000),
                )
            )
        day += timedelta(days=1)
    return bars


class FakeProvider:
    def __init__(self, error: Exception | None = None):
        self.error, self.calls = error, []

    def daily_bars(self, ticker, start, end):
        self.calls.append(ticker)
        if self.error:
            raise self.error
        return synthetic_bars(ticker)


@pytest.fixture
def api(tmp_path: Path) -> ApiClient:
    client = ApiClient(tmp_path / "private")
    initialize_balance_db(client.settings.balance_db)
    save_balance(client.settings.balance_db, BalanceInput.model_validate(BALANCE), confirm=True)
    return client


def _use(api, provider):
    api.app.state.provider_factory = lambda: provider


def _refresh(api, ticker, body=None):
    response = api.post(f"/api/chart/{ticker}/refresh", json=body or {})
    assert response.status_code == 200, response.text
    return api.app.state.jobs.wait(response.json()["job"]["id"])


def test_get_before_fetch_is_404(api) -> None:
    response = api.get("/api/chart/AAPL")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "no_bars"


def test_refresh_then_analysis_for_held_and_unheld_tickers(api) -> None:
    provider = FakeProvider()
    _use(api, provider)
    job = _refresh(api, "aapl")
    assert job["status"] == "succeeded" and job["result"]["status"] == "updated"
    body = api.get("/api/chart/AAPL?period=6m").json()
    analysis = body["analysis"]
    assert body["held"] is True and body["fetch"]["fetched_at"]
    assert analysis["ticker"] == "AAPL" and analysis["period"] == "6m"
    assert analysis["bars_used"] == 126 and analysis["bars_stored"] == 260
    assert isinstance(analysis["close"], str) and len(analysis["volume_profile"]["buckets"]) == 30
    assert analysis["series"][-1]["close"] == analysis["close"]

    _refresh(api, "XYZ")
    assert api.get("/api/chart/XYZ").json()["held"] is False
    assert provider.calls == ["AAPL", "XYZ"]

    again = _refresh(api, "AAPL")
    assert again["result"]["status"] == "skipped" and provider.calls == ["AAPL", "XYZ"]
    log = list_refresh_log(api.settings.market_db)
    assert [(e["kind"], e["succeeded"]) for e in log] == [("bars", ["XYZ"]), ("bars", ["AAPL"])]


def test_refresh_failure_is_reported_and_logged(api) -> None:
    _use(api, FakeProvider(error=ProviderError("HTTP 500")))
    job = _refresh(api, "AAPL")
    assert job["status"] == "failed" and "HTTP 500" in job["error"]
    entry = list_refresh_log(api.settings.market_db)[0]
    assert (entry["kind"], entry["failed"]) == ("bars", ["AAPL"])


def test_validation_and_configuration_errors(api) -> None:
    assert api.get("/api/chart/bad$tick").status_code == 422
    assert api.get("/api/chart/AAPL?period=5y").status_code == 422
    assert api.post("/api/chart/AAPL/refresh", json={"extra": 1}).status_code == 422

    def missing():
        raise ProviderNotConfigured("Set MASSIVE_API_KEY")

    api.app.state.provider_factory = missing
    response = api.post("/api/chart/AAPL/refresh", json={})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "provider_not_configured"


def test_refresh_requires_local_origin(api) -> None:
    _use(api, FakeProvider())
    response = api.post("/api/chart/AAPL/refresh", json={}, origin="https://evil.example")
    assert response.status_code == 403


def test_demo_mode_disables_chart(tmp_path: Path) -> None:
    demo = ApiClient(tmp_path / "demo", demo=True)
    for response in (demo.get("/api/chart/AAPL"), demo.post("/api/chart/AAPL/refresh", json={})):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "demo_mode"
