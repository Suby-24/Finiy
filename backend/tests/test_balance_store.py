import json
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.balance import BalanceInput
from app.schemas.portfolio import ValuationRequest
from app.services import balance_store
from app.services.balance_store import (
    backup_balance_db,
    initialize_balance_db,
    load_balance,
    save_balance,
)
from app.services.portfolio import calculate_portfolio_valuation


@pytest.fixture
def payload() -> dict:
    return {
        "currency": "USD",
        "balance_date": "2026-11-27",
        "cash": "100.00",
        "holdings": [
            {"ticker": "AAPL", "quantity": "2", "average_cost": "80.00"},
            {"ticker": "VOO", "quantity": "1", "average_cost": "220.00"},
        ],
    }


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "private" / "finiy.sqlite3"
    initialize_balance_db(path)
    return path


def test_load_missing_file_does_not_create_files(tmp_path: Path) -> None:
    path = tmp_path / "absent" / "finiy.sqlite3"
    assert load_balance(path) is None
    assert not path.parent.exists()


def test_initialize_empty_database_and_repeat_preserves_balance(
    db_path: Path, payload: dict
) -> None:
    assert load_balance(db_path) is None
    saved = save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    initialize_balance_db(db_path)
    assert load_balance(db_path) == saved


def test_roundtrip_preserves_values_order_and_utc_timestamp(db_path: Path, payload: dict) -> None:
    payload["holdings"][0]["ticker"] = " aapl "
    before = datetime.now(UTC)
    saved = save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    loaded = load_balance(db_path)
    assert loaded == saved
    assert loaded.currency == "USD"
    assert loaded.balance_date.isoformat() == "2026-11-27"
    assert [holding.ticker for holding in loaded.holdings] == ["AAPL", "VOO"]
    assert loaded.cash == Decimal("100.00")
    assert loaded.holdings[0].quantity == Decimal("2")
    assert before <= loaded.updated_at <= datetime.now(UTC)
    assert loaded.updated_at.utcoffset().total_seconds() == 0
    assert "price" not in loaded.holdings[0].model_dump()


def test_new_python_process_reads_persisted_balance(db_path: Path, payload: dict) -> None:
    saved = save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    script = (
        "from pathlib import Path; import sys; "
        "from app.services.balance_store import load_balance; "
        "print(load_balance(Path(sys.argv[1])).model_dump_json())"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script, str(db_path)],
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert json.loads(completed.stdout) == saved.model_dump(mode="json")


def test_fractional_values_are_text_and_not_rounded(db_path: Path, payload: dict) -> None:
    payload["cash"] = "0.00500"
    payload["holdings"][0]["quantity"] = "0.12345678901234567890123456789"
    payload["holdings"][0]["average_cost"] = "80.00000000100"
    saved = save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    assert load_balance(db_path) == saved
    assert str(saved.cash) == "0.00500"
    assert str(saved.holdings[0].quantity) == payload["holdings"][0]["quantity"]
    assert str(saved.holdings[0].average_cost) == "80.00000000100"
    connection = sqlite3.connect(db_path)
    try:
        assert connection.execute("SELECT typeof(cash), cash FROM balance").fetchone() == (
            "text",
            "0.00500",
        )
        assert connection.execute(
            "SELECT typeof(quantity), typeof(average_cost) FROM holdings WHERE ticker = 'AAPL'"
        ).fetchone() == ("text", "text")
    finally:
        connection.close()


def test_whole_balance_replacement_removes_omitted_positions(db_path: Path, payload: dict) -> None:
    save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    payload["cash"] = "250.10"
    payload["balance_date"] = "2026-11-28"
    payload["holdings"] = [payload["holdings"][1]]
    saved = save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    assert load_balance(db_path) == saved
    assert saved.cash == Decimal("250.10")
    assert saved.balance_date.isoformat() == "2026-11-28"
    assert [holding.ticker for holding in saved.holdings] == ["VOO"]


@pytest.mark.parametrize("cash", ["100.00", "0"])
def test_cash_only_or_zero_balance(db_path: Path, payload: dict, cash: str) -> None:
    payload.update(cash=cash, holdings=[])
    saved = save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    assert saved.holdings == []
    assert saved.cash == Decimal(cash)
    assert load_balance(db_path) == saved


def test_confirmation_is_required_without_side_effects(db_path: Path, payload: dict) -> None:
    balance = BalanceInput.model_validate(payload)
    before = db_path.read_bytes()
    for confirmation in (False, 1):
        with pytest.raises(PermissionError):
            save_balance(db_path, balance, confirm=confirmation)
    assert db_path.read_bytes() == before
    assert load_balance(db_path) is None
    assert not (db_path.parent / "backups").exists()


