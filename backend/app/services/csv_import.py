"""Fixed-format holdings CSV import: parse and preview first, save only after confirmation.

Expected header: ticker,quantity,average_cost. Cash and balance date are separate inputs.
"""

import csv
import io
from pathlib import Path

from pydantic import ValidationError

from app.schemas.balance import BalanceHolding, BalanceInput, StoredBalance
from app.schemas.csv_import import HoldingChange, ImportIssue, ImportPreview
from app.services.balance_store import load_balance, save_balance
from app.services.tickers import normalize_ticker

CSV_COLUMNS = ("ticker", "quantity", "average_cost")
MAX_CSV_BYTES = 256 * 1024
MAX_CSV_ROWS = 500
# Project scope: up to 10 US stocks/ETFs. Larger files are allowed with a warning.
SUGGESTED_MAX_HOLDINGS = 10


def _validation_issues(error: ValidationError, row: int | None) -> list[ImportIssue]:
    issues = []
    for detail in error.errors():
        location = [str(part) for part in detail["loc"]]
        issues.append(
            ImportIssue(
                row=row,
                field=location[-1] if location else None,
                message=detail["msg"],
            )
        )
    return issues


def _validate_row(
    raw: dict[str, str], row_number: int, first_row_for_ticker: dict[str, int]
) -> tuple[BalanceHolding | None, list[ImportIssue]]:
    """Validate one ticker/quantity/average_cost row; record its ticker for duplicate checks."""
    row_errors: list[ImportIssue] = []
    for column, value in raw.items():
        if value == "":
            row_errors.append(
                ImportIssue(row=row_number, field=column, message="Value is required")
            )
    if raw["ticker"]:
        try:
            raw["ticker"] = normalize_ticker(raw["ticker"])
        except ValueError as error:
            row_errors.append(ImportIssue(row=row_number, field="ticker", message=str(error)))
    if row_errors:
        return None, row_errors
    try:
        holding = BalanceHolding.model_validate(raw)
    except ValidationError as error:
        return None, _validation_issues(error, row_number)
    first_row = first_row_for_ticker.setdefault(holding.ticker, row_number)
    if first_row != row_number:
        return None, [
            ImportIssue(
                row=row_number,
                field="ticker",
                message=f"Duplicate ticker {holding.ticker} (first seen on row {first_row})",
            )
        ]
    return holding, []


def parse_holdings_csv(data: str | bytes) -> tuple[list[BalanceHolding], list[ImportIssue]]:
    """Return validated holdings in file order and every row/field error found."""
    if isinstance(data, bytes):
        if len(data) > MAX_CSV_BYTES:
            return [], [ImportIssue(row=None, field=None, message="CSV file is too large")]
        try:
            data = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return [], [ImportIssue(row=None, field=None, message="CSV must be UTF-8 text")]
    elif len(data.encode("utf-8")) > MAX_CSV_BYTES:
        return [], [ImportIssue(row=None, field=None, message="CSV file is too large")]
    data = data.removeprefix("﻿")

    reader = csv.reader(io.StringIO(data, newline=""), strict=True)
    errors: list[ImportIssue] = []
    holdings: list[BalanceHolding] = []
    first_row_for_ticker: dict[str, int] = {}
    try:
        header = next(reader, None)
        if header is None:
            return [], [ImportIssue(row=None, field=None, message="CSV is empty")]
        normalized_header = tuple(column.strip().lower() for column in header)
        if normalized_header != CSV_COLUMNS:
            return [], [
                ImportIssue(
                    row=1,
                    field=None,
                    message=f"Header must be exactly: {','.join(CSV_COLUMNS)}",
                )
            ]
        data_rows = 0
        for row_number, row in enumerate(reader, start=2):
            if not any(cell.strip() for cell in row):
                continue  # blank lines are ignored
            data_rows += 1
            if data_rows > MAX_CSV_ROWS:
                errors.append(
                    ImportIssue(row=row_number, field=None, message="Too many rows in CSV")
                )
                break
            if len(row) != len(CSV_COLUMNS):
                errors.append(
                    ImportIssue(
                        row=row_number,
                        field=None,
                        message=f"Expected {len(CSV_COLUMNS)} columns, found {len(row)}",
                    )
                )
                continue
            raw = dict(zip(CSV_COLUMNS, (cell.strip() for cell in row), strict=True))
            holding, row_errors = _validate_row(raw, row_number, first_row_for_ticker)
            errors.extend(row_errors)
            if holding is not None:
                holdings.append(holding)
    except csv.Error as error:
        errors.append(
            ImportIssue(row=reader.line_num or None, field=None, message=f"Malformed CSV: {error}")
        )
    return holdings, errors


