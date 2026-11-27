from pathlib import Path

import pytest

from app.services.balance_store import load_balance
from tests.api_helpers import ApiClient

CSV = "ticker,quantity,average_cost\nAAPL,2,80\nVOO,1,220\n"  # synthetic


@pytest.fixture
def api(tmp_path: Path) -> ApiClient:
    return ApiClient(tmp_path / "private")


def _csv_preview(api, csv=CSV, cash="100", date="2026-11-20"):
    return api.post(
        "/api/balance/preview/csv", json={"csv_text": csv, "cash": cash, "balance_date": date}
    )


def test_csv_preview_then_commit_saves_with_backup(api) -> None:
    response = _csv_preview(api)
    assert response.status_code == 200
    body = response.json()
    assert body["preview"]["errors"] == [] and body["preview_id"]
    assert [c["change"] for c in body["preview"]["changes"]] == ["added", "added"]
    assert not api.settings.balance_db.exists()  # preview never writes

    saved = api.post(
        "/api/balance/commit", json={"preview_id": body["preview_id"], "confirm": True}
    )
    assert saved.status_code == 200
    assert [h["ticker"] for h in saved.json()["balance"]["holdings"]] == ["AAPL", "VOO"]
    assert len(list((api.settings.data_dir / "backups").iterdir())) == 1


def test_preview_with_errors_has_no_id_and_row_issues(api) -> None:
    body = _csv_preview(api, csv="ticker,quantity,average_cost\nAAPL,x,1\n", cash="-1").json()
    assert body["preview_id"] is None
    issues = {(i["row"], i["field"]) for i in body["preview"]["errors"]}
    assert issues == {(2, "quantity"), (None, "cash")}


@pytest.mark.parametrize("confirm", [False, "true", 1, None])
def test_commit_requires_literal_true(api, confirm) -> None:
    preview_id = _csv_preview(api).json()["preview_id"]
    response = api.post("/api/balance/commit", json={"preview_id": preview_id, "confirm": confirm})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert load_balance(api.settings.balance_db) is None


def test_preview_id_is_single_use_and_unknown_rejected(api) -> None:
    preview_id = _csv_preview(api).json()["preview_id"]
    assert (
        api.post(
            "/api/balance/commit", json={"preview_id": preview_id, "confirm": True}
        ).status_code
        == 200
    )
    again = api.post("/api/balance/commit", json={"preview_id": preview_id, "confirm": True})
    assert again.status_code == 404
    unknown = api.post("/api/balance/commit", json={"preview_id": "nope", "confirm": True})
    assert unknown.json()["error"]["code"] == "preview_not_found"


def test_expired_preview_rejected(api) -> None:
    now = [0.0]
    api.app.state.previews.clock = lambda: now[0]
    preview_id = _csv_preview(api).json()["preview_id"]
    now[0] = 601
    response = api.post("/api/balance/commit", json={"preview_id": preview_id, "confirm": True})
    assert response.status_code == 410


def test_stale_preview_conflict(api) -> None:
    first = _csv_preview(api).json()["preview_id"]
    second = _csv_preview(api, csv="ticker,quantity,average_cost\nQQQ,1,1\n").json()["preview_id"]
    assert (
        api.post("/api/balance/commit", json={"preview_id": second, "confirm": True}).status_code
        == 200
    )
    response = api.post("/api/balance/commit", json={"preview_id": first, "confirm": True})
    assert response.status_code == 409
    assert [h.ticker for h in load_balance(api.settings.balance_db).holdings] == ["QQQ"]


def test_manual_preview_validates_rows_and_ignores_blank(api) -> None:
    rows = [
        {"ticker": "aapl", "quantity": "2", "average_cost": "80"},
        {"ticker": "", "quantity": "", "average_cost": ""},
        {"ticker": "AAPL", "quantity": "1", "average_cost": "1"},
        {"ticker": "MSFT", "quantity": "abc", "average_cost": "1"},
    ]
    body = api.post(
        "/api/balance/preview/manual",
        json={"cash": "5", "balance_date": "2026-11-20", "holdings": rows},
    ).json()
    assert body["preview_id"] is None
    assert {(i["row"], i["field"]) for i in body["preview"]["errors"]} == {
        (3, "ticker"),
        (4, "quantity"),
    }


def test_manual_preview_commit(api) -> None:
    body = api.post(
        "/api/balance/preview/manual",
        json={
            "cash": "5.25",
            "balance_date": "2026-11-20",
            "holdings": [{"ticker": "voo", "quantity": "1.5", "average_cost": "400"}],
        },
    ).json()
    saved = api.post(
        "/api/balance/commit", json={"preview_id": body["preview_id"], "confirm": True}
    )
    stored = saved.json()["balance"]
    assert stored["cash"] == "5.25" and stored["holdings"][0]["quantity"] == "1.5"


def test_manual_numbers_must_be_strings(api) -> None:
    response = api.post(
        "/api/balance/preview/manual",
        json={
            "cash": "5",
            "balance_date": "2026-11-20",
            "holdings": [{"ticker": "A", "quantity": 1.1}],
        },
    )
    assert response.status_code == 422


def test_unknown_fields_rejected(api) -> None:
    response = api.post(
        "/api/balance/preview/csv",
        json={"csv_text": CSV, "cash": "1", "balance_date": "2026-11-20", "db_path": "/tmp/x"},
    )
    assert response.status_code == 422
