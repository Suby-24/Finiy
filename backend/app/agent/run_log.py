"""Local log of chat runs (stays on this computer; contains the original chat text, no keys)."""

import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS runs ("
    "id TEXT PRIMARY KEY, at TEXT NOT NULL, original_text TEXT NOT NULL, sent_text TEXT, "
    "masked INTEGER NOT NULL, model TEXT, gemini_called INTEGER NOT NULL, status TEXT NOT NULL, "
    "tools TEXT NOT NULL, error TEXT, duration_ms INTEGER NOT NULL)"
)


def _connect(path: Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except FileExistsError:
        pass
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute(_SCHEMA)
    return connection


def add_run(path: Path, record: dict) -> None:
    with closing(_connect(path)) as connection, connection:
        connection.execute(
            "INSERT INTO runs (id, at, original_text, sent_text, masked, model, gemini_called, "
            "status, tools, error, duration_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record["id"],
                record["at"],
                record["original_text"],
                record.get("sent_text"),
                record.get("masked", 0),
                record.get("model"),
                int(record.get("gemini_called", 0)),
                record["status"],
                json.dumps(record.get("tools", []), ensure_ascii=False),
                record.get("error"),
                record.get("duration_ms", 0),
            ),
        )


def count_gemini_calls_since(path: Path, since: datetime) -> int:
    """gemini_called holds the number of calls in a run: 0 (rule), 1, or 2 (fallback model)."""
    if not Path(path).exists():
        return 0
    with closing(_connect(path)) as connection:
        row = connection.execute(
            "SELECT COALESCE(SUM(gemini_called), 0) FROM runs WHERE at >= ?", (since.isoformat(),)
        ).fetchone()
    return int(row[0])


def list_runs(path: Path, limit: int = 20) -> list[dict]:
    if not Path(path).exists():
        return []
    with closing(_connect(path)) as connection:
        rows = connection.execute(
            "SELECT * FROM runs ORDER BY at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [{**dict(row), "tools": json.loads(row["tools"])} for row in rows]
