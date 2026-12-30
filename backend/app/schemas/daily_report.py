"""One saved daily report. Money and percentages are Decimals, stored as strings."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ReportStatus = Literal["complete", "partial"]
FetchError = Literal["rate_limited", "provider_error"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReportChange(_Model):
    total: Decimal | None  # None unless every holding has a close on the report date
    amount: Decimal | None  # covered holdings only
    pct: Decimal | None  # this and the SPY comparison only when every holding is covered
    spy_pct: Decimal | None
    vs_spy: Decimal | None
    covered: int
    holdings: int


class ReportHolding(_Model):
    ticker: str
    average_cost: Decimal
    close: Decimal | None = None
    change_pct: Decimal | None = None
    impact: Decimal | None = None
    impact_pct: Decimal | None = None
    pnl_pct: Decimal | None = None
    peak_close: Decimal | None = None
    peak_date: date | None = None
    peak_pnl_pct: Decimal | None = None
    from_peak_pct: Decimal | None = None
    peak_bars: int = 0
    stage: int | None = None
    stage_new: bool = False
    reason: Literal["no_report_bar", "no_previous_bar"] | None = None


class ReportCheck(_Model):
    kind: Literal["limit", "support", "data"]
    ticker: str | None
    state: Literal["hit", "unknown"]
    reason: str | None = None
    weight_pct: Decimal | None = None
    limit_pct: Decimal | None = None
    break_date: date | None = None
    support: Decimal | None = None
    close: Decimal | None = None
    last_bar: date | None = None
    fetch_error: FetchError | None = None


class ReportNewsItem(_Model):
    title: str
    publisher: str | None
    url: str
    published_at: datetime


class ReportNews(_Model):
    ticker: str
    items: list[ReportNewsItem]
    failed: bool = False


class DailyReport(_Model):
    version: Literal[1] = 1
    report_date: date
    previous_date: date | None
    status: ReportStatus
    balance_date: date
    summary: str
    change: ReportChange
    holdings: list[ReportHolding]
    checks: list[ReportCheck]
    news: list[ReportNews] = Field(default_factory=list)
    # same_balance_assumed, balance_newer, before_expected
    notes: list[str]
    split_tickers: list[str] = Field(default_factory=list)
