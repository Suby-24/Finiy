import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app.main import app

SAMPLE_PATH = Path(__file__).resolve().parents[2] / "data/samples/portfolio.json"


def post_valuation(payload: dict) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post("/portfolio/valuation", json=payload)

    return asyncio.run(send())


def test_valuation_api_returns_exact_decimal_strings_and_date() -> None:
    response = post_valuation(json.loads(SAMPLE_PATH.read_text()))
    assert response.status_code == 200
    result = response.json()
    assert result == {
        "currency": "USD",
        "as_of": "2026-11-27",
        "securities_value": "400.00",
        "cash": "100.00",
        "total_value": "500.00",
        "total_cost_basis": "380.00",
        "unrealized_pnl": "20.00",
        "cash_weight_pct": "20.0000",
        "positions": [
            {
                "ticker": "AAPL",
                "quantity": "2",
                "average_cost": "80.00",
                "price": "100.00",
                "cost_basis": "160.00",
                "market_value": "200.00",
                "unrealized_pnl": "40.00",
                "weight_pct": "40.0000",
            },
            {
                "ticker": "VOO",
                "quantity": "1",
                "average_cost": "220.00",
                "price": "200.00",
                "cost_basis": "220.00",
                "market_value": "200.00",
                "unrealized_pnl": "-20.00",
                "weight_pct": "40.0000",
            },
        ],
    }


def test_ticker_normalization_and_zero_cost_basis() -> None:
    payload = json.loads(SAMPLE_PATH.read_text())
    payload["holdings"][0]["ticker"] = " aapl "
    payload["holdings"][0]["average_cost"] = "0"
    response = post_valuation(payload)
    assert response.status_code == 200
    assert response.json()["positions"][0]["ticker"] == "AAPL"
    assert response.json()["positions"][0]["cost_basis"] == "0.00"
    assert response.json()["positions"][0]["unrealized_pnl"] == "200.00"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("quantity", "0"),
        ("quantity", "-1"),
        ("price", "0"),
        ("price", "-1"),
        ("average_cost", "-1"),
        ("price", "NaN"),
        ("quantity", "Infinity"),
        ("average_cost", "-Infinity"),
        ("price", "not-a-price"),
        ("price", ""),
        ("quantity", 2),
        ("price", 100.0),
        ("average_cost", True),
        ("price", None),
        ("ticker", "   "),
    ],
)
def test_invalid_position_returns_422(field: str, value: object) -> None:
    payload = json.loads(SAMPLE_PATH.read_text())
    payload["holdings"][0][field] = value
    response = post_valuation(payload)
    assert response.status_code == 422
    assert response.json()["detail"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("cash", "-1"),
        ("cash", "NaN"),
        ("cash", "Infinity"),
        ("cash", 100),
        ("cash", None),
        ("as_of", "2026-02-30"),
        ("as_of", "2026-11-27T12:00:00"),
        ("as_of", 1795737600),
        ("currency", "KRW"),
    ],
)
def test_invalid_portfolio_returns_422(field: str, value: object) -> None:
    payload = json.loads(SAMPLE_PATH.read_text())
    payload[field] = value
    assert post_valuation(payload).status_code == 422


def test_normalized_duplicate_tickers_return_422() -> None:
    payload = json.loads(SAMPLE_PATH.read_text())
    payload["holdings"][1]["ticker"] = " aapl "
    assert post_valuation(payload).status_code == 422


@pytest.mark.parametrize("target", ["portfolio", "position"])
def test_unknown_fields_return_422(target: str) -> None:
    payload = json.loads(SAMPLE_PATH.read_text())
    destination = payload if target == "portfolio" else payload["holdings"][0]
    destination["unexpected"] = "value"
    assert post_valuation(payload).status_code == 422


@pytest.mark.parametrize("field", ["price", "quantity", "average_cost"])
def test_missing_position_fields_return_422(field: str) -> None:
    payload = json.loads(SAMPLE_PATH.read_text())
    del payload["holdings"][0][field]
    assert post_valuation(payload).status_code == 422


def test_openapi_documents_endpoint_and_synthetic_example() -> None:
    schema = app.openapi()
    endpoint = schema["paths"]["/portfolio/valuation"]["post"]
    assert "200" in endpoint["responses"]
    assert "422" in endpoint["responses"]
    assert schema["components"]["schemas"]["ValuationRequest"]["examples"][0] == json.loads(
        SAMPLE_PATH.read_text()
    )
