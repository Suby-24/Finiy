from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from app.api.deps import settings
from app.api.errors import ApiError
from app.config import Settings
from app.services.balance_store import initialize_balance_db
from app.services.csv_import import (
    MAX_CSV_BYTES,
    StalePreviewError,
    apply_csv_import,
    preview_csv_import,
    preview_manual_balance,
)

router = APIRouter(prefix="/api/balance")


class CsvPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    csv_text: str = Field(max_length=MAX_CSV_BYTES)
    cash: str
    balance_date: str


class ManualRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = ""
    quantity: str = ""
    average_cost: str = ""


class ManualPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cash: str
    balance_date: str
    holdings: list[ManualRow] = Field(max_length=100)


class CommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_id: str = Field(min_length=1, max_length=64)
    # Must be the JSON boolean true (not 1 or "true"), set by the UI only after the user
    # ticks the confirmation. Literal[True] alone would accept 1 because 1 == True.
    confirm: StrictBool

    @field_validator("confirm")
    @classmethod
    def must_be_true(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("Confirmation must be true")
        return value


def _respond(request: Request, preview) -> dict:
    body = {"preview": preview.model_dump(mode="json"), "preview_id": None}
    if preview.ok:
        body["preview_id"] = request.app.state.previews.put("balance", preview)
    return body


@router.post("/preview/csv")
def preview_csv(body: CsvPreviewRequest, request: Request, cfg: Settings = Depends(settings)):
    preview = preview_csv_import(
        body.csv_text, cash=body.cash, balance_date=body.balance_date, db_path=cfg.balance_db
    )
    return _respond(request, preview)


@router.post("/preview/manual")
def preview_manual(body: ManualPreviewRequest, request: Request, cfg: Settings = Depends(settings)):
    preview = preview_manual_balance(
        [row.model_dump() for row in body.holdings],
        cash=body.cash,
        balance_date=body.balance_date,
        db_path=cfg.balance_db,
    )
    return _respond(request, preview)


@router.post("/commit")
def commit(body: CommitRequest, request: Request, cfg: Settings = Depends(settings)):
    preview = request.app.state.previews.take("balance", body.preview_id)
    initialize_balance_db(cfg.balance_db)
    try:
        stored = apply_csv_import(cfg.balance_db, preview, confirm=True)
    except StalePreviewError as error:
        raise ApiError(409, "stale_preview", str(error)) from None
    return {"balance": stored.model_dump(mode="json")}
