"""Deterministic valuation; no network, database, or LLM calls."""

from decimal import ROUND_HALF_UP, Decimal, localcontext

from app.schemas.portfolio import PositionValuation, ValuationRequest, ValuationResponse


def calculate_portfolio_valuation(request: ValuationRequest) -> ValuationResponse:
    """Round each position to cents, then sum; weights include rounded cash."""
    values = [request.cash]
    for holding in request.holdings:
        values.extend((holding.quantity, holding.average_cost, holding.price))

    # Allow multiplication and summation beyond Decimal's default 28-digit precision.
    integer_digits = max(max(value.adjusted() + 1, 1) for value in values)
    fractional_digits = max(max(-value.as_tuple().exponent, 0) for value in values)
    precision = max(28, 2 * (integer_digits + fractional_digits) + len(str(len(values))) + 10)

    with localcontext() as context:
        context.prec = precision
        context.rounding = ROUND_HALF_UP
        money_unit = Decimal("0.01")
        weight_unit = Decimal("0.0001")
        zero_money = Decimal("0.00")
        zero_weight = Decimal("0.0000")
        cash = request.cash.quantize(money_unit)
        positions = []
        for holding in request.holdings:
            market_value = (holding.quantity * holding.price).quantize(money_unit)
            cost_basis = (holding.quantity * holding.average_cost).quantize(money_unit)
            positions.append(
                PositionValuation(
                    ticker=holding.ticker,
                    quantity=holding.quantity,
                    average_cost=holding.average_cost,
                    price=holding.price,
                    cost_basis=cost_basis,
                    market_value=market_value,
                    unrealized_pnl=(market_value - cost_basis).quantize(money_unit),
                    weight_pct=zero_weight,
                )
            )

        securities_value = sum((position.market_value for position in positions), zero_money)
        total_cost_basis = sum((position.cost_basis for position in positions), zero_money)
        total_value = securities_value + cash
        cash_weight_pct = zero_weight
        if total_value > 0:
            for position in positions:
                position.weight_pct = (
                    position.market_value / total_value * Decimal("100")
                ).quantize(weight_unit)
            cash_weight_pct = (cash / total_value * Decimal("100")).quantize(weight_unit)

        return ValuationResponse(
            currency=request.currency,
            as_of=request.as_of,
            securities_value=securities_value,
            cash=cash,
            total_value=total_value,
            total_cost_basis=total_cost_basis,
            unrealized_pnl=(securities_value - total_cost_basis).quantize(money_unit),
            cash_weight_pct=cash_weight_pct,
            positions=positions,
        )
