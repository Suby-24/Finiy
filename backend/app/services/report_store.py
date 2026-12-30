"""Saved daily reports in reports.sqlite3, one per trading day.

Personal data: payloads hold total assets, amounts and average costs. Never leaves this computer.
"""

import os
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path

from app.schemas.daily_report import DailyReport

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS daily_reports ("
    "report_date TEXT PRIMARY KEY, previous_date TEXT, "
    "status TEXT NOT NULL CHECK (status IN ('complete', 'partial')), "
    "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, payload TEXT NOT NULL)"
)


def _connect(db_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(Path(db_path))
    connection.row_factory = sqlite3.Row
    return connection


def save_report(db_path: Path, report: DailyReport, now: datetime) -> None:
    """Create the file (0600) if missing; the same trading day is replaced, others are kept."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.close(os.open(db_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except FileExistsError:
        pass
    at = now.astimezone(UTC).isoformat()
    previous = report.previous_date.isoformat() if report.previous_date else None
    with closing(_connect(db_path)) as connection, connection:
        connection.execute(_SCHEMA)
        connection.execute(
            "INSERT INTO daily_reports "
            "(report_date, previous_date, status, created_at, updated_at, payload) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (report_date) DO UPDATE SET "
            "previous_date = excluded.previous_date, status = excluded.status, "
            "updated_at = excluded.updated_at, payload = excluded.payload",
            (
                report.report_date.isoformat(),
                previous,
                report.status,
                at,
                at,
                report.model_dump_json(),
            ),
        )


def _rows(db_path: Path, query: str, values: tuple = ()) -> list[sqlite3.Row]:
    if not Path(db_path).exists():
        return []
    with closing(_connect(db_path)) as connection:
        return connection.execute(query, values).fetchall()


def list_reports(db_path: Path) -> list[dict]:
    """Newest first."""
    rows = _rows(
        db_path,
        "SELECT report_date, status, updated_at FROM daily_reports ORDER BY report_date DESC",
    )
    return [dict(row) for row in rows]


def _parse(rows: list[sqlite3.Row]) -> DailyReport | None:
    return DailyReport.model_validate_json(rows[0]["payload"]) if rows else None


def load_report(db_path: Path, day: date) -> DailyReport | None:
    return _parse(
        _rows(
            db_path, "SELECT payload FROM daily_reports WHERE report_date = ?", (day.isoformat(),)
        )
    )


def report_before(db_path: Path, day: date) -> DailyReport | None:
    """The latest report for a trading day earlier than `day`."""
    return _parse(
        _rows(
            db_path,
            "SELECT payload FROM daily_reports WHERE report_date < ? "
            "ORDER BY report_date DESC LIMIT 1",
            (day.isoformat(),),
        )
    )
