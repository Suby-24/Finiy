"""Financial quality and price range for one ticker in chat (docs/done/chat-reliability-draft.md).

Buy score, entry verdict and sell signal are left out of the result, not just hidden on screen:
in chat only get_buy_score shows a buy verdict, when it is asked for.
"""

from app.config import Settings
from app.schemas.financials import Company
from app.services.combined import SIGNAL_MISSING, analyze
from app.tools.registry import ToolSpec, register

_SHOWN = (
    "ticker",
    "held",
    "quality",
    "candidate",
    "price_range",
    "position",
    "close",
    "as_of",
    "annual_end",
    "filed",
    "warnings",
)


def _combined(cfg: Settings, args: Company) -> dict:
    data: dict = {"status": "demo", "ticker": args.ticker}
    if not cfg.demo:  # stock analysis is disabled in demo mode, as on the analysis screen
        full = analyze(cfg, args.ticker)
        shown = {key: full[key] for key in _SHOWN}
        shown["warnings"] = [w for w in full["warnings"] if w != SIGNAL_MISSING]
        if shown["as_of"] is not None:
            shown["as_of"] = shown["as_of"].isoformat()
        data = {
            "status": "ok" if full["annual_end"] else "no_financials",
            **shown,
            "bars_before_filing": full["verdict"] == "before_filing",
        }
    return {"kind": "combined", "data": data}


register(
    ToolSpec(
        "get_combined_analysis",
        "Summarize one explicit ticker from stored data: financial quality, the price range its "
        "financials support, and warnings. No buy or sell signal.",
        Company,
        "read",
        _combined,
    )
)
