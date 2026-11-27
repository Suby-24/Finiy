from decimal import Decimal
from pathlib import Path

import pytest

from app.schemas.balance import BalanceInput
from app.services.balance_store import initialize_balance_db, load_balance, save_balance
from app.services.csv_import import (
    StalePreviewError,
    apply_csv_import,
    parse_holdings_csv,
    preview_csv_import,
)

# Synthetic example data, not a real account.
VALID_CSV = "ticker,quantity,average_cost\n aapl ,2,80.00\nVOO,1.5,220.125\n"


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "private" / "finiy.sqlite3"
    initialize_balance_db(path)
    return path


def _issues(errors) -> set[tuple]:
    return {(issue.row, issue.field) for issue in errors}


def test_valid_csv_preserves_order_precision_and_normalizes_tickers() -> None:
    holdings, errors = parse_holdings_csv(VALID_CSV)
    assert errors == []
    assert [h.ticker for h in holdings] == ["AAPL", "VOO"]
    assert holdings[1].quantity == Decimal("1.5")
    assert str(holdings[1].average_cost) == "220.125"


def test_bytes_with_bom_crlf_blank_lines_and_header_spacing() -> None:
    data = "﻿Ticker, Quantity ,AVERAGE_COST\r\n\r\nMSFT,3,100\r\n".encode()
    holdings, errors = parse_holdings_csv(data)
    assert errors == []
    assert [h.ticker for h in holdings] == ["MSFT"]


@pytest.mark.parametrize(
    "header",
    ["ticker,quantity", "ticker,quantity,average_cost,price", "symbol,quantity,average_cost"],
)
def test_wrong_header_is_rejected(header: str) -> None:
    holdings, errors = parse_holdings_csv(f"{header}\nAAPL,1,1\n")
    assert holdings == []
    assert _issues(errors) == {(1, None)}


def test_missing_values_wrong_numbers_and_columns_report_row_and_field() -> None:
    data = (
        "ticker,quantity,average_cost\n"
        "AAPL,,80\n"  # row 2 missing quantity
        "VOO,abc,10\n"  # row 3 invalid number
        "MSFT,-1,10\n"  # row 4 non-positive quantity
        "NVDA,1,-5\n"  # row 5 negative cost
        "TSLA,1\n"  # row 6 wrong column count
        "GO OG,1,1\n"  # row 7 bad ticker
        "AMZN,1,NaN\n"  # row 8 non-finite
        'QQQ,"1,000",5\n'  # row 9 thousands separator
    )
    holdings, errors = parse_holdings_csv(data)
    assert holdings == []
    assert _issues(errors) == {
        (2, "quantity"),
        (3, "quantity"),
        (4, "quantity"),
        (5, "average_cost"),
        (6, None),
        (7, "ticker"),
        (8, "average_cost"),
        (9, "quantity"),
    }


def test_duplicate_ticker_after_normalization_names_both_rows() -> None:
    holdings, errors = parse_holdings_csv("ticker,quantity,average_cost\nAAPL,1,1\n aapl ,2,2\n")
    assert [h.ticker for h in holdings] == ["AAPL"]
    assert _issues(errors) == {(3, "ticker")}
    assert "row 2" in errors[0].message


@pytest.mark.parametrize("data", ["", b"\xff\xfe\x00", b"x" * (256 * 1024 + 1)])
def test_empty_non_utf8_and_oversized_files(data) -> None:
    holdings, errors = parse_holdings_csv(data)
    assert holdings == [] and len(errors) == 1 and errors[0].row is None


def test_preview_rejects_bad_cash_and_date_without_db_access(tmp_path: Path) -> None:
    missing = tmp_path / "missing.sqlite3"
    preview = preview_csv_import(VALID_CSV, cash="-1", balance_date="2026/11/27", db_path=missing)
    assert not preview.ok and preview.balance is None
    assert {issue.field for issue in preview.errors} == {"cash", "balance_date"}
    assert not missing.exists()


def test_preview_with_row_errors_has_no_balance() -> None:
    preview = preview_csv_import(
        "ticker,quantity,average_cost\nAAPL,x,1\n", cash="10", balance_date="2026-11-27"
    )
    assert not preview.ok
    assert preview.changes == []


