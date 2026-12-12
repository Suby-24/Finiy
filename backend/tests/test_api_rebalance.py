"""6a API on synthetic data: plan, target weights, recommended caps (no network)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.schemas.balance import BalanceInput
from app.services.balance_store import initialize_balance_db, save_balance
from app.services.daily_bars import replace_bars
from app.services.limits_store import parse_limits, save_limits
from app.services.market_cache import initialize_market_db, set_manual_price
from app.services.targets_store import load_targets, save_targets
from tests.api_helpers import ApiClient
from tests.test_signal_score import make_bars, wave

# total 1,000: AAPL 2 x 150 = 300 (30%), VOO 1 x 400 = 400 (40%), cash 300
BALANCE = {
    "currency": "USD",
    "balance_date": "2026-11-20",
    "cash": "300.00",
    "holdings": [
        {"ticker": "AAPL", "quantity": "2", "average_cost": "80.00"},
        {"ticker": "VOO", "quantity": "1", "average_cost": "220.00"},
    ],
}


@pytest.fixture
def api(tmp_path: Path) -> ApiClient:
    client = ApiClient(tmp_path / "private")
    initialize_balance_db(client.settings.balance_db)
    save_balance(client.settings.balance_db, BalanceInput.model_validate(BALANCE), confirm=True)
    initialize_market_db(client.settings.market_db)
    return client


def _prices(api) -> None:
    set_manual_price(api.settings.market_db, "AAPL", "150", "2026-12-10")
    set_manual_price(api.settings.market_db, "VOO", "400", "2026-12-10")


def _targets(api, per):
    return api.post("/api/targets/preview", json={"per_ticker": per})


def _commit(api, preview_id):
    return api.post("/api/targets/commit", json={"preview_id": preview_id, "confirm": True})


def test_plan_needs_all_prices(api) -> None:
    body = api.get("/api/rebalance").json()
    assert body["plan"]["status"] == "incomplete" and set(body["missing_prices"]) == {"AAPL", "VOO"}


def test_plan_with_limit_and_targets(api) -> None:
    _prices(api)
    save_limits(api.settings.balance_db, parse_limits(None, {"AAPL": "20"}), confirm=True)
    plan = api.get("/api/rebalance").json()["plan"]
    rows = {a["ticker"]: a for a in plan["actions"]}
    assert plan["status"] == "ok" and plan["total_value"] == "1000.00"
    assert rows["AAPL"]["action"] == "sell" and rows["AAPL"]["quantity"] == 1
    assert rows["AAPL"]["reason"] == "limit" and rows["VOO"]["reason"] == "no_target"
    preview = _targets(api, {"voo": "70", "AAPL": "15"}).json()
    assert preview["targets"] == {"AAPL": "15", "VOO": "70"} and len(preview["changes"]) == 2
    assert _commit(api, preview["preview_id"]).json()["targets"] == {"AAPL": "15", "VOO": "70"}
    plan = api.get("/api/rebalance").json()["plan"]
    rows = {a["ticker"]: a for a in plan["actions"]}
    # target cash 15%: cash 300 + 150 sold - 150 kept -> 300; VOO wants +300 -> buys 0 (400/sh)
    assert rows["VOO"]["action"] == "none" and plan["target_cash"] == "150.00"
    assert plan["cash_after"] == "450.00"


@pytest.mark.parametrize(
    "per",
    [
        {"AAPL": "60", "VOO": "50"},  # sum over 100
        {"TSLA": "10"},  # not held
        {"AAPL": "0"},
        {"AAPL": "abc"},
    ],
)
def test_invalid_targets_rejected(api, per) -> None:
    assert _targets(api, per).status_code == 422


def test_target_above_cap_rejected(api) -> None:
    save_limits(api.settings.balance_db, parse_limits("25", {}), confirm=True)
    response = _targets(api, {"AAPL": "30"})
    assert response.status_code == 422 and "cap" in response.json()["error"]["message"]


def test_commit_rules(api) -> None:
    first = _targets(api, {"AAPL": "10"}).json()["preview_id"]
    assert (
        api.post("/api/targets/commit", json={"preview_id": first, "confirm": 1}).status_code == 422
    )
    second = _targets(api, {"AAPL": "20"}).json()["preview_id"]
    assert _commit(api, second).status_code == 200
    assert _commit(api, first).status_code == 409  # stale: targets changed since
    assert _targets(api, {"AAPL": "20"}).json()["preview_id"] is None  # no change
    assert api.get("/api/targets").json() == {"targets": {"AAPL": "20"}}


def test_cap_lowered_after_preview_blocks_commit(api) -> None:
    preview_id = _targets(api, {"AAPL": "30"}).json()["preview_id"]
    save_limits(api.settings.balance_db, parse_limits("25", {}), confirm=True)
    assert _commit(api, preview_id).status_code == 409


def test_save_requires_confirmation(api) -> None:
    with pytest.raises(PermissionError):
        save_targets(api.settings.balance_db, {}, confirm=False)
    assert load_targets(api.settings.balance_db) == {}


def test_recommended_limits(api) -> None:
    bars = make_bars("AAPL", wave(300))
    replace_bars(
        api.settings.market_db, "AAPL", bars, bars[0].bar_date, bars[-1].bar_date, datetime.now(UTC)
    )
    items = {i["ticker"]: i for i in api.get("/api/limits/recommended").json()["recommended"]}
    assert items["AAPL"]["recommended_pct"] is not None and items["AAPL"]["bars"] == 300
    assert items["VOO"]["reason"] == "short_history" and items["VOO"]["bars"] == 0
