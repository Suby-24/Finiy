import os

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

import app.tools  # noqa: F401  (registers chat tools)
from app.agent.orchestrator import (
    MAX_MESSAGE_CHARS,
    ChatLimitReached,
    daily_limit,
    handle_message,
    runs_db,
    used_today,
)
from app.agent.quick_route import QUICK_REQUESTS
from app.agent.run_log import list_runs
from app.api.deps import settings
from app.api.errors import ApiError
from app.api.financials import start_financial
from app.api.refresh import start_news_refresh, start_price_refresh
from app.config import Settings
from app.providers.gemini import API_KEY_ENV, DEFAULT_MODEL, MODEL_ENV, GeminiNotConfigured

router = APIRouter(prefix="/api/chat")


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(max_length=MAX_MESSAGE_CHARS * 2)


class ConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action_id: str = Field(min_length=1, max_length=64)
    confirm: StrictBool

    @field_validator("confirm")
    @classmethod
    def must_be_true(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("Confirmation must be true")
        return value


@router.get("/status")
def chat_status(cfg: Settings = Depends(settings)) -> dict:
    """Never returns the key, only whether it is set."""
    return {
        "configured": bool(os.environ.get(API_KEY_ENV, "").strip()),
        "model": os.environ.get(MODEL_ENV, "").strip() or DEFAULT_MODEL,
        "daily_limit": daily_limit(),
        "used_today": used_today(cfg),
        "max_chars": MAX_MESSAGE_CHARS,
        "quick_requests": list(QUICK_REQUESTS),  # work without Gemini
    }


@router.post("")
def chat(body: ChatRequest, request: Request, cfg: Settings = Depends(settings)) -> dict:
    state = request.app.state
    try:
        return handle_message(
            cfg,
            body.message,
            client_factory=state.gemini_factory,
            history=state.chat_history,
            put_pending=lambda payload: state.previews.put("chat_action", payload),
        )
    except GeminiNotConfigured as error:
        raise ApiError(400, "gemini_not_configured", str(error)) from None
    except ChatLimitReached as error:
        raise ApiError(429, "daily_limit", str(error)) from None
    except ValueError as error:
        raise ApiError(422, "validation_error", str(error)) from None


@router.post("/confirm")
def confirm(body: ConfirmRequest, request: Request, cfg: Settings = Depends(settings)) -> dict:
    """Run an external tool the user approved in the chat. Uses the regular refresh jobs."""
    tool, args = request.app.state.previews.take("chat_action", body.action_id)
    if tool == "refresh_prices":
        job = start_price_refresh(request.app, cfg, args.get("tickers") or None)
    elif tool == "refresh_financials":
        job = start_financial(request.app, cfg, args["ticker"])
    elif tool == "refresh_news":
        job = start_news_refresh(request.app, cfg, int(args.get("days", 7)), True)
    else:  # pragma: no cover - only external tools are stored as pending
        raise ApiError(400, "unknown_action", "Unknown action")
    return {"job": job}


@router.get("/runs")
def runs(limit: int = Query(20, ge=1, le=100), cfg: Settings = Depends(settings)) -> dict:
    return {"runs": list_runs(runs_db(cfg), limit)}
