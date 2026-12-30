from fastapi import APIRouter, Depends, Request

from app.api.deps import settings
from app.api.errors import ApiError
from app.config import Settings
from app.providers import sec_edgar
from app.schemas.financials import Company
from app.services.combined import analyze
from app.services.fair_value_inputs import extract
from app.services.financial_parser import parse
from app.services.financial_report import report
from app.services.financial_store import save
from app.services.tickers import normalize_ticker

router = APIRouter(prefix="/api/financials")


def start_financial(app, cfg, ticker):
    if cfg.demo:
        raise ApiError(403, "demo_mode", "데모에서는 SEC 갱신을 사용할 수 없습니다.")
    try:
        sec_edgar.contact()
    except ValueError as error:
        raise ApiError(400, "sec_contact", str(error)) from None

    def work(progress):
        meta, facts = sec_edgar.fetch(ticker)
        data = parse(ticker, meta, facts)
        data["fair_value_inputs"] = extract(int(meta.get("sic") or 0), facts, data["years"])
        save(cfg.financial_db, data)
        progress({"ticker": ticker, "status": "updated"})
        return {"updated": 1}

    return app.state.jobs.start("financial", 1, work)


@router.post("/refresh")
def refresh(body: Company, request: Request, cfg: Settings = Depends(settings)):
    return {"job": start_financial(request.app, cfg, body.ticker)}


def _ticker(ticker: str) -> str:
    try:
        return normalize_ticker(ticker)
    except ValueError:
        raise ApiError(422, "bad_ticker", "티커를 확인하세요.") from None


@router.get("/{ticker}/combined")
def combined(ticker: str, cfg: Settings = Depends(settings)):
    return analyze(cfg, _ticker(ticker))


@router.get("/{ticker}")
def read(ticker: str, cfg: Settings = Depends(settings)):
    return report(cfg, _ticker(ticker))
