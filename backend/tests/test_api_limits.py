from pathlib import Path

import pytest

from app.schemas.balance import BalanceInput
from app.services.balance_store import initialize_balance_db, load_balance, save_balance
from app.services.limits_store import load_limits, parse_limits, save_limits
from app.services.market_cache import initialize_market_db, set_manual_price
from tests.api_helpers import ApiClient

BALANCE = {
    "currency": "USD",
    "balance_date": "2026-11-20",
    "cash": "100.00",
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
    return client


def _preview(api, default="25", per=None):
    return api.post("/api/limits/preview", json={"default_pct": default, "per_ticker": per or {}})


def test_no_limits_by_default(api) -> None:
    assert api.get("/api/limits").json() == {"limits": {"default_pct": None, "per_ticker": {}}}


def test_preview_commit_and_report_uses_limits(api) -> None:
    body = _preview(api, "25", {"aapl": "35"}).json()
    assert body["changes"] == [
        {"scope": "default", "old": None, "new": "25"},
        {"scope": "AAPL", "old": None, "new": "35"},
    ]
    assert api.get("/api/limits").json()["limits"]["default_pct"] is None  # not saved yet
    saved = api.post("/api/limits/commit", json={"preview_id": body["preview_id"], "confirm": True})
    assert saved.json()["limits"] == {"default_pct": "25", "per_ticker": {"AAPL": "35"}}

    initialize_market_db(api.settings.market_db)
    set_manual_price(api.settings.market_db, "AAPL", "100", "2026-11-26")
    set_manual_price(api.settings.market_db, "VOO", "200", "2026-11-26")
    report = api.get("/api/report").json()["report"]
    checks = {c["ticker"]: c["status"] for c in report["weight_limits"]["checks"]}
    assert checks == {"AAPL": "exceeded", "VOO": "exceeded"}  # 40% > 35, 40% > 25


def test_limits_change_keeps_balance_and_makes_backup(api) -> None:
    before = load_balance(api.settings.balance_db)
    preview_id = _preview(api).json()["preview_id"]
    api.post("/api/limits/commit", json={"preview_id": preview_id, "confirm": True})
    assert load_balance(api.settings.balance_db) == before
    assert len(list((api.settings.data_dir / "backups").iterdir())) == 2  # balance + limits


@pytest.mark.parametrize("bad", ["0", "101", "abc", "-5"])
def test_invalid_limits_rejected(api, bad) -> None:
    assert _preview(api, bad).status_code == 422
    assert _preview(api, None, {"AAPL": bad}).status_code == 422
    assert _preview(api, None, {"../x": "10"}).status_code == 422


def test_no_change_has_no_preview_id(api) -> None:
    assert _preview(api, None).json() == {
        "preview_id": None,
        "limits": {"default_pct": None, "per_ticker": {}},
        "changes": [],
    }


def test_clearing_limits(api) -> None:
    first = _preview(api).json()["preview_id"]
    api.post("/api/limits/commit", json={"preview_id": first, "confirm": True})
    body = _preview(api, None).json()
    assert body["changes"] == [{"scope": "default", "old": "25", "new": None}]
    api.post("/api/limits/commit", json={"preview_id": body["preview_id"], "confirm": True})
    assert api.get("/api/limits").json()["limits"]["default_pct"] is None


def test_stale_and_confirm_rules(api) -> None:
    a = _preview(api, "20").json()["preview_id"]
    b = _preview(api, "30").json()["preview_id"]
    assert api.post("/api/limits/commit", json={"preview_id": b, "confirm": 1}).status_code == 422
    b = _preview(api, "30").json()["preview_id"]
    assert (
        api.post("/api/limits/commit", json={"preview_id": b, "confirm": True}).status_code == 200
    )
    assert (
        api.post("/api/limits/commit", json={"preview_id": a, "confirm": True}).status_code == 409
    )
    assert api.get("/api/limits").json()["limits"]["default_pct"] == "30"


def test_service_requires_confirmation(api) -> None:
    with pytest.raises(PermissionError):
        save_limits(api.settings.balance_db, parse_limits("10", {}))
    assert load_limits(api.settings.balance_db).default_pct is None


def test_balance_store_still_validates_db_with_limits_table(api) -> None:
    save_limits(api.settings.balance_db, parse_limits("10", {}), confirm=True)
    initialize_balance_db(api.settings.balance_db)  # extra table must not break validation
    assert load_balance(api.settings.balance_db) is not None
