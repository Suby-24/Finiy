"""GET /api/signal/{ticker} on synthetic stored bars (no network, not real prices)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.providers.massive import ProviderError
from app.schemas.balance import BalanceInput
from app.services.balance_store import initialize_balance_db, save_balance
from app.services.daily_bars import replace_bars
from app.services.limits_store import parse_limits, save_limits
from app.services.market_cache import initialize_market_db, list_refresh_log, set_manual_price
from tests.api_helpers import ApiClient
from tests.test_api_refresh import BALANCE
from tests.test_signal_score import make_bars, wave


@pytest.fixture
def api(tmp_path: Path) -> ApiClient:
    client = ApiClient(tmp_path / "private")
    initialize_balance_db(client.settings.balance_db)
    save_balance(client.settings.balance_db, BalanceInput.model_validate(BALANCE), confirm=True)
    initialize_market_db(client.settings.market_db)
    return client


def _store(api, ticker, count=306):
    bars = make_bars(ticker, wave(count))
    replace_bars(
        api.settings.market_db, ticker, bars, bars[0].bar_date, bars[-1].bar_date, datetime.now(UTC)
    )


def test_no_bars_is_404(api) -> None:
    response = api.get("/api/signal/AAPL")
    assert response.status_code == 404 and response.json()["error"]["code"] == "no_bars"


def test_held_ticker_has_sell_score_and_weight_limit(api) -> None:
    _store(api, "AAPL")
    _store(api, "SPY")
    body = api.get("/api/signal/aapl").json()
    signal = body["signal"]
    assert body["held"] is True and signal["ticker"] == "AAPL"
    assert signal["buy_score"] == "56.8" and signal["buy_verdict"] == "watch"
    assert signal["sell_score"] == "32.4" and signal["sell_verdict"] == "none"
    assert "stale_bars" in signal["warnings"]  # synthetic bars end in 2025
    # No cached prices -> valuation incomplete -> F1 unknown
    assert body["weight_limit"]["status"] == "unknown"
    assert body["benchmark"]["ticker"] == "SPY" and body["benchmark"]["fetch"]["fetched_at"]


def test_unheld_ticker_hides_sell_and_missing_spy_blocks_total(api) -> None:
    _store(api, "XYZ")
    body = api.get("/api/signal/XYZ").json()
    signal = body["signal"]
    assert body["held"] is False and body["weight_limit"] is None
    assert signal["sell_score"] is None and signal["sell_verdict"] is None
    b1 = next(v for v in signal["variables"] if v["key"] == "B1")
    assert b1["reason"] == "no_benchmark" and signal["buy_score"] is None
    assert body["benchmark"]["fetch"] is None


def test_weight_limit_exceeded_is_reported(api) -> None:
    _store(api, "AAPL")
    for ticker in ("AAPL", "MSFT"):
        set_manual_price(api.settings.market_db, ticker, "10", "2026-11-20")
    save_limits(api.settings.balance_db, parse_limits("10", {}), confirm=True)
    weight = api.get("/api/signal/AAPL").json()["weight_limit"]
    assert weight["status"] == "exceeded" and weight["limit_pct"] == "10"


def test_spy_scores_against_itself(api) -> None:
    _store(api, "SPY")
    b1 = next(
        v for v in api.get("/api/signal/SPY").json()["signal"]["variables"] if v["key"] == "B1"
    )
    assert b1["raw"] == "0.00"


def test_validation_and_demo(api, tmp_path: Path) -> None:
    assert api.get("/api/signal/bad$tick").status_code == 422
    demo = ApiClient(tmp_path / "demo", demo=True)
    response = demo.get("/api/signal/AAPL")
    assert response.status_code == 403 and response.json()["error"]["code"] == "demo_mode"


class FakeBarProvider:
    """Synthetic bars, no network. Fails for tickers in `fail`."""

    def __init__(self, fail=()):
        self.fail, self.calls = set(fail), []

    def daily_bars(self, ticker, start, end):
        self.calls.append(ticker)
        if ticker in self.fail:
            raise ProviderError("HTTP 500")
        return make_bars(ticker, wave(420))


def test_bulk_bars_refresh_continues_after_a_failure(api) -> None:
    provider = FakeBarProvider(fail={"BAD"})
    api.app.state.provider_factory = lambda: provider
    response = api.post("/api/signal/bars/refresh", json={"tickers": ["xyz", "BAD", "SPY", "XYZ"]})
    assert response.status_code == 200, response.text
    job = api.app.state.jobs.wait(response.json()["job"]["id"])
    assert job["status"] == "succeeded" and job["result"] == {"updated": 2, "failed": 1}
    assert provider.calls == ["XYZ", "BAD", "SPY"]  # duplicates removed, order kept
    entry = list_refresh_log(api.settings.market_db)[0]
    assert (entry["kind"], entry["succeeded"], entry["failed"]) == ("bars", ["XYZ", "SPY"], ["BAD"])


def test_backtest_saves_lists_and_deletes(api) -> None:
    _store(api, "XYZ", 420)
    _store(api, "SPY", 420)
    body = {
        "tickers": ["XYZ", "NONE"],
        "alternatives": [{"A1": 40, "A3": 40, "B1": 0, "B2": 0, "C1": 20}],
    }
    response = api.post("/api/signal/backtest", json=body)
    assert response.status_code == 200, response.text
    run = response.json()
    assert run["result"]["missing"] == ["NONE"]
    assert [r["weights"]["A1"] for r in run["result"]["results"]] == [25, 40]
    runs = api.get("/api/signal/backtests").json()["runs"]
    assert [r["id"] for r in runs] == [run["id"]]
    assert runs[0]["results"] == run["result"]["results"]
    assert api.delete(f"/api/signal/backtests/{run['id']}", json={}).status_code == 200
    assert api.get("/api/signal/backtests").json()["runs"] == []
    assert api.delete(f"/api/signal/backtests/{run['id']}", json={}).status_code == 404


def test_backtest_validation(api) -> None:
    _store(api, "XYZ", 420)
    response = api.post("/api/signal/backtest", json={"tickers": ["XYZ"]})
    assert response.status_code == 400 and response.json()["error"]["code"] == "no_benchmark"
    bad_weights = {
        "tickers": ["XYZ"],
        "alternatives": [{"A1": 50, "A3": 50, "B1": 50, "B2": 0, "C1": 0}],
    }
    assert api.post("/api/signal/backtest", json=bad_weights).status_code == 422
    too_many = {"tickers": [f"T{i}" for i in range(31)]}
    assert api.post("/api/signal/backtest", json=too_many).status_code == 422
    four_alts = {
        "tickers": ["XYZ"],
        "alternatives": [{"A1": 20, "A3": 20, "B1": 20, "B2": 20, "C1": 20}] * 4,
    }
    assert api.post("/api/signal/backtest", json=four_alts).status_code == 422
    assert api.post("/api/signal/backtest", json={"tickers": ["bad$"]}).status_code == 422


def test_backtest_routes_need_local_origin_and_no_demo(api, tmp_path: Path) -> None:
    response = api.post(
        "/api/signal/backtest", json={"tickers": ["XYZ"]}, origin="https://evil.example"
    )
    assert response.status_code == 403
    demo = ApiClient(tmp_path / "demo2", demo=True)
    for response in (
        demo.get("/api/signal/backtests"),
        demo.post("/api/signal/backtest", json={"tickers": ["XYZ"]}),
        demo.post("/api/signal/bars/refresh", json={"tickers": ["XYZ"]}),
        demo.delete("/api/signal/backtests/1", json={}),
    ):
        assert response.status_code == 403 and response.json()["error"]["code"] == "demo_mode"
