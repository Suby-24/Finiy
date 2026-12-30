"""Chat orchestrator: a fixed rule or Gemini picks tools; the app validates and runs them locally.

Common requests are matched by rules without any call (quick_route.py). For the rest Gemini sees
masked text and never receives asset data or tool results (user decision for the free tier). One
Gemini call per message plus at most one on the fallback model, at most MAX_TOOL_CALLS tools,
external tools wait for the user's confirmation. See docs/done/chat-reliability-draft.md.
"""

import os
import secrets
import time
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from app.agent.masking import mask_numbers
from app.agent.quick_route import route
from app.agent.run_log import add_run, count_gemini_calls_since
from app.config import Settings
from app.providers.gemini import (
    Choice,
    GeminiClient,
    GeminiError,
    GeminiRateLimited,
    GeminiUnavailable,
    ToolCall,
)
from app.tools.registry import ToolArgsError, declarations, get_tool, validate_args

MAX_MESSAGE_CHARS = 500
MAX_TOOL_CALLS = 3
HISTORY_SIZE = 3
DAILY_LIMIT_ENV = "FINIY_GEMINI_DAILY_LIMIT"
DEFAULT_DAILY_LIMIT = 100

SYSTEM_INSTRUCTION = (
    "You route requests for Finiy, a local personal finance app for US stocks/ETFs and USD cash. "
    "Choose the tool(s) that answer the user's request. You never see the user's data or tool "
    "results; the app shows them. Call at most 3 tools. Chat cannot change data: to change "
    "holdings, cash or weight limits, or to enter a price manually, call open_screen. Call "
    "refresh_prices, refresh_financials or refresh_news only for explicit refresh requests. "
    "For SEC tools require a single ticker specified in the request. Never "
    "recommend buying or selling specific securities. If no tool fits, reply briefly in Korean "
    "(at most 3 sentences) without inventing numbers. Tokens like [금액], [수량], [비율], "
    "[숫자] are numbers the app hid for privacy."
)

EXTERNAL_LABEL = {
    "refresh_financials": "재무 갱신 (SEC에 기업 식별자와 설정된 연락처 전송)",
    "refresh_prices": "가격 갱신 (외부 연결: Massive, 티커만 전송)",
    "refresh_news": "뉴스 갱신 (외부 연결: Massive, 티커·기간만 전송)",
}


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


def _choose(
    client: GeminiClient, text: str, calls_left: int
) -> tuple[Choice, str, int, list[dict], str | None]:
    """Ask the model, then the fallback model once if the failure looks temporary.

    Returns (choice, last model, number of calls, steps, error for the user).
    """
    steps: list[dict] = []
    calls = 0
    note = ""
    while True:
        calls += 1
        try:
            choice = client.choose(SYSTEM_INSTRUCTION, text, declarations())
        except GeminiError as failure:
            steps.append(
                {
                    "label": f"요청 해석 ({client.model}{note})",
                    "status": "failed",
                    "detail": str(failure),
                }
            )
            temporary = isinstance(failure, GeminiUnavailable | GeminiRateLimited)
            other = client.fallback() if temporary and calls < calls_left else None
            if other is not None:
                client, note = other, ", 대체 모델"
                continue
            if isinstance(failure, GeminiRateLimited):
                error = "Gemini 무료 한도에 도달했습니다. 잠시 후 다시 시도하세요."
            elif temporary:
                error = f"지금 AI 모델이 응답하지 않습니다. ({failure})"
            else:
                error = f"Gemini 호출 실패: {failure}"
            return Choice(calls=[], text=None), client.model, calls, steps, error
        steps.append({"label": f"요청 해석 ({client.model}{note})", "status": "done"})
        return choice, client.model, calls, steps, None


