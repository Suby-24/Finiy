"""Daily report: publish on request, then read the saved ones (docs/done/daily-report-draft.md).

POST contacts Massive only (tickers and date windows). GET reads the local reports file.
Nothing here is sent to an LLM.
"""

from datetime import date

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict

from app.api.chart import record_forward
from app.api.deps import settings
from app.api.errors import ApiError
from app.api.refresh import _prepare
from app.config import Settings
from app.services.report_publish import publish_daily_report, report_tickers
from app.services.report_store import list_reports, load_report

router = APIRouter(prefix="/api")


class PublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


@router.post("/reports/daily")
def publish(body: PublishRequest, request: Request, cfg: Settings = Depends(settings)) -> dict:
    held, provider = _prepare(request.app, cfg, None)

    def work(progress):
        report = publish_daily_report(cfg, provider, held, record=record_forward, progress=progress)
        return {"report_date": report.report_date.isoformat(), "status": report.status}

    # The last step is the news, so the total is one more than the tickers.
    total = len(report_tickers(held)) + 1
    return {"job": request.app.state.jobs.start("daily_report", total, work)}


@router.get("/reports/daily")
def saved_reports(cfg: Settings = Depends(settings)) -> dict:
    return {"reports": list_reports(cfg.report_db)}


@router.get("/reports/daily/{report_date}")
def saved_report(report_date: date, cfg: Settings = Depends(settings)) -> dict:
    report = load_report(cfg.report_db, report_date)
    if report is None:
        raise ApiError(404, "report_not_found", f"No daily report saved for {report_date}")
    return {"report": report.model_dump(mode="json")}
