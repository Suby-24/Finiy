"""Read-only long-history views (/api/history). Synthetic data only."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.schemas.signal import BacktestResult, SignalWeights
from app.services.backtest_validation import run_validation
from app.services.signal_score import DEFAULT_WEIGHTS
from app.services.signal_store import initialize_signal_db, save_validation
from app.services.stooq_history import REPORT_FOLDER, list_reports
from tests.api_helpers import ApiClient
from tests.test_signal_score import make_bars, wave

RESULT = BacktestResult(
    tickers=["AAA", "BBB"],
    missing=[],
    scored_samples=0,
    skipped_samples=0,
    sample_from=None,
    sample_to=None,
    results=[],
)


@pytest.fixture
def api(tmp_path: Path) -> ApiClient:
    return ApiClient(tmp_path / "private")


def _write(folder: Path, name: str, text: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text)


def test_reports_newest_first_and_bad_files_skipped(api) -> None:
    folder = api.settings.data_dir / REPORT_FOLDER
    body = RESULT.model_dump_json()
    _write(folder, "backtest-20261210T010000Z-seed1-n50.json", body)
    _write(folder, "backtest-20261212T205221Z-seed0-n300.json", body)
    _write(folder, "backtest-20261211T000000Z-seed2-n10.json", "{broken")
    _write(folder, "notes.json", body)  # name does not match: ignored, not counted
    _write(folder, "backtest-x.json", body)
    response = api.get("/api/history/reports")
    assert response.status_code == 200
    data = response.json()
    assert [r["name"] for r in data["reports"]] == [
        "backtest-20261212T205221Z-seed0-n300.json",
        "backtest-20261210T010000Z-seed1-n50.json",
    ]
    first = data["reports"][0]
    assert (first["seed"], first["count"]) == (0, 300)
    assert first["created_at"].startswith("2026-12-12T20:52:21")
    assert first["result"]["tickers"] == ["AAA", "BBB"]
    assert data["skipped"] == 1
    assert str(api.settings.data_dir) not in response.text


def test_reports_folder_missing(tmp_path: Path) -> None:
    assert list_reports(tmp_path / "none") == ([], 0)


def test_reports_ignore_subfolders(tmp_path: Path) -> None:
    (tmp_path / "backtest-20261210T010000Z-seed1-n50.json").mkdir()
    assert list_reports(tmp_path) == ([], 0)


def test_validations_from_history_db(api) -> None:
    assert api.get("/api/history/validations").json() == {"runs": []}  # no file
    db = api.settings.history_db
    db.parent.mkdir(parents=True, exist_ok=True)
    db.touch()  # scanned only, no runs table
    assert api.get("/api/history/validations").json() == {"runs": []}
    names = [f"T{i}" for i in range(12)]
    bars = {n: make_bars(n, wave(420 + 3 * i)) for i, n in enumerate(names)}
    run = run_validation(bars, make_bars("SPY", wave(430)), [SignalWeights(**DEFAULT_WEIGHTS)])
    initialize_signal_db(db)
    save_validation(db, run, datetime(2026, 12, 13, tzinfo=UTC))
    runs = api.get("/api/history/validations").json()["runs"]
    assert len(runs) == 1 and runs[0]["confirmed_index"] is None
    assert all(item.get("confirm") is None for item in runs[0]["results"])
    # screen validations (signal.sqlite3) are not mixed in
    assert api.get("/api/signal/validations").json()["runs"] == []


def test_demo_returns_empty(tmp_path: Path) -> None:
    demo = ApiClient(tmp_path / "demo", demo=True)
    folder = demo.settings.data_dir / REPORT_FOLDER
    _write(folder, "backtest-20261210T010000Z-seed1-n50.json", RESULT.model_dump_json())
    assert demo.get("/api/history/reports").json() == {"reports": [], "skipped": 0}
    assert demo.get("/api/history/validations").json() == {"runs": []}


def test_history_routes_are_read_only(api) -> None:
    assert api.post("/api/history/reports", json={}).status_code == 405
    # DELETE without a JSON content type is refused by the local-request guard first
    assert api.delete("/api/history/validations").status_code in (403, 405)
