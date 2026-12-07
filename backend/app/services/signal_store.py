"""Validation runs and forward records in signal.sqlite3 (user decision 2026-12-07).

Kept apart from the market cache so clearing the cache keeps them. Stores tickers, scores and
statistics only; no quantities, cash or cost. Deleting a run has no backup.
"""

import json
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from app.schemas.signal import ValidationRun

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS validation_runs ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT, run_at TEXT NOT NULL, payload TEXT NOT NULL,"
    " confirmed_index INTEGER, confirmed_at TEXT)",
    "CREATE TABLE IF NOT EXISTS forward_records ("
    " ticker TEXT NOT NULL, iso_week TEXT NOT NULL, as_of TEXT NOT NULL, close TEXT NOT NULL,"
    " scores TEXT NOT NULL, weights TEXT NOT NULL, buy_score TEXT, buy_verdict TEXT,"
    " reason TEXT, recorded_at TEXT NOT NULL, PRIMARY KEY (ticker, iso_week))",
)


class AlreadyConfirmed(Exception):
    pass


def _connect(db_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(Path(db_path))
    connection.row_factory = sqlite3.Row
    return connection


def initialize_signal_db(db_path: Path) -> None:
    """Create the file (0600) and tables if missing; existing rows are kept."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.close(os.open(db_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except FileExistsError:
        pass
    with closing(_connect(db_path)) as connection, connection:
        for statement in _SCHEMA:
            connection.execute(statement)


def save_validation(db_path: Path, run: ValidationRun, run_at: datetime) -> int:
    with closing(_connect(db_path)) as connection, connection:
        cursor = connection.execute(
            "INSERT INTO validation_runs (run_at, payload) VALUES (?, ?)",
            (run_at.isoformat(), run.model_dump_json()),
        )
        return cursor.lastrowid


def _public(row: sqlite3.Row) -> dict:
    """The run with every confirm side removed except the confirmed set's."""
    payload = json.loads(row["payload"])
    for index, item in enumerate(payload["results"]):
        if index != row["confirmed_index"]:
            item["confirm"] = None
    return {
        "id": row["id"],
        "run_at": row["run_at"],
        "confirmed_index": row["confirmed_index"],
        "confirmed_at": row["confirmed_at"],
        **payload,
    }


def get_validation(db_path: Path, run_id: int) -> dict | None:
    if not Path(db_path).exists():
        return None
    with closing(_connect(db_path)) as connection:
        row = connection.execute("SELECT * FROM validation_runs WHERE id = ?", (run_id,)).fetchone()
    return None if row is None else _public(row)


def list_validations(db_path: Path) -> list[dict]:
    if not Path(db_path).exists():
        return []
    with closing(_connect(db_path)) as connection:
        rows = connection.execute("SELECT * FROM validation_runs ORDER BY id DESC").fetchall()
    return [_public(row) for row in rows]


def confirm_validation(db_path: Path, run_id: int, set_index: int, now: datetime) -> dict | None:
    """Reveal one set's confirm side. None if no such run; AlreadyConfirmed on a second call."""
    with closing(_connect(db_path)) as connection, connection:
        row = connection.execute("SELECT * FROM validation_runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        if row["confirmed_index"] is not None:
            raise AlreadyConfirmed(f"Run {run_id} is already confirmed")
        if not 0 <= set_index < len(json.loads(row["payload"])["results"]):
            raise IndexError(f"No weight set {set_index} in run {run_id}")
        connection.execute(
            "UPDATE validation_runs SET confirmed_index = ?, confirmed_at = ? WHERE id = ?",
            (set_index, now.isoformat(), run_id),
        )
    return get_validation(db_path, run_id)


def delete_validation(db_path: Path, run_id: int) -> bool:
    if not Path(db_path).exists():
        return False
    with closing(_connect(db_path)) as connection, connection:
        return (
            connection.execute("DELETE FROM validation_runs WHERE id = ?", (run_id,)).rowcount > 0
        )


def iso_week(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def save_forward(db_path: Path, record: dict) -> bool:
    """Insert one weekly record. An existing record is replaced only if it had no buy score."""
    with closing(_connect(db_path)) as connection, connection:
        existing = connection.execute(
            "SELECT buy_score FROM forward_records WHERE ticker = ? AND iso_week = ?",
            (record["ticker"], record["iso_week"]),
        ).fetchone()
        if existing is not None and existing["buy_score"] is not None:
            return False
        connection.execute(
            "INSERT OR REPLACE INTO forward_records (ticker, iso_week, as_of, close, scores,"
            " weights, buy_score, buy_verdict, reason, recorded_at)"
            " VALUES (:ticker, :iso_week, :as_of, :close, :scores, :weights, :buy_score,"
            " :buy_verdict, :reason, :recorded_at)",
            record,
        )
    return True


def load_forward(db_path: Path) -> list[dict]:
    if not Path(db_path).exists():
        return []
    with closing(_connect(db_path)) as connection:
        rows = connection.execute("SELECT * FROM forward_records ORDER BY as_of, ticker").fetchall()
    return [dict(row) for row in rows]
