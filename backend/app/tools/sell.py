"""Sell review for chat: the user's own rules applied to one holding or to all of them.

Shown on screen only: the tool has no digest, so the opinion, profit, weight and share counts
never reach Gemini. Local data only, no network.
"""

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import Settings
from app.services.sell_review import review_sell
from app.services.tickers import normalize_ticker
from app.tools.registry import ToolSpec, register


class SellReviewArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = Field(
        "",
        description="US ticker of the stock asked about; if a follow-up names none, the one in "
        "the latest earlier request. Empty means all holdings",
    )

    @field_validator("ticker")
    @classmethod
    def normalize(cls, value: str) -> str:
        return normalize_ticker(value) if value.strip() else ""


def _review(cfg: Settings, args: SellReviewArgs) -> dict:
    return {"kind": "sell_review", "data": review_sell(cfg, args.ticker)}


register(
    ToolSpec(
        "review_sell",
        "Check the user's own sell rules for one holding, or for all holdings. Use for questions "
        "about whether to sell, keep, hold or trim, and about which holding to sell.",
        SellReviewArgs,
        "read",
        _review,
    )
)
