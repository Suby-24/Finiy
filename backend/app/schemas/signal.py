"""Buy/sell rule scores from daily bars (docs/signal-score-draft.md).

These are results of rules the user defined, not investment advice. All trades are manual.
"""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SignalVariable = Literal["A1", "A3", "B1", "B2", "C1"]
BuyVerdict = Literal["buy_candidate", "watch", "none"]
SellVerdict = Literal["sell_review", "none"]


class VariableScore(BaseModel):
    """One buy-score variable.

    raw units: A1 position in the 52-week range (%), A3 deviation from SMA200 (%),
    B1 12-month return minus SPY's (%p), B2 20-day / 252-day average volume (ratio),
    C1 distance down to the nearest swing support (%).
    `score` is None only when the variable cannot be computed (`reason` says why).
    C1 with no support below scores 0 with reason "no_support".
    """

    key: SignalVariable
    raw: Decimal | None
    score: Decimal | None
    weight: int
    reason: str | None = None


class SignalScore(BaseModel):
    ticker: str
    as_of: date
    close: Decimal
    variables: list[VariableScore]
    buy_score: Decimal | None  # None when any variable cannot be computed
    buy_verdict: BuyVerdict | None
    new_low: bool | None  # E1: 52-week low set within the last 20 bars
    sell_score: Decimal | None  # mean of (100 - A1 score) and (100 - A3 score)
    sell_verdict: SellVerdict | None
    support_price: Decimal | None  # the swing support used for C1
    benchmark_as_of: date | None  # last SPY bar used for B1
    warnings: list[str]


MAX_BACKTEST_TICKERS = 30
MAX_WEIGHT_SETS = 4
Horizon = Literal["4w", "13w"]
Bucket = Literal["high", "mid", "low"]  # 70+, 50-70, under 50


class SignalWeights(BaseModel):
    """Buy-score weights: whole numbers 0-100 that add up to 100."""

    model_config = ConfigDict(extra="forbid")

    A1: int = Field(ge=0, le=100)
    A3: int = Field(ge=0, le=100)
    B1: int = Field(ge=0, le=100)
    B2: int = Field(ge=0, le=100)
    C1: int = Field(ge=0, le=100)

    @model_validator(mode="after")
    def _total_100(self) -> "SignalWeights":
        if self.A1 + self.A3 + self.B1 + self.B2 + self.C1 != 100:
            raise ValueError("Weights must add up to 100")
        return self

    def as_dict(self) -> dict[SignalVariable, int]:
        return {"A1": self.A1, "A3": self.A3, "B1": self.B1, "B2": self.B2, "C1": self.C1}


class BucketStats(BaseModel):
    """Excess return over SPY (%p) for samples in one score bucket and horizon."""

    samples: int
    tickers: int
    mean: Decimal | None
    median: Decimal | None
    positive_pct: Decimal | None  # share of samples with excess > 0, percent
    few_samples: bool  # fewer than 30 samples


class WeightSetResult(BaseModel):
    weights: SignalWeights
    stats: dict[Horizon, dict[Bucket, BucketStats]]


class BacktestResult(BaseModel):
    tickers: list[str]
    missing: list[str]  # no stored bars
    scored_samples: int  # weekly samples with every variable computable
    skipped_samples: int  # weekly samples dropped because a variable was not computable
    sample_from: date | None
    sample_to: date | None
    results: list[WeightSetResult]
