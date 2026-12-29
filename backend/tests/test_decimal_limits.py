"""Size limits on stored amounts (synthetic data only)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.services.balance_store import load_balance
from app.services.market_cache import initialize_market_db, latest_price
from tests.api_helpers import ApiClient

DAY = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
INTEGER = "9" * 15
LARGEST = INTEGER + "." + "9" * 30
MESSAGE = "Use at most 15 integer digits and 30 decimal places"
TOO_BIG = ["1E+999999", "1E+30", "1" + "0" * 15, "1E-999999", "0." + "0" * 30 + "1"]


def preview(api, cash="100", quantity="1", average_cost="1"):
    return api.post(
        "/api/balance/preview/manual",
        json={
            "cash": cash,
            "balance_date": DAY,
            "holdings": [{"ticker": "AAA", "quantity": quantity, "average_cost": average_cost}],
        },
    ).json()


@pytest.mark.parametrize("field", ["cash", "quantity", "average_cost"])
@pytest.mark.parametrize("value", TOO_BIG)
def test_oversized_balance_is_rejected_and_not_saved(tmp_path, field, value) -> None:
    api = ApiClient(tmp_path)
    body = preview(api, **{field: value})
    assert body["preview_id"] is None
    (error,) = body["preview"]["errors"]
    assert error["field"] == field and MESSAGE in error["message"]
    assert load_balance(api.settings.balance_db) is None


@pytest.mark.parametrize("value", TOO_BIG)
def test_oversized_manual_price_is_rejected(tmp_path, value) -> None:
    api = ApiClient(tmp_path)
    initialize_market_db(api.settings.market_db)
    body = {"ticker": "AAA", "price": value, "price_date": DAY}
    assert api.post("/api/prices/manual", json=body).status_code == 422
    assert latest_price(api.settings.market_db, "AAA") is None


@pytest.mark.parametrize(
    "cash, quantity, average_cost, price",
    [
        (LARGEST, LARGEST, LARGEST, LARGEST[:40]),
        (LARGEST, INTEGER, LARGEST, "0." + "0" * 29 + "1"),
        ("0", "1", "0", INTEGER),
    ],
)
def test_values_at_the_limit_work_everywhere(tmp_path, cash, quantity, average_cost, price):
    api = ApiClient(tmp_path)
    body = preview(api, cash, quantity, average_cost)
    saved = api.post(
        "/api/balance/commit", json={"preview_id": body["preview_id"], "confirm": True}
    )
    assert saved.status_code == 200
    assert saved.json()["balance"]["cash"] == cash  # kept exactly, never rounded
    manual = {"ticker": "AAA", "price": price, "price_date": DAY}
    assert api.post("/api/prices/manual", json=manual).status_code == 200
    assert api.get("/api/report").status_code == 200
    plan = api.get("/api/rebalance")
    assert plan.status_code == 200 and plan.json()["plan"]["status"] == "ok"