def test_save_requires_initialization(tmp_path: Path, payload: dict) -> None:
    path = tmp_path / "missing.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        save_balance(path, BalanceInput.model_validate(payload), confirm=True)
    assert not path.exists()
    path.touch()
    with pytest.raises(sqlite3.DatabaseError):
        save_balance(path, BalanceInput.model_validate(payload), confirm=True)
    assert path.read_bytes() == b""


def test_automatic_backups_preserve_pre_save_states(db_path: Path, payload: dict) -> None:
    first = save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    first_backups = set((db_path.parent / "backups").glob("*.sqlite3"))
    assert len(first_backups) == 1
    assert load_balance(next(iter(first_backups))) is None
    payload["cash"] = "200.00"
    save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    second_backups = set((db_path.parent / "backups").glob("*.sqlite3")) - first_backups
    assert len(second_backups) == 1
    assert load_balance(next(iter(second_backups))) == first


def test_manual_backup_does_not_overwrite_files(
    db_path: Path, payload: dict, tmp_path: Path
) -> None:
    saved = save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    destination = tmp_path / "copy.sqlite3"
    assert backup_balance_db(db_path, destination) == destination
    assert load_balance(destination) == saved
    before = destination.read_bytes()
    with pytest.raises(FileExistsError):
        backup_balance_db(db_path, destination)
    assert destination.read_bytes() == before
    with pytest.raises(ValueError):
        backup_balance_db(db_path, db_path)
    assert load_balance(db_path) == saved


def test_backup_failure_prevents_balance_change(
    db_path: Path, payload: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    payload["cash"] = "999.00"

    def fail_backup(*args, **kwargs):
        raise OSError("Injected backup failure")

    monkeypatch.setattr(balance_store, "backup_balance_db", fail_backup)
    with pytest.raises(OSError, match="Injected"):
        save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    assert load_balance(db_path) == original


def test_failed_backup_removes_only_its_partial_destination(
    db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "failed.sqlite3"
    original_connect = sqlite3.connect

    class BrokenBackupConnection(sqlite3.Connection):
        def backup(self, *args, **kwargs):
            raise sqlite3.OperationalError("Injected copy failure")

    def connect_with_broken_backup(*args, **kwargs):
        if kwargs.get("uri"):
            kwargs["factory"] = BrokenBackupConnection
        return original_connect(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(balance_store.sqlite3, "connect", connect_with_broken_backup)
        with pytest.raises(sqlite3.OperationalError, match="Injected"):
            backup_balance_db(db_path, destination)
    assert not destination.exists()
    assert load_balance(db_path) is None


def test_failed_insert_rolls_back_entire_replacement(db_path: Path, payload: dict) -> None:
    original = save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    connection = sqlite3.connect(db_path)
    try:
        connection.execute(
            "CREATE TRIGGER fail_insert BEFORE INSERT ON holdings "
            "WHEN NEW.ticker = 'FAIL' BEGIN SELECT RAISE(ABORT, 'Injected insert failure'); END"
        )
        connection.commit()
    finally:
        connection.close()
    payload["cash"] = "999.00"
    payload["holdings"][0]["ticker"] = "FAIL"
    with pytest.raises(sqlite3.IntegrityError, match="Injected"):
        save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    assert load_balance(db_path) == original


@pytest.mark.parametrize("operation", ["initialize", "load", "save", "backup"])
def test_corrupt_database_is_not_reset(tmp_path: Path, payload: dict, operation: str) -> None:
    path = tmp_path / "corrupt.sqlite3"
    contents = b"This is not a SQLite database"
    path.write_bytes(contents)
    with pytest.raises(sqlite3.DatabaseError):
        if operation == "initialize":
            initialize_balance_db(path)
        elif operation == "load":
            load_balance(path)
        elif operation == "save":
            save_balance(path, BalanceInput.model_validate(payload), confirm=True)
        else:
            backup_balance_db(path, tmp_path / "copy.sqlite3")
    assert path.read_bytes() == contents
    assert not (tmp_path / "copy.sqlite3").exists()


def test_initialization_does_not_replace_unrelated_schema(tmp_path: Path) -> None:
    path = tmp_path / "unrelated.sqlite3"
    connection = sqlite3.connect(path)
    try:
        connection.execute("CREATE TABLE unrelated (value TEXT)")
        connection.execute("INSERT INTO unrelated VALUES ('keep')")
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(sqlite3.DatabaseError):
        initialize_balance_db(path)
    connection = sqlite3.connect(path)
    try:
        assert connection.execute("SELECT * FROM unrelated").fetchall() == [("keep",)]
        assert (
            connection.execute("SELECT name FROM sqlite_master WHERE name = 'balance'").fetchall()
            == []
        )
    finally:
        connection.close()


def test_sql_like_ticker_is_stored_as_data(db_path: Path, payload: dict) -> None:
    ticker = "X'); DROP TABLE HOLDINGS; --"
    payload["holdings"][0]["ticker"] = ticker
    save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    assert load_balance(db_path).holdings[0].ticker == ticker


def test_stored_balance_can_feed_existing_valuation(db_path: Path, payload: dict) -> None:
    save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    stored = load_balance(db_path)
    prices = {"AAPL": "100.00", "VOO": "200.00"}
    request = ValuationRequest.model_validate(
        {
            "currency": stored.currency,
            "as_of": "2026-11-27",
            "cash": str(stored.cash),
            "holdings": [
                {**holding.model_dump(mode="json"), "price": prices[holding.ticker]}
                for holding in stored.holdings
            ],
        }
    )
    result = calculate_portfolio_valuation(request)
    assert result.total_value == Decimal("500.00")
    assert result.unrealized_pnl == Decimal("20.00")
    assert result.cash_weight_pct == Decimal("20.0000")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("cash", "-1"),
        ("cash", "NaN"),
        ("cash", "Infinity"),
        ("cash", 100),
        ("cash", None),
        ("currency", "KRW"),
        ("balance_date", "2026-02-30"),
        ("balance_date", "2026-11-27T00:00:00"),
        ("balance_date", 1795737600),
        ("extra", "unexpected"),
    ],
)
def test_invalid_balance_input_is_rejected(payload: dict, field: str, value: object) -> None:
    payload[field] = value
    with pytest.raises(ValidationError):
        BalanceInput.model_validate(payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("quantity", "0"),
        ("quantity", "-1"),
        ("quantity", 2),
        ("quantity", "Infinity"),
        ("average_cost", "-1"),
        ("average_cost", "NaN"),
        ("average_cost", "invalid"),
        ("ticker", " "),
        ("price", "100"),
    ],
)
def test_invalid_holding_input_is_rejected(payload: dict, field: str, value: object) -> None:
    payload["holdings"][0][field] = value
    with pytest.raises(ValidationError):
        BalanceInput.model_validate(payload)