def test_preview_compares_with_stored_balance_and_warns_on_removal(db_path: Path) -> None:
    existing = BalanceInput.model_validate(
        {
            "currency": "USD",
            "balance_date": "2026-11-20",
            "cash": "50",
            "holdings": [
                {"ticker": "AAPL", "quantity": "2.00", "average_cost": "80"},
                {"ticker": "VOO", "quantity": "1", "average_cost": "200"},
                {"ticker": "MSFT", "quantity": "1", "average_cost": "300"},
            ],
        }
    )
    stored = save_balance(db_path, existing, confirm=True)
    preview = preview_csv_import(VALID_CSV, cash="100", balance_date="2026-11-27", db_path=db_path)
    assert preview.ok
    assert preview.base_updated_at == stored.updated_at
    assert preview.old_cash == Decimal("50")
    assert {c.ticker: c.change for c in preview.changes} == {
        "AAPL": "unchanged",
        "VOO": "changed",
        "MSFT": "removed",
    }
    assert any("MSFT" in warning.message for warning in preview.warnings)
    # Preview never writes.
    assert load_balance(db_path) == stored


def test_apply_requires_confirmation_and_has_no_side_effects(db_path: Path) -> None:
    preview = preview_csv_import(VALID_CSV, cash="100", balance_date="2026-11-27", db_path=db_path)
    for confirm in (False, "yes", 1):
        with pytest.raises(PermissionError):
            apply_csv_import(db_path, preview, confirm=confirm)
    assert load_balance(db_path) is None
    assert not (db_path.parent / "backups").exists()


def test_apply_saves_with_backup_and_full_replacement(db_path: Path) -> None:
    preview = preview_csv_import(
        VALID_CSV, cash="100.5", balance_date="2026-11-27", db_path=db_path
    )
    stored = apply_csv_import(db_path, preview, confirm=True)
    assert [h.ticker for h in stored.holdings] == ["AAPL", "VOO"]
    assert str(stored.cash) == "100.5"
    assert len(list((db_path.parent / "backups").iterdir())) == 1

    second = preview_csv_import(
        "ticker,quantity,average_cost\nQQQ,1,1\n",
        cash="0",
        balance_date="2026-11-28",
        db_path=db_path,
    )
    stored = apply_csv_import(db_path, second, confirm=True)
    assert [h.ticker for h in stored.holdings] == ["QQQ"]
    backups = sorted((db_path.parent / "backups").iterdir())
    assert len(backups) == 2
    assert [h.ticker for h in load_balance(backups[-1]).holdings] == ["AAPL", "VOO"]


def test_apply_rejects_error_preview(db_path: Path) -> None:
    preview = preview_csv_import("bad", cash="1", balance_date="2026-11-27", db_path=db_path)
    with pytest.raises(ValueError):
        apply_csv_import(db_path, preview, confirm=True)
    assert load_balance(db_path) is None


def test_apply_rejects_stale_preview(db_path: Path) -> None:
    preview = preview_csv_import(VALID_CSV, cash="1", balance_date="2026-11-27", db_path=db_path)
    other = preview_csv_import(
        "ticker,quantity,average_cost\nQQQ,1,1\n",
        cash="0",
        balance_date="2026-11-27",
        db_path=db_path,
    )
    stored = apply_csv_import(db_path, other, confirm=True)
    with pytest.raises(StalePreviewError):
        apply_csv_import(db_path, preview, confirm=True)
    assert load_balance(db_path) == stored


def test_warnings_for_empty_and_large_imports() -> None:
    empty = preview_csv_import(
        "ticker,quantity,average_cost\n", cash="5", balance_date="2026-11-27"
    )
    assert empty.ok and any("no holdings" in w.message for w in empty.warnings)
    rows = "".join(f"T{chr(65 + i)},1,1\n" for i in range(11))
    large = preview_csv_import(
        "ticker,quantity,average_cost\n" + rows, cash="5", balance_date="2026-11-27"
    )
    assert large.ok and any("10" in w.message for w in large.warnings)
