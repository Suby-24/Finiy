from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from app.schemas.balance import BalanceInput
from app.schemas.market import NewsItem
from app.services.balance_store import initialize_balance_db, save_balance
from app.services.market_cache import initialize_market_db, set_manual_price, store_news
from app.services.portfolio_report import pnl_rate
from tests.api_helpers import ApiClient

BALANCE = {
    "currency": "USD",
    "balance_date": "2026-11-20",
    "cash": "100.00",
    "holdings": [
        {"ticker": "AAPL", "quantity": "2", "average_cost": "80.00"},
        {"ticker": "VOO", "quantity": "1", "average_cost": "220.00"},
    ],
}


@pytest.fixture
def api(tmp_path: Path) -> ApiClient:
    client = ApiClient(tmp_path / "private")
    initialize_balance_db(client.settings.balance_db)
    save_balance(client.settings.balance_db, BalanceInput.model_validate(BALANCE), confirm=True)
    initialize_market_db(client.settings.market_db)
    return client


def test_pnl_rate_rule() -> None:
    assert pnl_rate(Decimal("20.00"), Decimal("380.00")) == Decimal("5.26")
    assert pnl_rate(Decimal("-20.00"), Decimal("220.00")) == Decimal("-9.09")
    assert pnl_rate(Decimal("1.00"), Decimal("0.00")) is None
    assert pnl_rate(Decimal("0.005"), Decimal("1")) == Decimal("0.50")


def test_report_includes_pnl_rates(api) -> None:
    db = api.settings.market_db
    set_manual_price(db, "AAPL", "100", "2026-11-26")
    set_manual_price(db, "VOO", "200", "2026-11-26")
    body = api.get("/api/report").json()
    report = body["report"]
    assert report["status"] == "complete"
    assert report["pnl_rate_pct"] == "5.26"  # 20 / 380
    assert report["position_pnl_rates"] == {"AAPL": "25.00", "VOO": "-9.09"}
    assert body["limits"] == {"default_pct": None, "per_ticker": {}}


def test_report_incomplete_and_no_balance(tmp_path) -> None:
    empty = ApiClient(tmp_path / "empty")
    assert empty.get("/api/report").json()["report"]["status"] == "no_balance"


def test_prices_overview_with_previous_and_change(api) -> None:
    db = api.settings.market_db
    set_manual_price(db, "AAPL", "95", "2026-11-24")
    set_manual_price(db, "AAPL", "100", "2026-11-26")
    rows = {r["ticker"]: r for r in api.get("/api/prices").json()["prices"]}
    aapl = rows["AAPL"]
    assert aapl["latest"]["price_date"] == "2026-11-26"
    assert aapl["previous"]["price_date"] == "2026-11-24"
    assert aapl["change"] == "5" and aapl["change_pct"] == "5.26"
    assert rows["VOO"]["latest"] is None and rows["VOO"]["change"] is None


def test_manual_price_endpoint_logs_and_validates(api) -> None:
    ok = api.post(
        "/api/prices/manual", json={"ticker": "voo", "price": "512.5", "price_date": "2026-11-26"}
    )
    assert ok.status_code == 200 and ok.json()["quote"]["source"] == "manual"
    entries = api.get("/api/refresh-log").json()["entries"]
    assert entries[0]["kind"] == "manual" and entries[0]["succeeded"] == ["VOO"]
    bad = api.post(
        "/api/prices/manual", json={"ticker": "VOO", "price": "-1", "price_date": "2026-11-26"}
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "validation_error"
    future = api.post(
        "/api/prices/manual", json={"ticker": "VOO", "price": "1", "price_date": "2999-01-01"}
    )
    assert future.status_code == 422


def test_news_cached_only_dedup_across_tickers(api) -> None:
    now = datetime.now(UTC)
    shared = NewsItem(
        provider_id="n1",
        tickers=["AAPL", "VOO"],
        title="Shared synthetic headline",
        description=None,
        content_scope="title_only",
        publisher="Example",
        url="https://example.com/n1",
        published_at=now - timedelta(days=1),
        source="massive",
        fetched_at=now,
    )
    for ticker in ("AAPL", "VOO"):
        store_news(
            api.settings.market_db,
            ticker,
            [shared],
            window_start=now - timedelta(days=7),
            window_end=now,
            fetched_at=now,
        )
    body = api.get("/api/news?days=7").json()
    assert [i["provider_id"] for i in body["items"]] == ["n1"]
    assert {t["ticker"]: t["count"] for t in body["tickers"]} == {"AAPL": 1, "VOO": 1}
    assert api.get("/api/news?ticker=VOO").json()["tickers"][0]["ticker"] == "VOO"
    assert api.get("/api/news?days=31").status_code == 422
    assert api.get("/api/news?ticker=../x").status_code == 422


def test_refresh_log_empty_without_cache(tmp_path) -> None:
    assert ApiClient(tmp_path / "x").get("/api/refresh-log").json() == {"entries": []}