def _run_calls(
    cfg: Settings, calls: list[ToolCall], put_pending: Callable[[tuple[str, dict]], str]
) -> tuple[list[str], list[dict], list[dict], list[dict]]:
    """Validate and run proposed tools: (chosen names, steps, results, pending actions)."""
    chosen: list[str] = []
    steps: list[dict] = []
    results: list[dict] = []
    pending: list[dict] = []
    if len(calls) > MAX_TOOL_CALLS:
        steps.append(
            {
                "label": f"도구 호출 {len(calls) - MAX_TOOL_CALLS}개는 한도 초과로 무시",
                "status": "skipped",
            }
        )
        calls = calls[:MAX_TOOL_CALLS]
    for call in calls:
        spec = get_tool(call.name)
        if spec is None:
            steps.append({"label": f"알 수 없는 도구 거부: {call.name[:40]}", "status": "rejected"})
            continue
        try:
            args = validate_args(spec, call.arguments)
        except ToolArgsError as failure:
            steps.append(
                {"label": f"{spec.name} 인자 오류", "status": "rejected", "detail": str(failure)}
            )
            continue
        chosen.append(spec.name)
        if spec.permission == "external":
            action_id = put_pending((spec.name, args.model_dump()))
            pending.append(
                {
                    "action_id": action_id,
                    "tool": spec.name,
                    "args": args.model_dump(),
                    "label": EXTERNAL_LABEL[spec.name]
                    + (" · " + args.ticker if spec.name == "refresh_financials" else ""),
                }
            )
            steps.append({"label": f"{spec.name}: 사용자 확인 대기", "status": "pending"})
            continue
        try:
            result = spec.run(cfg, args)
        except Exception as failure:  # report the tool failure; never crash the chat
            steps.append(
                {
                    "label": f"{spec.name} 실행 실패",
                    "status": "failed",
                    "detail": f"{type(failure).__name__}: {failure}",
                }
            )
            continue
        results.append({"tool": spec.name, **result})
        steps.append({"label": f"{spec.name} 실행 (로컬)", "status": "done"})
    return chosen, steps, results, pending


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
    steps: list[dict] = []
    rule = route(message)
    if rule is not None:  # nothing is sent; works without a key and past the daily cap
        choice, model, gemini_calls, error = Choice([ToolCall(*rule)], None), None, 0, None
        steps.append({"label": "정해진 요청으로 바로 처리 (AI 호출 없음)", "status": "done"})
        sent_text, masked_count = None, 0
    else:
        limit = daily_limit()
        calls_left = limit - used_today(cfg, now)
        if calls_left <= 0:
            raise ChatLimitReached(f"Daily chat limit reached ({limit} Gemini calls)")
        client = client_factory()  # GeminiNotConfigured propagates before anything is sent
        if masked_count:
            steps.append({"label": f"숫자 {masked_count}개를 가리고 전송", "status": "done"})
        choice, model, gemini_calls, tried, error = _choose(
            client, compose_input(history, masked), calls_left
        )
        steps += tried
        sent_text = masked

    chosen, ran, results, pending = _run_calls(cfg, choice.calls, put_pending)
    steps += ran
    text = choice.text if choice.text and not results and not pending else None
    if error is None:
        history.append((masked, chosen))
    status = "failed" if error else ("answered" if results or pending or text else "no_action")
    run_id = secrets.token_urlsafe(12)
    add_run(
        runs_db(cfg),
        {
            "id": run_id,
            "at": now.isoformat(),
            "original_text": message,
            "sent_text": sent_text,
            "masked": masked_count,
            "model": model,
            "gemini_called": gemini_calls,
            "status": status,
            "tools": chosen,
            "error": error,
            "duration_ms": int((time.monotonic() - started) * 1000),
        },
    )
    return {
        "run_id": run_id,
        "sent_text": sent_text,
        "masked_count": masked_count,
        "model": model,
        "steps": steps,
        "results": results,
        "pending": pending,
        "text": text,
        "error": error,
    }


def new_history() -> deque:
    return deque(maxlen=HISTORY_SIZE)
