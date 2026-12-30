import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from app.services.report_store import list_reports, load_report, report_before, save_report
from tests.test_daily_report import build

NOW = datetime(2026, 1, 7, tzinfo=UTC)


def test_missing_file_is_empty_and_not_created(tmp_path: Path) -> None:
    db = tmp_path / "reports.sqlite3"
    assert list_reports(db) == [] and load_report(db, date(2026, 1, 6)) is None
    assert report_before(db, date(2026, 1, 6)) is None and not db.exists()


def test_round_trip_permissions_replace_and_order(tmp_path: Path) -> None:
    db = tmp_path / "private" / "reports.sqlite3"
    report = build()
    older = report.model_copy(update={"report_date": date(2026, 1, 5), "summary": "old"})
    save_report(db, older, NOW)
    save_report(db, report, NOW)
    assert db.stat().st_mode & 0o777 == 0o600
    assert load_report(db, date(2026, 1, 6)) == report

    changed = report.model_copy(update={"status": "partial"})
    save_report(db, changed, NOW.replace(hour=5))
    listed = list_reports(db)
    assert [(r["report_date"], r["status"]) for r in listed] == [
        ("2026-01-06", "partial"),
        ("2026-01-05", "complete"),
    ]
    assert load_report(db, date(2026, 1, 5)).summary == "old"
    assert report_before(db, date(2026, 1, 6)).report_date == date(2026, 1, 5)
    assert report_before(db, date(2026, 1, 5)) is None


def test_a_failed_save_keeps_the_old_report(tmp_path: Path) -> None:
    db = tmp_path / "reports.sqlite3"
    save_report(db, build(), NOW)
    broken = build().model_copy(update={"status": "bad"})
    with pytest.raises(sqlite3.IntegrityError):
        save_report(db, broken, NOW)
    assert load_report(db, date(2026, 1, 6)).status == "complete"
