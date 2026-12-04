"""Buy/sell rule scores from daily bars (docs/signal-score-draft.md).

These are results of rules the user defined, not investment advice. All trades are manual.
"""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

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
