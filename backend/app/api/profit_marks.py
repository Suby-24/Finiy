"""Record that a take-profit step was handled, or take that back (local only).

Written by the user's button press, never by the LLM. The balance, caps and orders are untouched.
Both routes return the review again so that the card shows the new state.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from app.api.deps import settings
from app.api.errors import ApiError
from app.config import Settings
from app.services.profit_marks import mark_step, unmark_step
from app.services.sell_review import review_sell

router = APIRouter(prefix="/api")


class Confirmed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: StrictBool

    @field_validator("confirm")
    @classmethod
    def require_true(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("Explicit confirmation is required")
        return value


class MarkRequest(Confirmed):
    ticker: str = Field(min_length=1, max_length=20)
    stage: int = Field(ge=1, strict=True)


def _review(cfg: Settings, ticker: str) -> dict:
    if cfg.demo:
        raise ApiError(403, "demo_mode", "Stock analysis is disabled in demo mode")
    try:
        review = review_sell(cfg, ticker)
    except ValueError as error:
        raise ApiError(422, "validation_error", str(error)) from None
    if review["status"] != "ok":
        raise ApiError(409, "not_held", f"{review['ticker']}: 보유하지 않은 종목입니다.")
    return review


@router.post("/profit-marks")
def mark(body: MarkRequest, cfg: Settings = Depends(settings)) -> dict:
    review = _review(cfg, body.ticker)
    # An old card must not record a step the holding is no longer at.
    if review["checks"]["profit"].get("stage") != body.stage:
        raise ApiError(409, "stale_step", "익절 단계가 바뀌었습니다. 다시 물어본 뒤 눌러 주세요.")
    mark_step(cfg.balance_db, review["ticker"], body.stage, confirm=True)
    return {"review": _review(cfg, body.ticker)}


@router.delete("/profit-marks/{ticker}/{stage}")
def unmark(ticker: str, stage: int, body: Confirmed, cfg: Settings = Depends(settings)) -> dict:
    review = _review(cfg, ticker)
    if not unmark_step(cfg.balance_db, review["ticker"], stage, confirm=body.confirm):
        raise ApiError(404, "mark_not_found", "취소할 처리 기록이 없습니다.")
    return {"review": _review(cfg, ticker)}
