"""Preview of a holdings CSV import before an explicit, confirmed save."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.schemas.balance import BalanceInput


class ImportIssue(BaseModel):
    """Row is the 1-based CSV line number (header = 1); None for whole-file or input issues."""

    model_config = ConfigDict(extra="forbid")

    row: int | None
    field: str | None
    message: str


class HoldingChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str
    change: str  # "added", "removed", "changed", "unchanged"
    old_quantity: Decimal | None = None
    new_quantity: Decimal | None = None
    old_average_cost: Decimal | None = None
    new_average_cost: Decimal | None = None


class ImportPreview(BaseModel):
    """`balance` is None whenever `errors` is non-empty; nothing has been saved."""

    model_config = ConfigDict(extra="forbid")

    balance: BalanceInput | None
    errors: list[ImportIssue]
    warnings: list[ImportIssue]
    # updated_at of the stored balance the preview was compared with; None if none existed.
    base_updated_at: datetime | None
    had_existing_balance: bool
    old_cash: Decimal | None
    changes: list[HoldingChange]

    @property
    def ok(self) -> bool:
        return self.balance is not None and not self.errors
