"""Daily bars and chart-indicator results (6b). Statistics only, never buy/sell advice."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ChartPeriod = Literal["3m", "6m", "1y", "2y"]


class DailyBar(BaseModel):
    """One split-adjusted daily bar. `bar_date` is the US/Eastern trading day."""

    model_config = ConfigDict(extra="forbid")

    ticker: str
    bar_date: date
    open: Decimal = Field(gt=0)
    high: Decimal = Field(gt=0)
    low: Decimal = Field(gt=0)
    close: Decimal = Field(gt=0)
    volume: Decimal = Field(ge=0)
    vwap: Decimal | None = Field(None, gt=0)
    source: Literal["massive", "stooq"] = "massive"

    @model_validator(mode="after")
    def _consistent_range(self) -> "DailyBar":
        if not (self.low <= min(self.open, self.close) and max(self.open, self.close) <= self.high):
            raise ValueError("Bar prices must satisfy low <= open/close <= high")
        return self


class PeriodReturn(BaseModel):
    """Calendar-date return: base is the last bar on or before `target_date`."""

    target_date: date
    base_date: date
    base_close: Decimal
    pct: Decimal


class SwingLevel(BaseModel):
    price: Decimal  # mean of the clustered swing prices, 2 decimals
    low: Decimal
    high: Decimal
    touches: int
    last_date: date
    distance_pct: Decimal  # (price / close - 1) * 100


class VolumeBucket(BaseModel):
    index: int
    low: Decimal
    high: Decimal
    mid: Decimal
    volume: Decimal  # whole shares, rounded
    share: Decimal  # bucket volume / total, 4 decimals


class VolumeLevel(VolumeBucket):
    distance_pct: Decimal  # (mid / close - 1) * 100


class SwingLevels(BaseModel):
    supports: list[SwingLevel]
    resistances: list[SwingLevel]


class VolumeProfile(BaseModel):
    buckets: list[VolumeBucket]
    current_bucket: int | None
    threshold_volume: Decimal  # buckets above this count as high-volume (1.5 x average)
    supports: list[VolumeLevel]
    resistances: list[VolumeLevel]


class SeriesPoint(BaseModel):
    date: date
    close: Decimal


class ChartAnalysis(BaseModel):
    ticker: str
    period: ChartPeriod
    as_of: date
    bars_used: int
    bars_stored: int
    close: Decimal
    returns: dict[str, PeriodReturn | None]
    sma: dict[str, Decimal | None]
    sma_deviation_pct: dict[str, Decimal | None]
    swing: SwingLevels
    volume_profile: VolumeProfile
    series: list[SeriesPoint]
    warnings: list[str]
