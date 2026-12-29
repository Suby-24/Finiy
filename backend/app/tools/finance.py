# ruff: noqa: E501  (long user-facing text strings)
"""Chat tools backed by existing services. Results are rendered locally, never sent to the LLM."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import Settings
from app.services.balance_store import load_balance
from app.services.overview import held_tickers, news_payload, report_payload
from app.services.prices import price_overview
from app.services.tickers import normalize_ticker
from app.tools.registry import ToolSpec, register


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TickersArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tickers: list[str] = Field(
        default_factory=list, max_length=10, description="US tickers; empty means all holdings"
    )

    @field_validator("tickers")
    @classmethod
    def normalize(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(normalize_ticker(t) for t in value))


class NewsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = Field("", description="One US ticker; empty means all holdings")
    days: int = Field(7, ge=1, le=30, description="Look-back window in days")

    @field_validator("ticker")
    @classmethod
    def normalize(cls, value: str) -> str:
        return normalize_ticker(value) if value.strip() else ""


class RefreshNewsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: int = Field(7, ge=1, le=30, description="Look-back window in days")


Metric = Literal[
    "pnl_rate",
    "weight",
    "cash_weight",
    "top3",
    "hhi",
    "effective_holdings",
    "weight_limit",
    "price_date",
    "price_source",
]


class MetricArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metric: Metric = Field(description="Which metric to explain")


class ScreenArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    screen: Literal["dashboard", "balance", "market", "analysis"] = Field(
        description="Screen to open"
    )
    reason: Literal["view", "edit_balance", "edit_limits", "manual_price"] = Field(
        "view", description="Why the user should go there"
    )


METRIC_TEXT = {
    "pnl_rate": (
        "평가손익률",
        "평가손익 ÷ 매입원가 × 100입니다. 소수 둘째 자리에서 반올림하며 현금은 제외합니다. 매입원가가 0이면 표시하지 않습니다.",
    ),
    "weight": (
        "비중",
        "종목 평가액 ÷ 현금을 포함한 총자산 × 100입니다. 소수 넷째 자리까지 계산하며 합계가 정확히 100%가 아닐 수 있습니다.",
    ),
    "cash_weight": ("현금 비중", "현금 ÷ 총자산 × 100입니다."),
    "top3": ("상위 3개 비중", "비중이 큰 세 종목의 비중 합계입니다(현금 제외, 총자산 기준)."),
    "hhi": (
        "HHI",
        "종목 평가액만으로 구한 비중(%)의 제곱합입니다. 0~10,000이며 클수록 소수 종목에 몰려 있습니다.",
    ),
    "effective_holdings": (
        "유효 종목 수",
        "10,000 ÷ HHI입니다. 비중이 고르게 나뉜 종목 몇 개와 비슷한지 나타냅니다.",
    ),
    "weight_limit": (
        "비중 상한",
        "사용자가 정한 종목당 최대 비중입니다. 정하지 않으면 점검하지 않습니다. 반올림된 비중이 상한보다 크면 초과입니다.",
    ),
    "price_date": (
        "가격 기준일",
        "가격이 속한 거래일입니다. 종목마다 다르면 같은 시점 비교가 아니므로 함께 표시합니다.",
    ),
    "price_source": ("가격 출처", "Massive 전일 종가, 직접 입력, 데모(합성) 중 하나입니다."),
}


def _report(cfg: Settings, _: NoArgs) -> dict:
    return {"kind": "report", "data": report_payload(cfg.balance_db, cfg.market_db)}


def _balance(cfg: Settings, _: NoArgs) -> dict:
    balance = load_balance(cfg.balance_db)
    return {
        "kind": "balance",
        "data": {"balance": balance.model_dump(mode="json") if balance else None},
    }


def _prices(cfg: Settings, args: TickersArgs) -> dict:
    held = held_tickers(cfg.balance_db)
    tickers = args.tickers or held
    return {
        "kind": "prices",
        "data": {
            "prices": price_overview(cfg.market_db, tickers),
            "not_held": [t for t in tickers if t not in held],
        },
    }


def _news(cfg: Settings, args: NewsArgs) -> dict:
    return {
        "kind": "news",
        "data": news_payload(cfg.balance_db, cfg.market_db, args.days, args.ticker or None),
    }


def _metric(_: Settings, args: MetricArgs) -> dict:
    title, text = METRIC_TEXT[args.metric]
    return {"kind": "explain", "data": {"metric": args.metric, "title": title, "text": text}}


def _screen(_: Settings, args: ScreenArgs) -> dict:
    return {"kind": "screen", "data": args.model_dump()}


register(
    ToolSpec(
        "get_portfolio_report",
        "Value the user's stored portfolio with cached prices: total value, unrealized P&L and rate, weights, concentration and weight-limit checks.",
        NoArgs,
        "read",
        _report,
    )
)
register(
    ToolSpec("get_balance", "Show the user's stored holdings and cash.", NoArgs, "read", _balance)
)
register(
    ToolSpec(
        "get_prices",
        "Show cached daily prices with date, source and change versus the previous cached price.",
        TickersArgs,
        "read",
        _prices,
    )
)
register(
    ToolSpec(
        "get_news",
        "Show cached recent news headlines and provider summaries for holdings or one ticker.",
        NewsArgs,
        "read",
        _news,
    )
)
register(
    ToolSpec(
        "explain_metric",
        "Explain how a portfolio metric shown in the app is defined.",
        MetricArgs,
        "read",
        _metric,
    )
)
register(
    ToolSpec(
        "open_screen",
        "Send the user to an app screen. Use for changing holdings, cash, weight limits or entering prices manually; chat cannot change them.",
        ScreenArgs,
        "read",
        _screen,
    )
)
register(
    ToolSpec(
        "refresh_prices",
        "Fetch the latest daily close prices from the external data provider. Requires the user's confirmation.",
        TickersArgs,
        "external",
    )
)
register(
    ToolSpec(
        "refresh_news",
        "Fetch recent news from the external data provider. Requires the user's confirmation.",
        RefreshNewsArgs,
        "external",
    )
)
