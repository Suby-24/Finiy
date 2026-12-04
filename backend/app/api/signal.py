"""Buy/sell rule scores (docs/signal-score-draft.md). Reads the local cache only; no network.

SPY bars (for B1) are fetched with the existing POST /api/chart/SPY/refresh. Disabled in demo mode.
Results of user-defined rules, not investment advice; the user places all trades.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends

from app.api.chart import _ticker
from app.api.deps import settings
from app.api.errors import ApiError
from app.config import Settings
from app.services.daily_bars import eastern_date, last_bar_fetch, load_bars
from app.services.overview import held_tickers, report_payload
from app.services.signal_score import score_signal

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


@router.get("/signal/{ticker}")
def signal(ticker: str, cfg: Settings = Depends(settings)) -> dict:
    ticker = _ticker(cfg, ticker)
    bars = load_bars(cfg.market_db, ticker)
    if not bars:
        raise ApiError(404, "no_bars", f"No daily bars stored for {ticker}; fetch them first")
    benchmark = bars if ticker == BENCHMARK else load_bars(cfg.market_db, BENCHMARK)
    result = score_signal(bars, benchmark, eastern_date(datetime.now(UTC)))
    held = ticker in held_tickers(cfg.balance_db)
    if not held:  # sell scores are shown for holdings only
        result = result.model_copy(update={"sell_score": None, "sell_verdict": None})
    return {
        "signal": result.model_dump(mode="json"),
        "held": held,
        "weight_limit": _weight_limit(cfg, ticker) if held else None,
        "benchmark": {"ticker": BENCHMARK, "fetch": last_bar_fetch(cfg.market_db, BENCHMARK)},
    }
