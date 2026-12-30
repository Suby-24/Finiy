"""Rule-based buy score for one ticker in chat, the same as on the analysis screen.

Shown on screen only: the tool has no digest, so the score never reaches Gemini. This is the one
chat tool with a buy verdict (user decision 2026-12-30). Local cache only, no network.
"""

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import Settings
from app.services.daily_bars import eastern_date, load_bars
from app.services.overview import held_tickers
from app.services.signal_score import score_signal
from app.services.tickers import normalize_ticker
from app.tools.registry import ToolSpec, register

BENCHMARK = "SPY"
_SHOWN = {"as_of", "close", "variables", "buy_score", "buy_verdict", "new_low", "warnings"}


class BuyScoreArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = Field(
        description="US ticker of the stock asked about; if a follow-up names none, the one in "
        "the latest earlier request"
    )

    _normalize = field_validator("ticker")(normalize_ticker)


def _buy_score(cfg: Settings, args: BuyScoreArgs) -> dict:
    data: dict = {"status": "demo", "ticker": args.ticker, "held": False, "signal": None}
    if not cfg.demo:  # stock analysis is disabled in demo mode, as on the analysis screen
        data["held"] = args.ticker in held_tickers(cfg.balance_db)
        bars = load_bars(cfg.market_db, args.ticker)
        data["status"] = "ok" if bars else "no_bars"
        if bars:
            benchmark = bars if args.ticker == BENCHMARK else load_bars(cfg.market_db, BENCHMARK)
            signal = score_signal(bars, benchmark, eastern_date(datetime.now(UTC)))
            data["signal"] = signal.model_dump(mode="json", include=_SHOWN)
    return {"kind": "buy_score", "data": data}


register(
    ToolSpec(
        "get_buy_score",
        "Show the app's rule-based buy score (매수 점수) and result for one ticker, from stored "
        "daily bars. Use when the user asks for the buy score or buy signal.",
        BuyScoreArgs,
        "read",
        _buy_score,
    )
)
