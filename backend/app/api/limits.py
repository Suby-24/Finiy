from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.balance import CommitRequest
from app.api.deps import settings
from app.api.errors import ApiError
from app.config import Settings
from app.services.balance_store import initialize_balance_db
from app.services.limits_store import (
    MAX_LIMITS,
    limit_changes,
    load_limits,
    parse_limits,
    save_limits,
)

router = APIRouter(prefix="/api/limits")


def limits_json(cfg: Settings) -> dict:
    default, per_ticker = load_limits(cfg.balance_db).as_strings()
    return {"default_pct": default, "per_ticker": per_ticker}


class LimitsPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default_pct: str | None = Field(None, max_length=20)
    per_ticker: dict[str, str] = Field(default_factory=dict, max_length=MAX_LIMITS)


@router.get("")
def get_limits(cfg: Settings = Depends(settings)) -> dict:
    return {"limits": limits_json(cfg)}


@router.post("/preview")
def preview(body: LimitsPreviewRequest, request: Request, cfg: Settings = Depends(settings)):
    try:
        new = parse_limits(body.default_pct, body.per_ticker)
    except ValueError as error:
        raise ApiError(422, "validation_error", str(error)) from None
    current = load_limits(cfg.balance_db)
    changes = limit_changes(current, new)
    preview_id = request.app.state.previews.put("limits", (current, new)) if changes else None
    default, per_ticker = new.as_strings()
    return {
        "preview_id": preview_id,
        "limits": {"default_pct": default, "per_ticker": per_ticker},
        "changes": [
            {
                "scope": c["scope"],
                "old": str(c["old"]) if c["old"] is not None else None,
                "new": str(c["new"]) if c["new"] is not None else None,
            }
            for c in changes
        ],
    }


@router.post("/commit")
def commit(body: CommitRequest, request: Request, cfg: Settings = Depends(settings)):
    base, new = request.app.state.previews.take("limits", body.preview_id)
    if load_limits(cfg.balance_db) != base:
        raise ApiError(409, "stale_preview", "Limits changed since the preview; preview again")
    initialize_balance_db(cfg.balance_db)
    save_limits(cfg.balance_db, new, confirm=True)
    return {"limits": limits_json(cfg)}
