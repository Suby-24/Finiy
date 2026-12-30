"""Chat orchestrator: a fixed rule handles common requests, the agent loop the rest.

Rules need no AI call (quick_route.py). Otherwise Gemini sees masked text and picks tools; the app
validates and runs them locally (loop.py). Only public SEC figures go back to Gemini, never asset
data, prices, news or charts. External tools wait for the user's confirmation.
"""

import os
import secrets
import sqlite3
import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from app.agent.loop import Loop
from app.agent.masking import mask_numbers
from app.agent.quick_route import route
from app.agent.run_log import add_run, count_gemini_calls_since
from app.config import Settings
from app.providers.gemini import GeminiClient, ToolCall
from app.services.stock_price import price_card

MAX_MESSAGE_CHARS = 500
HISTORY_SIZE = 3
DAILY_LIMIT_ENV = "FINIY_GEMINI_DAILY_LIMIT"
DEFAULT_DAILY_LIMIT = 100

# A company analysis always comes with the stock's latest known price, shown on screen only.
ANALYSIS_TOOLS = {
    "get_combined_analysis",
    "get_chart_analysis",
    "get_financial_report",
    "get_financials",
    "get_buy_score",
}

SYSTEM_INSTRUCTION = (
    "You are the assistant of Finiy, a local personal finance app for US stocks/ETFs and USD cash. "
    "Choose the tool(s) that answer the user's request. "
    "get_financial_report and get_financials return a company's annual SEC figures to you. Every "
    "other tool only shows its result on the user's screen; you never see it. "
    "For questions about a company's financials, start with get_financial_report. For amounts, and "
    "always for a question about why something changed, also call get_financials. Compare at most "
    "3 companies, and "
    "call every company you need in your first step. Stop calling tools once you can answer. "
    "When you answer from returned figures: write Korean, at most 4 sentences. Copy numbers with "
    "their units exactly as returned; do not round, convert or calculate new ones. Name the fiscal "
    "year of each number. Use only the returned figures, not outside knowledge. For a trend, say "
    "first whether it rose or fell. "
    "For a question about why something changed, use the changes under 전년 대비 증감 for the year "
    "asked about, or the latest year if none is named. Operating income is gross profit minus "
    "연구개발비 minus 그 밖의 영업비용 (all other operating costs; the figures do not show which "
    "ones); FCF is operating cash flow minus capex. State plainly which items moved the result "
    "most, with their changes. An item that pushed the other way is not a cause: set it apart with "
    "a word like 그럼에도. Then, only if part of the change is still unexplained, say which part. "
    "In 전년 대비 증감, + means rose and - means fell: write the direction as a word and drop the "
    "sign, as in 3.0억 달러 줄었습니다. If the user did not ask why, do not comment on causes. "
    "If a company has status no_data, you may call refresh_financials for it. Otherwise call "
    "refresh_prices, refresh_financials or refresh_news only for explicit refresh requests. "
    "Chat cannot change data: to change holdings, cash or weight limits, or to enter a price "
    "manually, call open_screen. For SEC tools use only companies named in the request. Never "
    "recommend buying or selling specific securities, but do not refuse such questions: when asked "
    "whether to buy or add to a stock, call get_combined_analysis, get_chart_analysis and "
    "get_financial_report for it in your first step. Then summarize only the returned annual "
    "figures and say that the decision is the user's. When asked whether to sell, keep, hold or "
    "trim a stock, or which holding to sell, call only review_sell: with the ticker if one is "
    "named, otherwise without it to check all holdings. When asked for a buy score or buy signal, "
    "call get_buy_score; you never see the score. If no tool fits, reply briefly in Korean "
    "(at most 3 sentences) without inventing numbers. Tokens like [금액], [수량], [비율], "
    "[숫자] are numbers the app hid for privacy."
)


class ChatLimitReached(RuntimeError):
    pass


def daily_limit() -> int:
    try:
        return max(0, int(os.environ.get(DAILY_LIMIT_ENV, DEFAULT_DAILY_LIMIT)))
    except ValueError:
        return DEFAULT_DAILY_LIMIT


