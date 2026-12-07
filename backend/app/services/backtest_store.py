"""Saved backtest runs in the market cache database (user decision 2026-12-04).

Every run is kept until the user deletes it; deletion removes one run and its results in one
transaction, without a backup. Only tickers and statistics are stored; no asset data.
"""

import json
from contextlib import closing
from datetime import datetime
from pathlib import Path

from app.schemas.signal import BacktestResult
from app.services.market_cache import _connect, _require


def save_backtest(db_path: Path, result: BacktestResult, run_at: datetime) -> int:
    """Store one run and a row per weight set; returns the run id."""
    data = result.model_dump(mode="json")
    with closing(_connect(_require(db_path))) as connection, connection:
        cursor = connection.execute(
            "INSERT INTO backtest_runs (run_at, tickers, missing, scored_samples, "
            "skipped_samples, sample_from, sample_to) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                run_at.isoformat(),
                json.dumps(data["tickers"]),
                json.dumps(data["missing"]),
                data["scored_samples"],
                data["skipped_samples"],
                data["sample_from"],
                data["sample_to"],
            ),
        )
        run_id = cursor.lastrowid
        connection.executemany(
            "INSERT INTO backtest_results (run_id, set_index, weights, stats, spread) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (
                    run_id,
                    index,
                    json.dumps(item["weights"]),
                    json.dumps(item["stats"]),
                    json.dumps(item["spread"]) if item.get("spread") else None,
                )
                for index, item in enumerate(data["results"])
            ],
        )
    return run_id


def list_backtests(db_path: Path) -> list[dict]:
    """All saved runs, newest first, each with its weight-set results (numbers as strings)."""
    db_path = Path(db_path)
    if not db_path.exists():
        return []
    with closing(_connect(db_path)) as connection:
        try:
            runs = connection.execute("SELECT * FROM backtest_runs ORDER BY id DESC").fetchall()
            rows = connection.execute(
                "SELECT * FROM backtest_results ORDER BY run_id, set_index"
            ).fetchall()
        except Exception:  # tables not created yet
            return []
    results: dict[int, list[dict]] = {}
    for row in rows:
        results.setdefault(row["run_id"], []).append(
            {
                "weights": json.loads(row["weights"]),
                "stats": json.loads(row["stats"]),
                # Column added 2026-12-07; a cache not yet migrated has no such column.
                "spread": json.loads(row["spread"])
                if "spread" in row.keys() and row["spread"]
                else None,
            }
        )
    return [
        {
            "id": run["id"],
            "run_at": run["run_at"],
            "tickers": json.loads(run["tickers"]),
            "missing": json.loads(run["missing"]),
            "scored_samples": run["scored_samples"],
            "skipped_samples": run["skipped_samples"],
            "sample_from": run["sample_from"],
            "sample_to": run["sample_to"],
            "results": results.get(run["id"], []),
        }
        for run in runs
    ]


def delete_backtest(db_path: Path, run_id: int) -> bool:
    """Delete one run and its results; False if no such run."""
    with closing(_connect(_require(db_path))) as connection, connection:
        connection.execute("DELETE FROM backtest_results WHERE run_id = ?", (run_id,))
        cursor = connection.execute("DELETE FROM backtest_runs WHERE id = ?", (run_id,))
    return cursor.rowcount > 0
