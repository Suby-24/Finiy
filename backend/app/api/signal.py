"""Buy/sell rule scores and their backtest (docs/signal-score-draft.md). Disabled in demo mode.

Only POST /api/signal/bars/refresh contacts Massive (tickers and a date window only). Scores and
backtests read the local cache. Validation runs and forward records live in signal.sqlite3
(docs/backtest-validation-draft.md); a run's confirm results are returned only for the one
weight set the user confirms. Results of user-defined rules, not investment advice; the user
places all trades.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.chart import _ticker, record_forward
from app.api.deps import settings
from app.api.errors import ApiError
from app.config import Settings
from app.providers.massive import ProviderNotConfigured
from app.schemas.signal import MAX_BACKTEST_TICKERS, MAX_WEIGHT_SETS, SignalWeights
from app.services.backtest_store import delete_backtest, list_backtests, save_backtest
from app.services.backtest_validation import run_validation
from app.services.balance_store import load_balance
from app.services.daily_bars import eastern_date, last_bar_fetch, load_bars, refresh_bars
from app.services.forward_record import forward_summary
from app.services.market_cache import add_refresh_log, initialize_market_db
from app.services.overview import report_payload
from app.services.sell_price import recent_support_break, sell_prices
from app.services.signal_backtest import run_backtest
from app.services.signal_score import DEFAULT_WEIGHTS, score_signal
from app.services.signal_store import (
    AlreadyConfirmed,
    confirm_validation,
    delete_validation,
    get_validation,
    initialize_signal_db,
    list_validations,
    save_validation,
)
from app.services.tickers import normalize_ticker

router = APIRouter(prefix="/api")

BENCHMARK = "SPY"


def _weight_limit(cfg: Settings, ticker: str) -> dict:
    """F1 from the existing weight-limit check; 'unknown' when the valuation is incomplete."""
    report = report_payload(cfg.balance_db, cfg.market_db)["report"]
    limits = report.get("weight_limits")
    if report["status"] != "complete" or limits is None:
        return {"status": "unknown", "weight_pct": None, "limit_pct": None}
    check = next((c for c in limits["checks"] if c["ticker"] == ticker), None)
    if check is None:
        return {"status": "unknown", "weight_pct": None, "limit_pct": None}
    return {k: check[k] for k in ("status", "weight_pct", "limit_pct")}


class BarsRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tickers: list[str] = Field(min_length=1, max_length=MAX_BACKTEST_TICKERS + 1)
    force: bool = False


class BacktestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tickers: list[str] = Field(min_length=1, max_length=MAX_BACKTEST_TICKERS)
    # The first set is always the confirmed default; these are the alternatives to compare.
    alternatives: list[SignalWeights] = Field(default_factory=list, max_length=MAX_WEIGHT_SETS - 1)


def _tickers(cfg: Settings, raw: list[str]) -> list[str]:
    if cfg.demo:
        raise ApiError(403, "demo_mode", "Stock analysis is disabled in demo mode")
    try:
        return list(dict.fromkeys(normalize_ticker(t) for t in raw))
    except ValueError as error:
        raise ApiError(422, "validation_error", str(error)) from None


@router.post("/signal/bars/refresh")
def refresh_many_bars(
    body: BarsRefreshRequest, request: Request, cfg: Settings = Depends(settings)
) -> dict:
    """One job, one Massive client, so the free-plan spacing holds across tickers."""
    tickers = _tickers(cfg, body.tickers)
    try:
        provider = request.app.state.provider_factory()
    except ProviderNotConfigured as error:
        raise ApiError(400, "provider_not_configured", str(error)) from None
    initialize_market_db(cfg.market_db)

    def work(progress):
        succeeded, failed = [], []
        for ticker in tickers:
            try:
                outcome = refresh_bars(
                    cfg.market_db, ticker, provider, datetime.now(UTC), force=body.force
                )
            except Exception as error:  # keep going; stored bars stay as they were
                failed.append(ticker)
                progress({"ticker": ticker, "status": "failed", "error": str(error)})
                continue
            if outcome["status"] == "updated":
                succeeded.append(ticker)
            progress(outcome)
        add_refresh_log(
            cfg.market_db,
            "bars",
            requested=tickers,
            succeeded=succeeded,
            failed=failed,
            note="backtest list",
        )
        outcome = {"updated": len(succeeded), "failed": len(failed)}
        outcome.update(record_forward(cfg, [t for t in tickers if t not in failed]))
        return outcome

    return {"job": request.app.state.jobs.start("bars", len(tickers), work)}


@router.post("/signal/backtest")
def backtest(body: BacktestRequest, cfg: Settings = Depends(settings)) -> dict:
    tickers = _tickers(cfg, body.tickers)
    benchmark = load_bars(cfg.market_db, BENCHMARK)
    if not benchmark:
        raise ApiError(400, "no_benchmark", "SPY daily bars are needed; fetch them first")
    weight_sets = [SignalWeights(**DEFAULT_WEIGHTS), *body.alternatives]
    result = run_backtest({t: load_bars(cfg.market_db, t) for t in tickers}, benchmark, weight_sets)
    initialize_market_db(cfg.market_db)
    run_id = save_backtest(cfg.market_db, result, datetime.now(UTC))
    return {"id": run_id, "result": result.model_dump(mode="json")}


@router.get("/signal/backtests")
def backtests(cfg: Settings = Depends(settings)) -> dict:
    if cfg.demo:
        raise ApiError(403, "demo_mode", "Stock analysis is disabled in demo mode")
    return {"runs": list_backtests(cfg.market_db)}


@router.delete("/signal/backtests/{run_id}")
def remove_backtest(run_id: int, cfg: Settings = Depends(settings)) -> dict:
    if cfg.demo:
        raise ApiError(403, "demo_mode", "Stock analysis is disabled in demo mode")
    if not cfg.market_db.exists() or not delete_backtest(cfg.market_db, run_id):
        raise ApiError(404, "not_found", f"No saved backtest {run_id}")
    return {"deleted": run_id}


class ValidationRequest(BacktestRequest):
    pass


class ConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    set_index: int = Field(ge=0, lt=MAX_WEIGHT_SETS)


def _no_demo(cfg: Settings) -> None:
    if cfg.demo:
        raise ApiError(403, "demo_mode", "Stock analysis is disabled in demo mode")


@router.post("/signal/validations")
def validate(body: ValidationRequest, cfg: Settings = Depends(settings)) -> dict:
    tickers = _tickers(cfg, body.tickers)
    benchmark = load_bars(cfg.market_db, BENCHMARK)
    if not benchmark:
        raise ApiError(400, "no_benchmark", "SPY daily bars are needed; fetch them first")
    weight_sets = [SignalWeights(**DEFAULT_WEIGHTS), *body.alternatives]
    run = run_validation({t: load_bars(cfg.market_db, t) for t in tickers}, benchmark, weight_sets)
    initialize_signal_db(cfg.signal_db)
    run_id = save_validation(cfg.signal_db, run, datetime.now(UTC))
    return {"run": get_validation(cfg.signal_db, run_id)}


@router.get("/signal/validations")
def validations(cfg: Settings = Depends(settings)) -> dict:
    _no_demo(cfg)
    return {"runs": list_validations(cfg.signal_db)}


@router.post("/signal/validations/{run_id}/confirm")
def confirm(run_id: int, body: ConfirmRequest, cfg: Settings = Depends(settings)) -> dict:
    _no_demo(cfg)
    if not cfg.signal_db.exists():
        raise ApiError(404, "not_found", f"No validation run {run_id}")
    try:
        run = confirm_validation(cfg.signal_db, run_id, body.set_index, datetime.now(UTC))
    except AlreadyConfirmed as error:
        raise ApiError(409, "already_confirmed", str(error)) from None
    except IndexError as error:
        raise ApiError(422, "validation_error", str(error)) from None
    if run is None:
        raise ApiError(404, "not_found", f"No validation run {run_id}")
    return {"run": run}


@router.delete("/signal/validations/{run_id}")
def remove_validation(run_id: int, cfg: Settings = Depends(settings)) -> dict:
    _no_demo(cfg)
    if not delete_validation(cfg.signal_db, run_id):
        raise ApiError(404, "not_found", f"No validation run {run_id}")
    return {"deleted": run_id}


@router.get("/signal/forward")
def forward(cfg: Settings = Depends(settings)) -> dict:
    _no_demo(cfg)
    return {"forward": forward_summary(cfg.signal_db, cfg.market_db).model_dump(mode="json")}


# Declared last so /signal/backtests is not read as a ticker.
@router.get("/signal/{ticker}")
def signal(ticker: str, cfg: Settings = Depends(settings)) -> dict:
    ticker = _ticker(cfg, ticker)
    bars = load_bars(cfg.market_db, ticker)
    if not bars:
        raise ApiError(404, "no_bars", f"No daily bars stored for {ticker}; fetch them first")
    benchmark = bars if ticker == BENCHMARK else load_bars(cfg.market_db, BENCHMARK)
    result = score_signal(bars, benchmark, eastern_date(datetime.now(UTC)))
    balance = load_balance(cfg.balance_db)
    holding = next((h for h in balance.holdings if h.ticker == ticker), None) if balance else None
    held = holding is not None
    prices = support_break = None
    if held:
        prices = sell_prices(bars, holding.average_cost).model_dump(mode="json")
        found = recent_support_break(bars)
        support_break = found.model_dump(mode="json") if found else None
    else:  # sell scores, sell prices and support breaks are shown for holdings only
        result = result.model_copy(update={"sell_score": None, "sell_verdict": None})
    return {
        "signal": result.model_dump(mode="json"),
        "held": held,
        "sell_prices": prices,
        "support_break": support_break,
        "weight_limit": _weight_limit(cfg, ticker) if held else None,
        "benchmark": {"ticker": BENCHMARK, "fetch": last_bar_fetch(cfg.market_db, BENCHMARK)},
    }