def test_duplicate_tickers_are_rejected_after_normalization(payload: dict) -> None:
    payload["holdings"][1]["ticker"] = " aapl "
    with pytest.raises(ValidationError, match="Duplicate"):
        BalanceInput.model_validate(payload)


def test_mutated_model_is_revalidated_before_write(db_path: Path, payload: dict) -> None:
    balance = BalanceInput.model_validate(payload)
    balance.cash = Decimal("-1")
    with pytest.raises(ValidationError):
        save_balance(db_path, balance, confirm=True)
    assert load_balance(db_path) is None
    assert not (db_path.parent / "backups").exists()


def test_loaded_balance_can_be_edited_and_saved_again(db_path: Path, payload: dict) -> None:
    original = save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    loaded = load_balance(db_path)
    loaded.cash = Decimal("150.00500")
    saved = save_balance(db_path, loaded, confirm=True)
    assert saved.cash == Decimal("150.00500")
    assert load_balance(db_path) == saved
    assert original.cash == Decimal("100.00")
    assert loaded.updated_at == original.updated_at


def test_rejected_overwrite_keeps_existing_balance_and_backups(
    db_path: Path, payload: dict
) -> None:
    original = save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    backups = set((db_path.parent / "backups").iterdir())
    payload["cash"] = "999.00"
    with pytest.raises(PermissionError):
        save_balance(db_path, BalanceInput.model_validate(payload))
    assert load_balance(db_path) == original
    assert set((db_path.parent / "backups").iterdir()) == backups


def test_invalid_stored_data_is_reported_without_reset(db_path: Path, payload: dict) -> None:
    save_balance(db_path, BalanceInput.model_validate(payload), confirm=True)
    connection = sqlite3.connect(db_path)
    try:
        connection.execute("UPDATE balance SET cash = '-1'")
        connection.commit()
    finally:
        connection.close()
    before = db_path.read_bytes()
    for operation in (load_balance, initialize_balance_db):
        with pytest.raises(ValidationError):
            operation(db_path)
    assert db_path.read_bytes() == before
