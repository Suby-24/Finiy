"""Buy/sell rule scores from daily bars (docs/done/signal-score-draft.md).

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


class SupportBreak(BaseModel):
    """A close below the nearest swing support seen the day before.

    Rules: docs/done/support-break-draft.md.
    """

    break_date: date
    support: Decimal  # nearest swing support below the previous close, from the 252 bars before
    close: Decimal  # the close that fell below it
    below_pct: Decimal  # (close / support - 1) * 100, 2 places, negative


SellPriceKey = Literal["review", "resistance", "year_high", "support"]


class SellPriceLevel(BaseModel):
    """One sell-side price reference (docs/done/sell-price-draft.md).

    `price` None means none found.
    """

    key: SellPriceKey
    price: Decimal | None
    distance_pct: Decimal | None  # (price / close - 1) * 100
    vs_cost_pct: Decimal | None  # (price / average cost - 1) * 100; None without a cost
    reached: bool | None = None  # review only: the sell score is already 70+ today
    basis: str | None = None  # support only: "year_low" when no swing support is below


class SellPrices(BaseModel):
    ticker: str
    as_of: date
    close: Decimal
    average_cost: Decimal | None
    levels: list[SellPriceLevel]  # empty when `reason` is set
    # The main sell reference: "resistance" when the review price is more than 50% above
    # the close and a resistance exists (user decision 2026-12-13), else "review".
    primary: SellPriceKey | None = None
    reason: str | None = None  # short_history | flat_range


MAX_BACKTEST_TICKERS = 30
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
    # In-sample interval; runs saved before 2026-12-07 have none.
    spread: dict[Horizon, "SpreadInterval"] | None = None


class BacktestResult(BaseModel):
    tickers: list[str]
    missing: list[str]  # no stored bars
    scored_samples: int  # weekly samples with every variable computable
    skipped_samples: int  # weekly samples dropped because a variable was not computable
    sample_from: date | None
    sample_to: date | None
    results: list[WeightSetResult]


# Validation (docs/done/backtest-validation-draft.md)
IntervalVerdict = Literal["positive", "negative", "unclear", "few_samples", "not_computable"]
SplitMethod = Literal["tickers", "time"]


# ticker: runs saved before 2026-12-13 (ticker bootstrap only). ticker_only: fewer than 8
# half-years, time not checked. ticker_and_time: wider of the ticker and half-year intervals.
IntervalMethod = Literal["ticker", "ticker_only", "ticker_and_time"]


class SpreadInterval(BaseModel):
    """(70+ mean - under-50 mean) excess return, %p, with a bootstrap 95% interval."""

    spread: Decimal | None
    low: Decimal | None
    high: Decimal | None
    verdict: IntervalVerdict
    method: IntervalMethod = "ticker"


class SplitSide(BaseModel):
    """One side (choose or confirm) of one split for one weight set."""

    stats: dict[Horizon, dict[Bucket, BucketStats]]
    spread: dict[Horizon, SpreadInterval]


class SplitInfo(BaseModel):
    method: SplitMethod
    available: bool
    reason: str | None = None  # "too_few_tickers", "no_samples"
    choose_tickers: list[str] = []  # tickers split only
    confirm_tickers: list[str] = []
    boundary: date | None = None  # time split only: confirm samples start on this date


class ValidationSetResult(BaseModel):
    weights: SignalWeights
    choose: dict[SplitMethod, SplitSide | None]
    # Stored for every set; the API returns it only for the confirmed set.
    confirm: dict[SplitMethod, SplitSide | None] | None


class ValidationRun(BaseModel):
    tickers: list[str]
    missing: list[str]
    scored_samples: int
    skipped_samples: int
    sample_from: date | None
    sample_to: date | None
    splits: dict[SplitMethod, SplitInfo]
    results: list[ValidationSetResult]


class ForwardHorizon(BaseModel):
    evaluated: int
    pending: int  # recorded but the horizon has not passed in the stored bars yet
    stats: dict[Bucket, BucketStats]
    spread: SpreadInterval


class ForwardSummary(BaseModel):
    records: int
    scored: int  # records with a buy score
    first_as_of: date | None
    last_as_of: date | None
    weights_used: list[SignalWeights]  # distinct default weights in force when recorded
    horizons: dict[Horizon, ForwardHorizon]


WeightSetResult.model_rebuild()
