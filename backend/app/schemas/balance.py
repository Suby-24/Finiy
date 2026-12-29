"""Current holdings and cash; prices and valuation results are not stored."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.schemas.portfolio import DecimalInput, check_decimal_size

BalanceDecimal = Annotated[DecimalInput, AfterValidator(check_decimal_size)]


class BalanceHolding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str = Field(min_length=1)
    quantity: BalanceDecimal = Field(gt=0)
    average_cost: BalanceDecimal = Field(ge=0)

    @field_validator("ticker", mode="before")
    @classmethod
    def normalize_ticker(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value


class BalanceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: Literal["USD"]
    balance_date: date
    cash: BalanceDecimal = Field(ge=0)
    holdings: list[BalanceHolding]

    @field_validator("balance_date", mode="before")
    @classmethod
    def validate_balance_date(cls, value: object) -> date:
        if not isinstance(value, str) or len(value) != 10:
            raise ValueError("Use a balance date in YYYY-MM-DD format")
        try:
            parsed = date.fromisoformat(value)
        except ValueError as error:
            raise ValueError("Use a valid balance date in YYYY-MM-DD format") from error
        if parsed.isoformat() != value:
            raise ValueError("Use a balance date in YYYY-MM-DD format")
        return parsed

    @model_validator(mode="after")
    def reject_duplicate_tickers(self) -> Self:
        tickers = [holding.ticker for holding in self.holdings]
        if len(set(tickers)) != len(tickers):
            raise ValueError("Duplicate tickers are not allowed")
        return self


class StoredBalance(BalanceInput):
    updated_at: AwareDatetime
