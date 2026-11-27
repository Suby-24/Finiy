import json
from decimal import Decimal, localcontext
from pathlib import Path

from app.schemas.portfolio import ValuationRequest
from app.services.portfolio import calculate_portfolio_valuation

SAMPLE_PATH = Path(__file__).resolve().parents[2] / "data/samples/portfolio.json"


def test_sample_valuation_and_position_weights() -> None:
    request = ValuationRequest.model_validate_json(SAMPLE_PATH.read_text())
    result = calculate_portfolio_valuation(request)

    assert result.securities_value == Decimal("400.00")
    assert result.total_cost_basis == Decimal("380.00")
    assert result.cash == Decimal("100.00")
    assert result.total_value == Decimal("500.00")
    assert result.unrealized_pnl == Decimal("20.00")
    assert result.cash_weight_pct == Decimal("20.0000")
    assert [position.weight_pct for position in result.positions] == [Decimal("40.0000")] * 2
    assert [position.unrealized_pnl for position in result.positions] == [
        Decimal("40.00"),
        Decimal("-20.00"),
    ]
    assert sum(position.market_value for position in result.positions) + result.cash == (
        result.total_value
    )
    assert sum(position.unrealized_pnl for position in result.positions) == result.unrealized_pnl
    assert request.cash == Decimal("100.00")


def test_fractional_shares_and_half_up_rounding_before_sum() -> None:
    payload = json.loads(SAMPLE_PATH.read_text())
    payload["cash"] = "0.005"
    payload["holdings"] = [
        {"ticker": ticker, "quantity": "0.5", "average_cost": "2.01", "price": "4.01"}
        for ticker in ("AAPL", "VOO")
    ]
    result = calculate_portfolio_valuation(ValuationRequest.model_validate(payload))

    assert result.cash == Decimal("0.01")
    assert result.securities_value == Decimal("4.02")
    assert result.total_cost_basis == Decimal("2.02")
    assert result.total_value == Decimal("4.03")
    assert result.unrealized_pnl == Decimal("2.00")
    assert result.positions[0].market_value == Decimal("2.01")
    assert result.positions[0].cost_basis == Decimal("1.01")
    assert result.positions[0].weight_pct == Decimal("49.8759")
    assert result.cash_weight_pct == Decimal("0.2481")


def test_cash_only_and_empty_portfolio() -> None:
    for cash, expected_weight in (("250.00", "100.0000"), ("0.00", "0.0000")):
        result = calculate_portfolio_valuation(
            ValuationRequest.model_validate(
                {"currency": "USD", "as_of": "2026-11-27", "cash": cash, "holdings": []}
            )
        )
        assert result.total_value == Decimal(cash)
        assert result.securities_value == Decimal("0.00")
        assert result.total_cost_basis == Decimal("0.00")
        assert result.unrealized_pnl == Decimal("0.00")
        assert result.cash_weight_pct == Decimal(expected_weight)
        assert result.positions == []


def test_positive_position_rounded_to_zero_has_zero_weight() -> None:
    payload = json.loads(SAMPLE_PATH.read_text())
    payload["cash"] = "0"
    payload["holdings"] = [
        {"ticker": "AAPL", "quantity": "0.001", "average_cost": "0", "price": "0.1"}
    ]
    result = calculate_portfolio_valuation(ValuationRequest.model_validate(payload))
    assert result.total_value == Decimal("0.00")
    assert result.positions[0].weight_pct == Decimal("0.0000")


def test_calculation_does_not_depend_on_default_decimal_precision() -> None:
    payload = json.loads(SAMPLE_PATH.read_text())
    payload["holdings"][0]["quantity"] = "123456789012345678901234567890.1"
    request = ValuationRequest.model_validate(payload)
    with localcontext() as context:
        context.prec = 6
        result = calculate_portfolio_valuation(request)
        assert context.prec == 6
    assert result.positions[0].market_value == Decimal("12345678901234567890123456789010.00")
    assert result.total_value == Decimal("12345678901234567890123456789310.00")


def test_sample_matches_documented_request_example() -> None:
    sample = json.loads(SAMPLE_PATH.read_text())
    assert ValuationRequest.model_json_schema()["examples"][0] == sample
