"""Seed a throwaway data folder with SYNTHETIC demo data (never real prices, news, or accounts).

Usage: python -m app.demo <empty-temp-dir>
Refuses to touch data/private. Dates are relative to today so the 7-day news window has items.
"""

import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from app.config import DEFAULT_DATA_DIR, Settings
from app.schemas.balance import BalanceInput
from app.schemas.market import NewsItem, PriceQuote
from app.services.balance_store import initialize_balance_db, save_balance
from app.services.limits_store import parse_limits, save_limits
from app.services.market_cache import (
    add_refresh_log,
    initialize_market_db,
    store_news,
    store_price,
)

HOLDINGS = [("VOO", "5", "420"), ("AAPL", "10", "150"), ("MSFT", "4", "310"), ("NVDA", "8", "95")]
# (ticker, latest price, previous price, days back for latest, days back for previous)
PRICES = [
    ("VOO", "510", "505.2", 1, 2),
    ("AAPL", "190", "192.5", 1, 2),
    ("MSFT", "415", "415", 1, 2),
    ("NVDA", "140", "133.4", 2, 6),
]
NEWS = [
    (
        "AAPL",
        "[데모] 애플 관련 예시 기사 제목",
        "[데모 요약] 공급자 요약이 표시되는 자리입니다.",
        1,
    ),
    ("AAPL", "[데모] 제목만 제공된 예시 기사", None, 3),
    ("NVDA", "[데모] 엔비디아 관련 예시 기사 제목", "[데모 요약] 원문은 읽지 않습니다.", 2),
    ("VOO", "[데모] S&P 500 지수 ETF 예시 기사", "[데모 요약] 지수 ETF 관련 예시.", 5),
]


def seed(data_dir: Path, today: date | None = None) -> Settings:
    data_dir = Path(data_dir).resolve()
    if data_dir == DEFAULT_DATA_DIR or DEFAULT_DATA_DIR in data_dir.parents:
        raise SystemExit("Refusing to write demo data inside data/private")
    if data_dir.exists() and any(data_dir.iterdir()):
        raise SystemExit("Demo folder must be empty")
    today = today or datetime.now(UTC).date()
    settings = Settings(data_dir=data_dir, demo=True)

    initialize_balance_db(settings.balance_db)
    save_balance(
        settings.balance_db,
        BalanceInput.model_validate(
            {
                "currency": "USD",
                "balance_date": (today - timedelta(days=7)).isoformat(),
                "cash": "1500.00",
                "holdings": [
                    {"ticker": t, "quantity": q, "average_cost": c} for t, q, c in HOLDINGS
                ],
            }
        ),
        confirm=True,  # synthetic data in a temporary folder created for this demo run
    )
    save_limits(settings.balance_db, parse_limits("25", {}), confirm=True)

    initialize_market_db(settings.market_db)
    now = datetime.now(UTC)
    for ticker, latest, previous, latest_back, previous_back in PRICES:
        for price, back in ((previous, previous_back), (latest, latest_back)):
            store_price(
                settings.market_db,
                PriceQuote(
                    ticker=ticker,
                    price=Decimal(price),
                    price_date=today - timedelta(days=back),
                    source="demo",
                    fetched_at=now - timedelta(days=back - 1, hours=1),
                ),
            )
    tickers = [t for t, _, _ in HOLDINGS]
    for index, (ticker, title, description, days_ago) in enumerate(NEWS):
        item = NewsItem(
            provider_id=f"demo-{index}",
            tickers=[ticker],
            title=title,
            description=description,
            content_scope="title_and_description" if description else "title_only",
            publisher="Demo Source",
            url=f"https://example.com/demo/{index}",
            published_at=now - timedelta(days=days_ago),
            source="demo",
            fetched_at=now,
        )
        store_news(
            settings.market_db,
            ticker,
            [item],
            window_start=now - timedelta(days=7),
            window_end=now,
            fetched_at=now,
        )
    for ticker in set(tickers) - {t for t, *_ in NEWS}:
        store_news(
            settings.market_db,
            ticker,
            [],
            window_start=now - timedelta(days=7),
            window_end=now,
            fetched_at=now,
        )
    add_refresh_log(
        settings.market_db,
        "demo",
        requested=tickers,
        succeeded=tickers,
        failed=[],
        note="synthetic demo data",
    )
    return settings


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m app.demo <empty-temp-dir>")
    seed(Path(sys.argv[1]))
    print("Demo data ready (synthetic).")
