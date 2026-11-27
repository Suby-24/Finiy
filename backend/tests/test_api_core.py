from pathlib import Path

import pytest

from app.config import DEFAULT_DATA_DIR, load_settings
from app.schemas.balance import BalanceInput
from app.services.balance_store import initialize_balance_db, save_balance
from tests.api_helpers import ApiClient


@pytest.fixture
def api(tmp_path: Path) -> ApiClient:
    return ApiClient(tmp_path / "private")


def test_status_reports_local_state_without_key_value(api, monkeypatch) -> None:
    monkeypatch.setenv("MASSIVE_API_KEY", "secret-value")
    response = api.get("/api/status")
    assert response.status_code == 200
    body = response.json()
    assert body["massive_key_configured"] is True
    assert body["balance_db_exists"] is False and body["demo"] is False
    assert "secret-value" not in response.text


def test_balance_get_none_then_stored(api) -> None:
    assert api.get("/api/balance").json() == {"balance": None}
    assert not api.settings.balance_db.exists()
    initialize_balance_db(api.settings.balance_db)
    save_balance(
        api.settings.balance_db,
        BalanceInput.model_validate(
            {"currency": "USD", "balance_date": "2026-11-20", "cash": "10.5", "holdings": []}
        ),
        confirm=True,
    )
    assert api.get("/api/balance").json()["balance"]["cash"] == "10.5"


@pytest.mark.parametrize("host", ["evil.example:8000", "192.168.0.5:8000", "test"])
def test_foreign_host_rejected(api, host) -> None:
    response = api.get("/api/status", host=host)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_host"


@pytest.mark.parametrize("origin", [None, "https://evil.example", "http://127.0.0.1:9999", "null"])
def test_writes_require_local_origin(api, origin) -> None:
    response = api.post("/api/balance/preview/csv", json={}, origin=origin)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_origin"


def test_writes_require_json_content_type(api) -> None:
    response = api.post(
        "/api/balance/preview/csv",
        content="csv_text=x",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "json_required"


def test_existing_endpoints_unchanged(api) -> None:
    assert api.get("/health", host="test").status_code == 200
    response = api.post("/portfolio/valuation", json={}, host="test", origin=None)
    assert response.status_code == 422 and "detail" in response.json()


def test_no_cors_headers_for_foreign_origin(api) -> None:
    response = api.get("/api/status", origin="https://evil.example")
    assert "access-control-allow-origin" not in response.headers


def test_demo_mode_refuses_private_dir(monkeypatch) -> None:
    monkeypatch.setenv("FINIY_DEMO", "1")
    monkeypatch.setenv("FINIY_DATA_DIR", str(DEFAULT_DATA_DIR / "x"))
    with pytest.raises(RuntimeError):
        load_settings()
    monkeypatch.delenv("FINIY_DATA_DIR")
    with pytest.raises(RuntimeError):
        load_settings()
