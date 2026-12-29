"""Validated inputs and outputs for a USD portfolio valuation."""

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

MAX_INTEGER_DIGITS = 15
MAX_DECIMAL_PLACES = 30


def check_decimal_size(number: Decimal) -> Decimal:
    """Reject stored values no real portfolio has: huge exponents break later calculations."""
    if number.adjusted() >= MAX_INTEGER_DIGITS or -number.as_tuple().exponent > MAX_DECIMAL_PLACES:
        raise ValueError(
            f"Use at most {MAX_INTEGER_DIGITS} integer digits and "
            f"{MAX_DECIMAL_PLACES} decimal places"
        )
    return number


def _parse_decimal_string(value: object) -> Decimal:
    if not isinstance(value, str):
        raise ValueError("Use a decimal string for amounts and quantities")
    try:
        number = Decimal(value)
    except InvalidOperation as error:
        raise ValueError("Invalid decimal string") from error
    if not number.is_finite():
        raise ValueError("Amounts and quantities must be finite")
    return number


DecimalInput = Annotated[
    Decimal, BeforeValidator(_parse_decimal_string, json_schema_input_type=str)
]


class HoldingInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str = Field(min_length=1, description="Ticker; normalized to uppercase")
    quantity: DecimalInput = Field(gt=0)
    average_cost: DecimalInput = Field(ge=0, description="Average USD cost per share")
    price: DecimalInput = Field(gt=0, description="User-supplied USD price per share")

    @field_validator("ticker", mode="before")
    @classmethod
    def normalize_ticker(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value


class ValuationRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "currency": "USD",
                    "as_of": "2026-11-27",
                    "cash": "100.00",
                    "holdings": [
                        {
                            "ticker": "AAPL",
                            "quantity": "2",
                            "average_cost": "80.00",
                            "price": "100.00",
                        },
                        {
                            "ticker": "VOO",
                            "quantity": "1",
                            "average_cost": "220.00",
                            "price": "200.00",
                        },
                    ],
                }
            ]
        },
    )

    currency: Literal["USD"]
    as_of: date = Field(description="Date of supplied prices; not independently verified")
    cash: DecimalInput = Field(ge=0)
    holdings: list[HoldingInput]

    @field_validator("as_of", mode="before")
    @classmethod
    def validate_price_date(cls, value: object) -> date:
        if not isinstance(value, str) or len(value) != 10:
            raise ValueError("Use a date string in YYYY-MM-DD format")
        try:
            parsed = date.fromisoformat(value)
        except ValueError as error:
            raise ValueError("Use a valid date in YYYY-MM-DD format") from error
        if parsed.isoformat() != value:
            raise ValueError("Use a date string in YYYY-MM-DD format")
        return parsed

    @model_validator(mode="after")
    def reject_duplicate_tickers(self) -> Self:
        tickers = [holding.ticker for holding in self.holdings]
        if len(set(tickers)) != len(tickers):
            raise ValueError("Duplicate tickers are not allowed")
        return self


class PositionValuation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str
    quantity: Decimal
    average_cost: Decimal
    price: Decimal
    cost_basis: Decimal
    market_value: Decimal
    unrealized_pnl: Decimal
    weight_pct: Decimal


class ValuationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: Literal["USD"]
    as_of: date
    securities_value: Decimal
    cash: Decimal
    total_value: Decimal
    total_cost_basis: Decimal
    unrealized_pnl: Decimal
    cash_weight_pct: Decimal
    positions: list[PositionValuation]
