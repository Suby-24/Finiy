"""Agent loop: the model picks tools, the app runs them, and public results go back to the model.

Design: docs/agent-loop-context-draft.md. Only tools with a digest return data to the model; the
others show a card and return a fixed note, so nothing about the user's assets, prices or news is
sent. The code, not the model, decides when to stop.
"""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from app.agent.answer_check import unsupported_numbers
from app.agent.digest import MAX_YEARS
from app.config import Settings
from app.providers.gemini import (
    Choice,
    GeminiClient,
    GeminiError,
    GeminiRateLimited,
    GeminiUnavailable,
    ToolCall,
    function_result,
    user_input,
)
from app.tools.registry import ToolArgsError, declarations, get_tool, validate_args

MAX_MODEL_CALLS = 4  # per request, a fallback call included
MAX_TOOL_CALLS = 6
MAX_COMPANIES = 3
MAX_SECONDS = 60.0
MIN_CALL_SECONDS = 1.0  # with less time left, another call is pointless

EXTERNAL_LABEL = {
    "refresh_financials": "재무 갱신 (SEC에 기업 식별자와 설정된 연락처 전송)",
    "refresh_prices": "가격 갱신 (외부 연결: Massive, 티커만 전송)",
    "refresh_news": "뉴스 갱신 (외부 연결: Massive, 티커·기간만 전송)",
}

# Fixed replies to the model. They must not depend on the user's data.
SHOWN = {"status": "shown_on_screen"}
WAITING = {"status": "waiting_for_user"}
REPEATED = {"status": "already_returned"}
FAILED = {"status": "failed"}


def _error(reason: str) -> dict:
    return {"status": "error", "reason": reason}


@dataclass
class LoopResult:
    """Everything one request produced. `steps` is for the screen, `log` for the run log.

    Both carry `sent`: text that really left for Gemini with a call, not text prepared for it.
    """

    chosen: list[str] = field(default_factory=list)
    steps: list[dict] = field(default_factory=list)
    results: list[dict] = field(default_factory=list)
    pending: list[dict] = field(default_factory=list)
    log: list[dict] = field(default_factory=list)
    text: str | None = None  # a general reply; no tool returned data to the model
    answer: dict | None = None  # a checked reply based on returned data
    error: str | None = None
    model: str | None = None
    model_calls: int = 0
    stop_reason: str = "done"


@dataclass
class _Turn:
    """How the tool calls of one model step ended."""

    replies: list[dict] = field(default_factory=list)
    returned_data: bool = False
    had_error: bool = False
    new_work: bool = False
    over_limit: bool = False
    opened_screen: bool = False