def runs_db(cfg: Settings) -> Path:
    return cfg.data_dir / "agent_runs.sqlite3"


def used_today(cfg: Settings, now: datetime | None = None) -> int:
    now = (now or datetime.now(UTC)).astimezone(UTC)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return count_gemini_calls_since(runs_db(cfg), start)


def compose_input(history: deque, masked: str) -> str:
    lines = []
    if history:
        lines.append("Earlier requests (results not included):")
        for text, tools in history:
            lines.append(f"- {text} -> {', '.join(tools) or 'no tool'}")
    lines.append(f"Current request: {masked}")
    return "\n".join(lines)


def analysis_prices(cfg: Settings, log: list[dict], now: datetime) -> list[dict]:
    """Price cards for the stocks analysed. Built after the last model call, so never sent."""
    tickers = dict.fromkeys(
        entry["args"]["ticker"]
        for entry in log
        if entry["name"] in ANALYSIS_TOOLS and entry["status"] == "done"
    )
    return [price_card(cfg, ticker, now) for ticker in tickers]


def handle_message(
    cfg: Settings,
    message: str,
    *,
    client_factory: Callable[[], GeminiClient],
    history: deque,
    put_pending: Callable[[tuple[str, dict]], str],
    now: datetime | None = None,
) -> dict:
    """Process one chat message. Raises ValueError for bad input. Requests no rule handles also
    raise ChatLimitReached for the cap and GeminiNotConfigured if there is no key. Gemini/tool
    failures are returned in the result."""
    started = time.monotonic()
    now = (now or datetime.now(UTC)).astimezone(UTC)
    message = message.strip()
    if not message:
        raise ValueError("Message is empty")
    if len(message) > MAX_MESSAGE_CHARS:
        raise ValueError(f"Message is longer than {MAX_MESSAGE_CHARS} characters")

    masked, masked_count = mask_numbers(message)
    loop = Loop(cfg, put_pending)
    rule = route(message)
    if rule is not None:  # nothing is sent; works without a key and past the daily cap
        steps = [{"label": "정해진 요청으로 바로 처리 (AI 호출 없음)", "status": "done"}]
        out = loop.run_rule(ToolCall(*rule))
        sent_text, masked_count = None, 0
    else:
        limit = daily_limit()
        calls_left = limit - used_today(cfg, now)
        if calls_left <= 0:
            raise ChatLimitReached(f"Daily chat limit reached ({limit} Gemini calls)")
        client = client_factory()  # GeminiNotConfigured propagates before anything is sent
        steps = []
        if masked_count:
            steps.append({"label": f"숫자 {masked_count}개를 가리고 전송", "status": "done"})
        out = loop.run(
            client, SYSTEM_INSTRUCTION, compose_input(history, masked), masked, calls_left
        )
        sent_text = masked

    try:
        prices = analysis_prices(cfg, out.log, now)
    except (sqlite3.Error, ValueError) as failure:  # keep the answer without the price
        prices = []
        out.steps.append({"label": "주가 조회 실패", "status": "failed", "detail": str(failure)})

    if out.error is None:
        history.append((masked, out.chosen))
    if out.error:
        status = "failed"
    else:
        answered = out.results or out.pending or out.text or out.answer
        status = "answered" if answered else "no_action"
    run_id = secrets.token_urlsafe(12)
    add_run(
        runs_db(cfg),
        {
            "id": run_id,
            "at": now.isoformat(),
            "original_text": message,
            "sent_text": sent_text,
            "masked": masked_count,
            "model": out.model,
            "gemini_called": out.model_calls,
            "status": status,
            "tools": out.chosen,
            "error": out.error,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "stop_reason": out.stop_reason,
        },
        out.log,
    )
    return {
        "run_id": run_id,
        "sent_text": sent_text,
        "masked_count": masked_count,
        "model": out.model,
        "steps": steps + out.steps,
        "prices": prices,
        "results": out.results,
        "pending": out.pending,
        "text": out.text,
        "answer": out.answer,
        "stop_reason": out.stop_reason,
        "gemini_calls": out.model_calls,
        "error": out.error,
    }


def new_history() -> deque:
    return deque(maxlen=HISTORY_SIZE)
