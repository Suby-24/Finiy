"""6a screen API: weight adjustment plan, target weights and recommended caps (no network)."""

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.balance import CommitRequest
from app.api.deps import settings
from app.api.errors import ApiError
from app.config import Settings
from app.services.balance_store import initialize_balance_db
from app.services.daily_bars import load_bars
from app.services.limits_store import load_limits
from app.services.overview import held_tickers
from app.services.portfolio_report import build_portfolio_report
from app.services.rebalance import empty_plan, plan_rebalance
from app.services.recommended_limits import recommend_limit
from app.services.targets_store import (
    MAX_TARGETS,
    load_targets,
    parse_targets,
    save_targets,
    target_changes,
)

router = APIRouter(prefix="/api")


def _targets_json(targets: dict) -> dict[str, str]:
    return {t: str(v) for t, v in targets.items()}


@router.get("/rebalance")
def rebalance(cfg: Settings = Depends(settings)) -> dict:
    limits = load_limits(cfg.balance_db)
    default, per_ticker = limits.as_strings()
    report = build_portfolio_report(
        cfg.balance_db, cfg.market_db, weight_limits=per_ticker, default_limit=default
    )
    if report.status != "complete" or report.valuation is None:
        plan = empty_plan(report.status if report.status == "no_balance" else "incomplete")
        return {"plan": plan.model_dump(mode="json"), "missing_prices": report.missing_prices}
    plan = plan_rebalance(
        report.valuation, limits.default_pct, limits.per_ticker, load_targets(cfg.balance_db)
    )
    return {"plan": plan.model_dump(mode="json"), "missing_prices": []}


class TargetsPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    per_ticker: dict[str, str] = Field(default_factory=dict, max_length=MAX_TARGETS)


@router.get("/targets")
def get_targets(cfg: Settings = Depends(settings)) -> dict:
    return {"targets": _targets_json(load_targets(cfg.balance_db))}


@router.post("/targets/preview")
def preview_targets(
    body: TargetsPreviewRequest, request: Request, cfg: Settings = Depends(settings)
) -> dict:
    try:
        new = parse_targets(
            body.per_ticker, held_tickers(cfg.balance_db), load_limits(cfg.balance_db)
        )
    except ValueError as error:
        raise ApiError(422, "validation_error", str(error)) from None
    current = load_targets(cfg.balance_db)
    changes = target_changes(current, new)
    preview_id = request.app.state.previews.put("targets", (current, new)) if changes else None
    return {
        "preview_id": preview_id,
        "targets": _targets_json(new),
        "changes": [
            {
                "scope": c["scope"],
                "old": None if c["old"] is None else str(c["old"]),
                "new": None if c["new"] is None else str(c["new"]),
            }
            for c in changes
        ],
    }


@router.post("/targets/commit")
def commit_targets(body: CommitRequest, request: Request, cfg: Settings = Depends(settings)):
    base, new = request.app.state.previews.take("targets", body.preview_id)
    if load_targets(cfg.balance_db) != base:
        raise ApiError(409, "stale_preview", "Targets changed since the preview; preview again")
    # Caps may have changed since the preview: check again before saving.
    try:
        parse_targets(
            {t: str(v) for t, v in new.items()},
            held_tickers(cfg.balance_db),
            load_limits(cfg.balance_db),
        )
    except ValueError as error:
        raise ApiError(409, "stale_preview", f"{error}; preview again") from None
    initialize_balance_db(cfg.balance_db)
    return {"targets": _targets_json(save_targets(cfg.balance_db, new, confirm=True))}


@router.get("/limits/recommended")
def recommended_limits(cfg: Settings = Depends(settings)) -> dict:
    items = [
        recommend_limit(t, load_bars(cfg.market_db, t)).model_dump(mode="json")
        for t in held_tickers(cfg.balance_db)
    ]
    return {"recommended": items}
