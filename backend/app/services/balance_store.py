"""Local single-balance storage with explicit confirmation and pre-save backups."""

import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from app.schemas.balance import BalanceInput, StoredBalance

_SCHEMA_COLUMNS = {
    "balance": {"id", "currency", "balance_date", "cash", "updated_at"},
    "holdings": {"ticker", "quantity", "average_cost", "position_index"},
}


def _connect_existing(db_path: Path, *, read_only: bool = False) -> sqlite3.Connection:
    mode = "ro" if read_only else "rw"
    connection = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode={mode}", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _check_schema(connection: sqlite3.Connection) -> None:
    # Table names are constants, never user input.
    for table, expected_columns in _SCHEMA_COLUMNS.items():
        columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
        if columns != expected_columns:
            raise sqlite3.DatabaseError("Balance database is not initialized or has invalid schema")


def _read_balance(connection: sqlite3.Connection) -> StoredBalance | None:
    _check_schema(connection)
    balances = connection.execute("SELECT * FROM balance").fetchall()
    holdings = connection.execute("SELECT * FROM holdings ORDER BY position_index").fetchall()
    if not balances:
        if holdings:
            raise sqlite3.DatabaseError("Holdings exist without a balance")
        return None
    if len(balances) != 1 or balances[0]["id"] != 1:
        raise sqlite3.DatabaseError("Expected exactly one balance with id 1")
    balance = balances[0]
    return StoredBalance.model_validate(
        {
            "currency": balance["currency"],
            "balance_date": balance["balance_date"],
            "cash": balance["cash"],
            "updated_at": balance["updated_at"],
            "holdings": [
                {
                    "ticker": holding["ticker"],
                    "quantity": holding["quantity"],
                    "average_cost": holding["average_cost"],
                }
                for holding in holdings
            ],
        }
    )


def initialize_balance_db(db_path: Path) -> None:
    """Create an empty schema, or validate an existing one without clearing data."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        descriptor = os.open(db_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        pass
    else:
        os.close(descriptor)

    with closing(_connect_existing(db_path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        if not tables:
            connection.execute(
                "CREATE TABLE balance ("
                "id INTEGER PRIMARY KEY CHECK (id = 1), "
                "currency TEXT NOT NULL CHECK (currency = 'USD'), "
                "balance_date TEXT NOT NULL, cash TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE holdings ("
                "ticker TEXT PRIMARY KEY NOT NULL, quantity TEXT NOT NULL, "
                "average_cost TEXT NOT NULL, "
                "position_index INTEGER NOT NULL UNIQUE CHECK (position_index >= 0))"
            )
        _read_balance(connection)


def load_balance(db_path: Path) -> StoredBalance | None:
    """Read a consistent snapshot; a missing file is not created."""
    db_path = Path(db_path)
    if not db_path.exists():
        return None
    with closing(_connect_existing(db_path, read_only=True)) as connection:
        connection.execute("BEGIN")
        return _read_balance(connection)


def backup_balance_db(db_path: Path, backup_path: Path) -> Path:
    """Copy a valid initialized database; never overwrite an existing destination."""
    db_path, backup_path = Path(db_path), Path(backup_path)
    if db_path.resolve() == backup_path.resolve():
        raise ValueError("Backup destination must differ from the source database")
    with closing(_connect_existing(db_path, read_only=True)) as source:
        source.execute("BEGIN")
        _read_balance(source)
        backup_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(backup_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        try:
            with closing(sqlite3.connect(backup_path)) as destination:
                source.backup(destination)
                if destination.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise sqlite3.DatabaseError("Backup integrity check failed")
        except BaseException:
            backup_path.unlink(missing_ok=True)
            raise
    return backup_path


def new_backup_path(db_path: Path) -> Path:
    """Unique path in the backups folder next to the database."""
    db_path = Path(db_path)
    return (
        db_path.parent
        / "backups"
        / f"{db_path.stem}_{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}_{uuid4().hex}.sqlite3"
    )


def save_balance(
    db_path: Path,
    balance: BalanceInput,
    *,
    confirm: bool = False,
) -> StoredBalance:
    """Replace the whole balance atomically after caller confirmation and backup."""
    if confirm is not True:
        raise PermissionError("Saving a balance requires explicit confirmation")
    # Validate a copy again in case the caller mutated a model after construction.
    payload = balance.model_dump(mode="json")
    if isinstance(balance, StoredBalance):
        payload.pop("updated_at")
    balance = BalanceInput.model_validate(payload)
    db_path = Path(db_path)
    with closing(_connect_existing(db_path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        _read_balance(connection)
        backup_path = new_backup_path(db_path)
        # A separate read connection backs up the old committed state while this
        # connection holds the writer reservation, before any rows are changed.
        backup_balance_db(db_path, backup_path)
        updated_at = datetime.now(UTC).isoformat()
        connection.execute("DELETE FROM holdings")
        connection.execute(
            "INSERT INTO balance (id, currency, balance_date, cash, updated_at) "
            "VALUES (1, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
            "currency = excluded.currency, balance_date = excluded.balance_date, "
            "cash = excluded.cash, updated_at = excluded.updated_at",
            (balance.currency, balance.balance_date.isoformat(), str(balance.cash), updated_at),
        )
        connection.executemany(
            "INSERT INTO holdings (ticker, quantity, average_cost, position_index) "
            "VALUES (?, ?, ?, ?)",
            [
                (holding.ticker, str(holding.quantity), str(holding.average_cost), index)
                for index, holding in enumerate(balance.holdings)
            ],
        )
        stored = _read_balance(connection)
        assert stored is not None
    return stored
