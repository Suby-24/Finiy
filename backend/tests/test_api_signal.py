"""GET /api/signal/{ticker} on synthetic stored bars (no network, not real prices)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.schemas.balance import BalanceInput
from app.services.balance_store import initialize_balance_db, save_balance
from app.services.daily_bars import replace_bars
from app.services.limits_store import parse_limits, save_limits
from app.services.market_cache import initialize_market_db, set_manual_price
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
