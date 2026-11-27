import os

from fastapi import APIRouter, Depends

from app.api.deps import settings
from app.config import Settings
from app.providers.massive import API_KEY_ENV
from app.services.balance_store import load_balance

router = APIRouter(prefix="/api")


@router.get("/status")
def status(cfg: Settings = Depends(settings)) -> dict:
    """Local state only. The API key value is never returned, only whether it is set."""
    return {
        "version": "0.1.0",
        "demo": cfg.demo,
        "balance_db_exists": cfg.balance_db.exists(),
        "market_db_exists": cfg.market_db.exists(),
        "massive_key_configured": bool(os.environ.get(API_KEY_ENV, "").strip()),
    }


@router.get("/balance")
def get_balance(cfg: Settings = Depends(settings)) -> dict:
    balance = load_balance(cfg.balance_db)
    return {"balance": balance.model_dump(mode="json") if balance else None}
