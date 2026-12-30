"""Price card above a company analysis in chat: synthetic prices, fake providers, no network."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from app.config import Settings
from app.providers.massive import ProviderError
from app.schemas.chart import DailyBar
from app.schemas.market import PriceQuote
from app.services.daily_bars import replace_bars
from app.services.market_cache import initialize_market_db, store_price
from app.services.stock_price import last_weekday_before, price_card
from tests.api_helpers import ApiClient
from tests.test_agent_loop import ask, say, steps
from tests.test_chat import call

# Wednesday 2026-12-30 in New York; the last close to expect is Tuesday the 29th.
NOW = datetime(2026, 12, 30, 17, tzinfo=UTC)


@pytest.fixture
def api(tmp_path) -> ApiClient:
    client = ApiClient(tmp_path / "private")
    initialize_market_db(client.settings.market_db)
    return client


def bars(cfg, *days: tuple[str, str]) -> None:
    rows = [
        DailyBar(
            ticker="ABC",
            bar_date=date.fromisoformat(day),
            open=D(close),
            high=D(close),
            low=D(close),
            close=D(close),
            volume=D(1000),
        )
        for day, close in days
    ]
    replace_bars(cfg.market_db, "ABC", rows, rows[0].bar_date, rows[-1].bar_date, NOW)


def stored(cfg, day: str, price: str, source: str = "massive") -> None:
    store_price(cfg.market_db, quote(day, price, source))


def quote(day: str, price: str, source: str = "massive") -> PriceQuote:
    return PriceQuote(
        ticker="ABC",
        price=D(price),
        price_date=date.fromisoformat(day),
        source=source,
        fetched_at=datetime.now(UTC),
    )


def shown(card: dict) -> tuple:
    return tuple(card[k] for k in ("price", "price_date", "source", "previous_date", "change_pct"))


def test_last_close_and_change_from_bars(api) -> None:
    bars(api.settings, ("2026-12-28", "100"), ("2026-12-29", "103"))
    card = price_card(api.settings, "abc", NOW)
    assert shown(card) == ("103", "2026-12-29", "daily_bar", "2026-12-28", "3.00")
    assert card["change"] == "3" and not card["stale"]


def test_the_later_source_wins_and_a_tie_keeps_the_stored_price(api) -> None:
    bars(api.settings, ("2026-12-24", "100"), ("2026-12-28", "110"))
    stored(api.settings, "2026-12-24", "90")
    assert shown(price_card(api.settings, "ABC", NOW))[:3] == ("110", "2026-12-28", "daily_bar")
    stored(api.settings, "2026-12-28", "111", "manual")
    assert shown(price_card(api.settings, "ABC", NOW))[:3] == ("111", "2026-12-28", "manual")
    stored(api.settings, "2026-12-29", "121")
    card = price_card(api.settings, "ABC", NOW)
    # The bar is the previous close; a manual entry is never used for the change.
    assert shown(card) == ("121", "2026-12-29", "massive", "2026-12-28", "10.00")
    assert card["bar_date"] == "2026-12-28"


def test_a_holiday_between_bars_is_no_gap(api) -> None:
    bars(api.settings, ("2026-12-24", "100"), ("2026-12-28", "105"))
    assert shown(price_card(api.settings, "ABC", NOW))[3:] == ("2026-12-24", "5.00")


def test_no_change_across_a_gap(api) -> None:
    bars(api.settings, ("2026-12-18", "100"), ("2026-12-21", "105"))
    stored(api.settings, "2026-12-29", "150")
    assert shown(price_card(api.settings, "ABC", NOW))[3:] == (None, None)


def test_expected_day_and_stale(api) -> None:
    assert last_weekday_before(date(2026, 12, 28)) == date(2026, 12, 25)  # Monday to Friday
    assert last_weekday_before(date(2026, 12, 27)) == date(2026, 12, 25)
    bars(api.settings, ("2026-12-28", "100"))
    card = price_card(api.settings, "ABC", NOW)
    assert card["stale"] and card["expected_date"] == "2026-12-29"
    # 02:00 UTC on the 30th is still the 29th in New York.
    assert not price_card(api.settings, "ABC", datetime(2026, 12, 30, 2, tzinfo=UTC))["stale"]


def test_no_price_and_demo(api, tmp_path) -> None:
    card = price_card(api.settings, "NONE", NOW)
    assert card["price"] is None and card["change_pct"] is None and card["stale"]
    assert price_card(Settings(data_dir=tmp_path / "empty"), "ABC", NOW)["price"] is None
    demo = Settings(data_dir=api.settings.data_dir, demo=True)
    assert not price_card(demo, "NONE", NOW)["stale"]


def test_every_analysis_comes_with_one_price_per_stock_never_sent(api) -> None:
    bars(api.settings, ("2026-12-28", "98.76"), ("2026-12-29", "123.45"))
    fake, body = ask(
        api,
        steps(
            call("get_combined_analysis", ticker="ABC"),
            call("get_chart_analysis", ticker="ABC"),
            call("get_financials", ticker="ABC"),
            call("get_financial_report", ticker="XYZ"),
        ),
        steps(say("저장된 재무 자료가 없습니다.")),
    )
    assert [(p["ticker"], p["price"]) for p in body["prices"]] == [("ABC", "123.45"), ("XYZ", None)]
    sent = json.dumps([request["input"] for request in fake.sent], ensure_ascii=False)
    assert not any(value in sent for value in ("123.45", "98.76", "2026-12-29", "24.69"))


def test_a_rule_also_shows_the_price_and_other_requests_do_not(api) -> None:
    bars(api.settings, ("2026-12-29", "123.45"))
    rule = api.post("/api/chat", json={"message": "ABC 차트 보여줘"}).json()
    assert rule["sent_text"] is None and [p["price"] for p in rule["prices"]] == ["123.45"]
    other = api.post("/api/chat", json={"message": "ABC 최근 뉴스 보여줘"}).json()
    assert other["results"] and other["prices"] == []


def test_a_rejected_tool_shows_no_price(api) -> None:
    _, body = ask(api, steps(call("get_chart_analysis", ticker="../x")), steps(say("없습니다.")))
    assert body["prices"] == []


def test_refresh_then_read_the_new_price(api) -> None:
    bars(api.settings, ("2026-12-28", "100"))
    asked = []

    class Provider:
        def previous_close(self, ticker):
            asked.append(ticker)
            return quote("2026-12-29", "101.5")

    api.app.state.provider_factory = Provider
    assert api.get("/api/prices/abc").json()["price"]["price"] == "100" and asked == []
    job = api.post("/api/prices/refresh", json={"tickers": ["ABC"]}).json()["job"]
    assert api.app.state.jobs.wait(job["id"])["status"] == "succeeded"
    card = api.get("/api/prices/ABC").json()["price"]
    assert asked == ["ABC"] and shown(card)[:2] == ("101.5", "2026-12-29")
    assert card["change_pct"] == "1.50" and card["bar_date"] == "2026-12-28"


def test_a_failed_refresh_keeps_the_old_price(api) -> None:
    bars(api.settings, ("2026-12-28", "100"))

    class Provider:
        def previous_close(self, ticker):
            raise ProviderError("unavailable")

    api.app.state.provider_factory = Provider
    job = api.post("/api/prices/refresh", json={"tickers": ["ABC"]}).json()["job"]
    (item,) = api.app.state.jobs.wait(job["id"])["items"]
    assert (item["status"], item["error"]) == ("failed", "unavailable")
    assert api.get("/api/prices/ABC").json()["price"]["price"] == "100"


def test_bad_ticker(api) -> None:
    assert api.get("/api/prices/..x").status_code == 422
