"""Read-only view of long-history results made by app.history_cli (docs/stooq-history-draft.md).

Runs happen only on the command line. These routes list saved backtest reports and validation
runs; nothing is run, confirmed or deleted here. Confirm-side results stay hidden until the
user confirms one set with `history_cli confirm`. Demo mode returns empty lists.
"""

import sqlite3

from fastapi import APIRouter, Depends

from app.api.deps import settings
from app.config import Settings
from app.services.signal_store import list_validations
from app.services.stooq_history import REPORT_FOLDER, list_reports

router = APIRouter(prefix="/api/history")


@router.get("/reports")
def reports(cfg: Settings = Depends(settings)) -> dict:
    if cfg.demo:
        return {"reports": [], "skipped": 0}
    items, skipped = list_reports(cfg.data_dir / REPORT_FOLDER)
    return {
        "reports": [{**item, "result": item["result"].model_dump(mode="json")} for item in items],
        "skipped": skipped,
    }


@router.get("/validations")
def validations(cfg: Settings = Depends(settings)) -> dict:
    if cfg.demo:
        return {"runs": []}
    try:
        return {"runs": list_validations(cfg.history_db)}
    except sqlite3.OperationalError:  # scanned but never validated: no runs table yet
        return {"runs": []}
