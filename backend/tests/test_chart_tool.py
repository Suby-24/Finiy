"""Chart tool for chat: synthetic bars and a fake Gemini, no network."""

import json
from datetime import UTC, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

import app.tools  # noqa: F401  (registers tools)
from app.config import Settings
from app.schemas.balance import BalanceInput
from app.services.balance_store import initialize_balance_db, save_balance
from app.services.daily_bars import replace_bars
from app.services.market_cache import initialize_market_db
from app.tools.registry import ToolArgsError, get_tool, validate_args
from tests.api_helpers import ApiClient
from tests.test_api_chart import synthetic_bars
from tests.test_chat import FakeGemini, asked, call, chat, use

BALANCE = {
    "currency": "USD",
    "balance_date": "2026-01-02",
    "cash": "4321.09",
    "holdings": [{"ticker": "HELD", "quantity": "7.654", "average_cost": "87.65"}],
}


def bars_ending_below_support(ticker):
    """Closes repeat 100..119, so 99 is a swing low; the last close drops under it."""
    bars = synthetic_bars(ticker, 270)
    last = bars[-1]
    bars[-1] = last.model_copy(
        update={"open": D("90.12"), "high": D(91), "low": D(89), "close": D("90.12")}
    )
    return bars


@pytest.fixture
def api(tmp_path: Path) -> ApiClient:
    client = ApiClient(tmp_path / "private")
    cfg = client.settings
    initialize_balance_db(cfg.balance_db)
    save_balance(cfg.balance_db, BalanceInput.model_validate(BALANCE), confirm=True)
    initialize_market_db(cfg.market_db)
    for ticker in ("HELD", "OTHER"):
        store(cfg, ticker, bars_ending_below_support(ticker))
    return client


def store(cfg, ticker, bars):
    first, last = bars[0].bar_date, bars[-1].bar_date
    replace_bars(cfg.market_db, ticker, bars, first, last, datetime.now(UTC))


def run(cfg, **args):
    spec = get_tool("get_chart_analysis")
    result = spec.run(cfg, validate_args(spec, args))
    assert result["kind"] == "chart"
    return result["data"]


@pytest.mark.parametrize("period", ["3m", "6m", "1y", "2y"])
def test_same_values_as_the_analysis_screen(api, period) -> None:
    data = run(api.settings, ticker="held", period=period)
    screen = api.get(f"/api/chart/HELD?period={period}").json()["analysis"]
    del screen["series"], screen["volume_profile"]["buckets"]
    assert data["status"] == "ok" and data["ticker"] == "HELD"
    assert data["analysis"] == screen and screen["period"] == period


def test_period_changes_the_window_and_defaults_to_one_year(api) -> None:
    default = run(api.settings, ticker="HELD")["analysis"]
    short = run(api.settings, ticker="HELD", period="3m")["analysis"]
    assert default["period"] == "1y" and short["bars_used"] < default["bars_used"]
    assert short["swing"] != default["swing"] and short["returns"] == default["returns"]


def test_support_break_only_for_holdings_and_no_private_amounts(api) -> None:
    held, other = run(api.settings, ticker="HELD"), run(api.settings, ticker="OTHER")
    assert held["held"] and held["support_break"]["close"] == "90.12"
    assert held["support_break"] == api.get("/api/signal/HELD").json()["support_break"]
    assert not other["held"] and other["support_break"] is None
    for private in ("87.65", "7.654", "4321.09"):
        assert private not in json.dumps(held)


def test_no_bars_and_demo(api, tmp_path) -> None:
    missing = run(api.settings, ticker="NONE")
    assert missing["status"] == "no_bars" and missing["analysis"] is None
    empty = run(Settings(data_dir=tmp_path / "empty"), ticker="HELD")
    assert empty["status"] == "no_bars" and not empty["held"]
    demo = run(Settings(data_dir=api.settings.data_dir, demo=True), ticker="HELD")
    assert demo["status"] == "demo" and demo["analysis"] is None


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"ticker": ""},
        {"ticker": "../x"},
        {"ticker": ["AAA", "BBB"]},
        {"ticker": "AAA", "period": "5y"},
        {"ticker": "AAA", "force": True},
    ],
)
def test_bad_arguments_are_rejected(args) -> None:
    with pytest.raises(ToolArgsError):
        validate_args(get_tool("get_chart_analysis"), args)


def test_chat_shows_the_chart_without_sending_it(api) -> None:
    fake = use(
        api,
        FakeGemini(
            {"steps": [call("get_chart_analysis", ticker="HELD", period="6m")]},
            {"steps": [call("open_screen", screen="analysis")]},
        ),
    )
    body = chat(api, "HELD 6개월 차트 분석해줘").json()
    (result,) = body["results"]
    assert result["tool"] == "get_chart_analysis" and body["pending"] == []
    analysis = result["data"]["analysis"]
    assert analysis["period"] == "6m" and analysis["close"] == "90.12"
    assert body["sent_text"] == "HELD 6개월 차트 분석해줘"

    second = chat(api, "분석 화면 열어줘").json()
    assert second["results"][0]["data"]["screen"] == "analysis"
    sent = json.dumps(fake.sent, ensure_ascii=False)
    assert "get_chart_analysis" in asked(fake.sent[1])  # history keeps the tool name only
    values = [analysis["close"], result["data"]["support_break"]["support"]]
    values += [level["price"] for level in analysis["swing"]["resistances"]]
    assert len(values) > 2 and not any(value in sent for value in values)
