"""Chart statistics for chat (docs/done/chart-chat-tool-draft.md). Local cache only, no network.

Buy and sell scores are left out; get_buy_score shows the buy score when it is asked for.
"""

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import Settings
from app.schemas.chart import ChartPeriod
from app.services.chart_indicators import analyze
from app.services.daily_bars import eastern_date, load_bars
from app.services.overview import held_tickers
from app.services.sell_price import recent_support_break
from app.services.tickers import normalize_ticker
from app.tools.registry import ToolSpec, register

# Only the graph needs these.
_GRAPH_ONLY = {"series": True, "volume_profile": {"buckets"}}


class ChartArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = Field(description="One US ticker named in the request")
    period: ChartPeriod = Field("1y", description="Window for support and resistance levels")

    _normalize = field_validator("ticker")(normalize_ticker)


def _chart(cfg: Settings, args: ChartArgs) -> dict:
    def result(status: str, held: bool = False, analysis=None, support_break=None) -> dict:
        return {
            "kind": "chart",
            "data": {
                "status": status,
                "ticker": args.ticker,
                "held": held,
                "analysis": analysis,
                "support_break": support_break,
            },
        }

    if cfg.demo:  # stock analysis is disabled in demo mode, as on the analysis screen
        return result("demo")
    held = args.ticker in held_tickers(cfg.balance_db)
    bars = load_bars(cfg.market_db, args.ticker)
    if not bars:
        return result("no_bars", held)
    analysis = analyze(bars, args.period, eastern_date(datetime.now(UTC)))
    found = recent_support_break(bars) if held else None
    return result(
        "ok",
        held,
        analysis.model_dump(mode="json", exclude=_GRAPH_ONLY),
        found.model_dump(mode="json") if found else None,
    )


register(
    ToolSpec(
        "get_chart_analysis",
        "Show price-chart statistics for one explicit ticker from stored daily bars: period "
        "returns, moving averages, support and resistance levels. No buy or sell advice.",
        ChartArgs,
        "read",
        _chart,
    )
)