def _compare(current: StoredBalance | None, new: BalanceInput) -> list[HoldingChange]:
    old = {holding.ticker: holding for holding in current.holdings} if current else {}
    changes = []
    for holding in new.holdings:
        before = old.pop(holding.ticker, None)
        if before is None:
            kind = "added"
        elif (before.quantity, before.average_cost) == (holding.quantity, holding.average_cost):
            # Decimal equality: "2" and "2.00" are the same amount.
            kind = "unchanged"
        else:
            kind = "changed"
        changes.append(
            HoldingChange(
                ticker=holding.ticker,
                change=kind,
                old_quantity=before.quantity if before else None,
                new_quantity=holding.quantity,
                old_average_cost=before.average_cost if before else None,
                new_average_cost=holding.average_cost,
            )
        )
    for before in old.values():
        changes.append(
            HoldingChange(
                ticker=before.ticker,
                change="removed",
                old_quantity=before.quantity,
                old_average_cost=before.average_cost,
            )
        )
    return changes


def preview_csv_import(
    csv_data: str | bytes,
    *,
    cash: str,
    balance_date: str,
    db_path: Path | None = None,
) -> ImportPreview:
    """Validate the CSV plus cash/date and compare with the stored balance. Never writes."""
    holdings, errors = parse_holdings_csv(csv_data)
    return _finish_preview(holdings, errors, cash, balance_date, db_path, source="CSV")


MAX_MANUAL_ROWS = 100


def preview_manual_balance(
    rows: list[dict[str, str]],
    *,
    cash: str,
    balance_date: str,
    db_path: Path | None = None,
) -> ImportPreview:
    """Same validation and comparison as CSV, for rows edited in the UI (row = 1-based index)."""
    errors: list[ImportIssue] = []
    holdings: list[BalanceHolding] = []
    if len(rows) > MAX_MANUAL_ROWS:
        errors.append(ImportIssue(row=None, field=None, message="Too many rows"))
        rows = []
    first_row_for_ticker: dict[str, int] = {}
    for index, row in enumerate(rows, start=1):
        raw = {column: str(row.get(column, "") or "").strip() for column in CSV_COLUMNS}
        if not any(raw.values()):
            continue  # an empty row in the editor is ignored
        holding, row_errors = _validate_row(raw, index, first_row_for_ticker)
        errors.extend(row_errors)
        if holding is not None:
            holdings.append(holding)
    return _finish_preview(holdings, errors, cash, balance_date, db_path, source="input")


def _finish_preview(
    holdings: list[BalanceHolding],
    errors: list[ImportIssue],
    cash: str,
    balance_date: str,
    db_path: Path | None,
    *,
    source: str,
) -> ImportPreview:
    balance: BalanceInput | None = None
    try:
        candidate = BalanceInput.model_validate(
            {
                "currency": "USD",
                "balance_date": balance_date,
                "cash": cash,
                "holdings": [holding.model_dump(mode="json") for holding in holdings],
            }
        )
    except ValidationError as error:
        errors.extend(
            issue
            for issue in _validation_issues(error, None)
            if issue.field in {"cash", "balance_date"}
        )
    else:
        if not errors:
            balance = candidate

    current = load_balance(Path(db_path)) if db_path is not None else None
    warnings: list[ImportIssue] = []
    changes: list[HoldingChange] = []
    if balance is not None:
        changes = _compare(current, balance)
        if not balance.holdings:
            warnings.append(
                ImportIssue(
                    row=None,
                    field=None,
                    message=f"{source} has no holdings; saving would leave only cash",
                )
            )
        if len(balance.holdings) > SUGGESTED_MAX_HOLDINGS:
            warnings.append(
                ImportIssue(
                    row=None,
                    field=None,
                    message=f"More than {SUGGESTED_MAX_HOLDINGS} holdings; "
                    "the local MVP is designed for up to 10",
                )
            )
        removed = [change.ticker for change in changes if change.change == "removed"]
        if removed:
            warnings.append(
                ImportIssue(
                    row=None,
                    field=None,
                    message=f"Saving removes holdings not in the {source}: " + ", ".join(removed),
                )
            )
    return ImportPreview(
        balance=balance,
        errors=errors,
        warnings=warnings,
        base_updated_at=current.updated_at if current else None,
        had_existing_balance=current is not None,
        old_cash=current.cash if current else None,
        changes=changes,
    )


class StalePreviewError(RuntimeError):
    """The stored balance changed after the preview was made."""


def apply_csv_import(
    db_path: Path, preview: ImportPreview, *, confirm: bool = False
) -> StoredBalance:
    """Save a previewed balance (full replacement with backup) after real user confirmation.

    `confirm=True` must come from an actual user action, never from an LLM decision.
    """
    if confirm is not True:
        raise PermissionError("Saving an imported balance requires explicit confirmation")
    if not preview.ok or preview.balance is None:
        raise ValueError("Cannot save a preview that has errors")
    current = load_balance(Path(db_path))
    current_updated_at = current.updated_at if current else None
    if current_updated_at != preview.base_updated_at:
        raise StalePreviewError("Stored balance changed since the preview; preview again")
    return save_balance(Path(db_path), preview.balance, confirm=True)
