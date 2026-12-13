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
    assert signal["buy_score"] == "40.8" and signal["buy_verdict"] == "none"
    assert signal["sell_score"] == "32.4" and signal["sell_verdict"] == "none"
    assert "stale_bars" in signal["warnings"]  # synthetic bars end in 2025
    # No cached prices -> valuation incomplete -> F1 unknown
    assert body["weight_limit"]["status"] == "unknown"
    assert body["benchmark"]["ticker"] == "SPY" and body["benchmark"]["fetch"]["fetched_at"]
    prices = body["sell_prices"]
    assert prices["ticker"] == "AAPL" and prices["reason"] is None
    keys = [lv["key"] for lv in prices["levels"]]
    assert keys == ["review", "resistance", "year_high", "support"]
    review = prices["levels"][0]
    assert review["reached"] is False and review["vs_cost_pct"] is not None
    brk = body["support_break"]  # held: a break in the last 5 bars or null
    assert brk is None or set(brk) == {"break_date", "support", "close", "below_pct"}


def test_unheld_ticker_hides_sell_and_missing_spy_blocks_total(api) -> None:
    _store(api, "XYZ")
    body = api.get("/api/signal/XYZ").json()
    signal = body["signal"]
    assert body["held"] is False and body["weight_limit"] is None
    assert signal["sell_score"] is None and signal["sell_verdict"] is None
    assert body["sell_prices"] is None and body["support_break"] is None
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
    assert job["status"] == "succeeded"
    assert job["result"] == {"updated": 2, "failed": 1, "forward_recorded": 1}  # SPY not recorded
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
    assert [r["weights"]["C1"] for r in run["result"]["results"]] == [70, 20]
    assert set(run["result"]["results"][0]["spread"]) == {"4w", "13w"}  # in-sample interval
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


def _validation_setup(api) -> list[str]:
    names = [f"S{i:02d}" for i in range(10)]
    for name in names:
        _store(api, name, 420)
    _store(api, "SPY", 420)
    return names


def test_validation_hides_confirm_results_until_one_set_is_confirmed(api) -> None:
    names = _validation_setup(api)
    alt = {"A1": 20, "A3": 20, "B1": 20, "B2": 20, "C1": 20}
    response = api.post("/api/signal/validations", json={"tickers": names, "alternatives": [alt]})
    assert response.status_code == 200, response.text
    run = response.json()["run"]
    assert run["confirmed_index"] is None and len(run["results"]) == 2
    assert all(r["confirm"] is None for r in run["results"])
    assert run["results"][0]["choose"]["tickers"]["spread"]["4w"]["verdict"]
    assert len(run["splits"]["tickers"]["confirm_tickers"]) == 3

    confirmed = api.post(f"/api/signal/validations/{run['id']}/confirm", json={"set_index": 1})
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()["run"]
    assert body["confirmed_index"] == 1 and body["confirmed_at"]
    assert body["results"][0]["confirm"] is None
    assert set(body["results"][1]["confirm"]) == {"tickers", "time"}

    again = api.post(f"/api/signal/validations/{run['id']}/confirm", json={"set_index": 0})
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_confirmed"
    listed = api.get("/api/signal/validations").json()["runs"]
    assert listed[0]["results"][0]["confirm"] is None and listed[0]["results"][1]["confirm"]
    assert api.delete(f"/api/signal/validations/{run['id']}", json={}).status_code == 200
    assert api.get("/api/signal/validations").json()["runs"] == []
    assert api.delete(f"/api/signal/validations/{run['id']}", json={}).status_code == 404


def test_validation_errors(api) -> None:
    _store(api, "XYZ", 420)
    response = api.post("/api/signal/validations", json={"tickers": ["XYZ"]})
    assert response.status_code == 400 and response.json()["error"]["code"] == "no_benchmark"
    _store(api, "SPY", 420)
    run = api.post("/api/signal/validations", json={"tickers": ["XYZ"]}).json()["run"]
    assert run["splits"]["tickers"]["reason"] == "too_few_tickers"
    out_of_range = api.post(f"/api/signal/validations/{run['id']}/confirm", json={"set_index": 2})
    assert out_of_range.status_code == 422
    assert api.post("/api/signal/validations/999/confirm", json={"set_index": 0}).status_code == 404
    assert api.post(f"/api/signal/validations/{run['id']}/confirm", json={}).status_code == 422


def test_forward_record_after_bar_refresh(api) -> None:
    assert api.get("/api/signal/forward").json()["forward"]["records"] == 0
    api.app.state.provider_factory = lambda: FakeBarProvider()
    response = api.post("/api/signal/bars/refresh", json={"tickers": ["SPY", "XYZ"]})
    api.app.state.jobs.wait(response.json()["job"]["id"])
    forward = api.get("/api/signal/forward").json()["forward"]
    assert (forward["records"], forward["scored"]) == (1, 1)
    assert forward["horizons"]["13w"]["pending"] == 1  # no later bars yet


def test_validation_and_forward_routes_need_local_origin_and_no_demo(api, tmp_path) -> None:
    response = api.post(
        "/api/signal/validations", json={"tickers": ["XYZ"]}, origin="https://evil.example"
    )
    assert response.status_code == 403
    demo = ApiClient(tmp_path / "demo3", demo=True)
    for response in (
        demo.get("/api/signal/validations"),
        demo.post("/api/signal/validations", json={"tickers": ["XYZ"]}),
        demo.post("/api/signal/validations/1/confirm", json={"set_index": 0}),
        demo.delete("/api/signal/validations/1", json={}),
        demo.get("/api/signal/forward"),
    ):
        assert response.status_code == 403 and response.json()["error"]["code"] == "demo_mode"