class Loop:
    def __init__(
        self,
        cfg: Settings,
        put_pending: Callable[[tuple[str, dict]], str],
        clock: Callable[[], float] = time.monotonic,
    ):
        self.cfg, self.put_pending, self.clock = cfg, put_pending, clock
        self.out = LoopResult()
        self._ran: set[str] = set()
        self._tickers: set[str] = set()  # fixed by the first step that names a valid one
        self._tickers_fixed = False
        self._companies: set[str] = set()  # those looked up in SEC data
        self._sent: list[str] = []  # digests, for the answer check
        # Text waiting for the next model call, with the log entry and screen step it belongs to.
        self._unsent: list[tuple[str, dict, dict]] = []

    # Tools

    def run_rule(self, call: ToolCall) -> LoopResult:
        """One tool picked by a fixed rule; no model involved."""
        self._run_calls([call])
        self.out.stop_reason = "rule"
        return self.out

    def _run_calls(self, calls: list[ToolCall]) -> _Turn:
        turn = _Turn()
        named: set[str] = set()
        for call in calls:
            started = self.clock()
            reply, status, args = self._run_call(call, turn, named)
            turn.replies.append(function_result(call, reply))
            entry = {
                "kind": "tool",
                "name": call.name[:40],
                "args": args,
                "status": status,
                "duration_ms": int((self.clock() - started) * 1000),
            }
            self.out.log.append(entry)
            # _run_call added exactly one screen step. The reply leaves only with the next call.
            text = json.dumps(reply, ensure_ascii=False)
            self._unsent.append((text, entry, self.out.steps[-1]))
        if named:
            self._tickers_fixed = True
        return turn

    def _reject(self, turn: _Turn, label: str, reason: str, detail: str | None = None) -> dict:
        turn.had_error = True
        self.out.steps.append(
            {"label": label, "status": "rejected"} | ({"detail": detail} if detail else {})
        )
        return _error(reason)

    def _run_call(self, call: ToolCall, turn: _Turn, named: set[str]) -> tuple[dict, str, dict]:
        """Validate and run one proposed tool: (reply for the model, status, arguments)."""
        out = self.out
        spec = get_tool(call.name)
        if spec is None:
            label = f"알 수 없는 도구 거부: {call.name[:40]}"
            return self._reject(turn, label, "unknown tool"), "rejected", {}
        try:
            args = validate_args(spec, call.arguments)
        except ToolArgsError as failure:
            label = f"{spec.name} 인자 오류"
            reply = self._reject(turn, label, "invalid arguments", str(failure))
            return reply, "rejected", {}
        given = args.model_dump()

        key = json.dumps([spec.name, given], sort_keys=True)
        if key in self._ran:
            out.steps.append({"label": f"{spec.name}: 이미 조회함", "status": "skipped"})
            return REPEATED, "skipped", given
        if len(self._ran) >= MAX_TOOL_CALLS:
            turn.over_limit = True
            out.steps.append({"label": f"{spec.name}: 도구 한도 초과로 무시", "status": "skipped"})
            return _error("tool limit reached"), "skipped", given

        tickers = {t for t in [given.get("ticker"), *given.get("tickers", [])] if t}
        if self._tickers_fixed and tickers - self._tickers:
            # Data read in an earlier step must not widen what is looked up.
            label = f"{spec.name}: 이번 요청의 조회 대상이 아닌 종목 거부"
            reply = self._reject(turn, label, "ticker not allowed in this request")
            return reply, "rejected", given
        if spec.digest or spec.name == "refresh_financials":
            if len(self._companies | tickers) > MAX_COMPANIES:
                label = f"{spec.name}: 회사 {MAX_COMPANIES}개 한도 초과로 거부"
                return self._reject(turn, label, "company limit reached"), "rejected", given
            self._companies |= tickers
        self._tickers |= tickers
        named |= tickers
        self._ran.add(key)
        turn.new_work = True
        out.chosen.append(spec.name)

        if spec.permission == "external":
            action_id = self.put_pending((spec.name, given))
            suffix = " · " + args.ticker if spec.name == "refresh_financials" else ""
            out.pending.append(
                {
                    "action_id": action_id,
                    "tool": spec.name,
                    "args": given,
                    "label": EXTERNAL_LABEL[spec.name] + suffix,
                }
            )
            out.steps.append({"label": f"{spec.name}: 사용자 확인 대기", "status": "pending"})
            return WAITING, "pending", given
        try:
            result = spec.run(self.cfg, args)
            reply = spec.digest(args.ticker, result["data"]) if spec.digest else SHOWN
        except Exception as failure:  # report the tool failure; never crash the chat
            detail = f"{type(failure).__name__}: {failure}"
            out.steps.append(
                {"label": f"{spec.name} 실행 실패", "status": "failed", "detail": detail}
            )
            if spec.digest is None:
                return SHOWN, "failed", given
            turn.returned_data = True
            return FAILED, "failed", given
        out.results.append({"tool": spec.name, **result})
        out.steps.append({"label": f"{spec.name} 실행 (로컬)", "status": "done"})
        turn.opened_screen |= spec.name == "open_screen"
        if spec.digest:
            turn.returned_data = True
            self._sent.append(json.dumps(reply, ensure_ascii=False))
        return reply, "done", given

    # Model

    def run(
        self,
        client: GeminiClient,
        system: str,
        text: str,
        question: str,
        calls_allowed: int,
    ) -> LoopResult:
        """`text` is the masked input for the model, `question` the masked current request,
        `calls_allowed` what is left of the daily limit."""
        out = self.out
        out.model = client.model
        deadline = self.clock() + MAX_SECONDS
        limit = min(MAX_MODEL_CALLS, calls_allowed)
        conversation = [user_input(text)]
        data_returned = final = False
        while True:
            if out.model_calls >= limit:
                out.stop_reason = "call_limit" if limit == MAX_MODEL_CALLS else "daily_limit"
                return out
            if deadline - self.clock() < MIN_CALL_SECONDS:
                out.stop_reason = "time_limit"
                return out
            choice, client, last = self._ask(client, system, conversation, final, limit, deadline)
            if choice is None:
                out.stop_reason = "model_error"
                return out
            if last or not choice.calls:
                self._finish(choice.text, data_returned, question)
                return out

            turn = self._run_calls(choice.calls)
            data_returned |= turn.returned_data
            if out.pending:
                out.stop_reason = "waiting_for_user"
                return out
            if turn.opened_screen:
                return out
            # Cards alone answer the request. After data was returned, the model still has to.
            if not (data_returned or turn.had_error):
                return out
            final = turn.over_limit or not (turn.new_work or turn.had_error)
            conversation += choice.steps + turn.replies

    def _ask(
        self,
        client: GeminiClient,
        system: str,
        conversation: list[dict],
        final: bool,
        limit: int,
        deadline: float,
    ) -> tuple[Choice | None, GeminiClient, bool]:
        """One model step, retried on the fallback model if the failure looks temporary.

        Returns (choice, client to keep using, whether only an answer was allowed).
        """
        out = self.out
        while True:
            out.model_calls += 1
            out.model = client.model
            # The first step may use tools even when it is also the last call allowed.
            last = final or (len(conversation) > 1 and out.model_calls == limit)
            started = self.clock()
            entry = {"kind": "model", "name": client.model, "status": "done"}
            out.log.append(entry)
            label = f"{'결과 확인' if len(conversation) > 1 else '요청 해석'} ({client.model})"
            step = {"label": label, "status": "done"}
            out.steps.append(step)
            if len(conversation) == 1:
                self._unsent = [(conversation[0]["content"][0]["text"], entry, step)]
            for text, *places in self._unsent:
                for place in places:
                    place["sent"] = text
            self._unsent = []
            try:
                choice = client.choose(
                    system, conversation, declarations(), final=last, timeout=deadline - started
                )
            except GeminiError as failure:
                entry |= {"status": "failed", "reply": str(failure)}
                step |= {"status": "failed", "detail": str(failure)}
                temporary = isinstance(failure, GeminiUnavailable | GeminiRateLimited)
                left = out.model_calls < limit and deadline - self.clock() >= MIN_CALL_SECONDS
                other = client.fallback() if temporary and left else None
                if other is not None:  # it has no fallback of its own, so this happens once
                    client = other
                    continue
                if isinstance(failure, GeminiRateLimited):
                    out.error = "Gemini 무료 한도에 도달했습니다. 잠시 후 다시 시도하세요."
                elif temporary:
                    out.error = f"지금 AI 모델이 응답하지 않습니다. ({failure})"
                else:
                    out.error = f"Gemini 호출 실패: {failure}"
                return None, client, last
            finally:
                entry["duration_ms"] = int((self.clock() - started) * 1000)
            entry["reply"] = choice.text
            return choice, client, last

    def _finish(self, text: str | None, data_returned: bool, question: str) -> None:
        out = self.out
        if not text:
            out.stop_reason = "no_answer" if data_returned else "done"
            return
        if not data_returned:
            # Without data the reply is general, so cards are enough when there are any.
            out.text = None if out.results else text
            return
        digests = [json.loads(sent) for sent in self._sent]
        found = [d for d in digests if d["status"] == "ok"]
        years = min(MAX_YEARS, max((len(d["years"]) for d in found), default=0))
        unsupported = unsupported_numbers(text, self._sent, question, years)
        latest = {(d["ticker"], d["years"][0]["결산일"]) for d in found if d["years"]}
        out.answer = {
            "status": "hidden" if unsupported else "ok",
            "text": None if unsupported else text,
            "sources": [{"ticker": t, "period_end": end} for t, end in sorted(latest)],
        }
        if unsupported:
            out.stop_reason = "answer_hidden"
            out.steps.append(
                {
                    "label": "자료에 없는 숫자가 있어 AI 답변을 숨김",
                    "status": "rejected",
                    "detail": ", ".join(unsupported[:5]),
                }
            )
        else:
            out.steps.append({"label": "답변의 숫자와 단위 확인", "status": "done"})
