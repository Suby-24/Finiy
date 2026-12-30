"""Local log of chat runs (stays on this computer; contains the original chat text, no keys).

`runs` has one row per request, `run_steps` one row per model call or tool, in order. `sent` is
new text that went to Gemini because of that row (the request, or a tool result), or NULL when
nothing did. `reply` is what Gemini wrote or why the call failed.
"""

import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

_RUNS = (
    "CREATE TABLE IF NOT EXISTS runs ("
    "id TEXT PRIMARY KEY, at TEXT NOT NULL, original_text TEXT NOT NULL, sent_text TEXT, "
    "masked INTEGER NOT NULL, model TEXT, gemini_called INTEGER NOT NULL, status TEXT NOT NULL, "
    "tools TEXT NOT NULL, error TEXT, duration_ms INTEGER NOT NULL, stop_reason TEXT)"
)
_STEPS = (
    "CREATE TABLE IF NOT EXISTS run_steps ("
    "run_id TEXT NOT NULL REFERENCES runs(id), step INTEGER NOT NULL, "
    "kind TEXT NOT NULL CHECK (kind IN ('model', 'tool')), name TEXT NOT NULL, args TEXT, "
    "sent TEXT, reply TEXT, status TEXT NOT NULL, duration_ms INTEGER NOT NULL, "
    "PRIMARY KEY (run_id, step))"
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
    connection.execute(_RUNS)
    connection.execute(_STEPS)
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(runs)")}
    if "stop_reason" not in columns:  # databases from before the agent loop
        connection.execute("ALTER TABLE runs ADD COLUMN stop_reason TEXT")
    return connection


def add_run(path: Path, record: dict, steps: list[dict] | None = None) -> None:
    """Save a finished run and its steps together, or neither."""
    with closing(_connect(path)) as connection, connection:
        connection.execute(
            "INSERT INTO runs (id, at, original_text, sent_text, masked, model, gemini_called, "
            "status, tools, error, duration_ms, stop_reason) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                record.get("stop_reason"),
            ),
        )
        connection.executemany(
            "INSERT INTO run_steps (run_id, step, kind, name, args, sent, reply, status, "
            "duration_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    record["id"],
                    number,
                    step["kind"],
                    step["name"],
                    json.dumps(step["args"], ensure_ascii=False) if "args" in step else None,
                    step.get("sent"),
                    step.get("reply"),
                    step["status"],
                    step["duration_ms"],
                )
                for number, step in enumerate(steps or [], start=1)
            ],
        )


def count_gemini_calls_since(path: Path, since: datetime) -> int:
    """gemini_called holds the number of calls in a run: 0 for a rule, up to 4 in the loop."""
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
        steps: dict[str, list[dict]] = {row["id"]: [] for row in rows}
        marks = ", ".join("?" * len(steps))
        for row in connection.execute(
            f"SELECT * FROM run_steps WHERE run_id IN ({marks}) ORDER BY run_id, step",
            list(steps),
        ):
            step = dict(row)
            step["args"] = json.loads(step["args"]) if step["args"] else None
            steps[step.pop("run_id")].append(step)
    return [
        {**dict(row), "tools": json.loads(row["tools"]), "run_steps": steps[row["id"]]}
        for row in rows
    ]
