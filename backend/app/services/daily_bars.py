"""Daily bars (OHLCV) in the local market cache, refreshed one ticker at a time on request.

Bars are public market data for a ticker; no quantities, cash, or costs are stored here.
"""

import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal, NamedTuple, Protocol
from zoneinfo import ZoneInfo

from app.providers.massive import ProviderError
from app.schemas.chart import DailyBar
from app.services.market_cache import _connect, _require
from app.services.tickers import normalize_ticker

HISTORY_DAYS = 730  # about 2 years, the free-plan history limit
SOURCE = "massive"
_EASTERN = ZoneInfo("America/New_York")


class BarProvider(Protocol):
    def daily_bars(self, ticker: str, start: date, end: date) -> list[DailyBar]: ...


def eastern_date(moment: datetime) -> date:
    return moment.astimezone(_EASTERN).date()


def replace_bars(
    db_path: Path,
    ticker: str,
    bars: list[DailyBar],
    from_date: date,
    to_date: date,
    fetched_at: datetime,
) -> None:
    """Replace every stored bar of `ticker` in one transaction (adjusted history can change)."""
    ticker = normalize_ticker(ticker)
    if any(bar.ticker != ticker for bar in bars):
        raise ValueError("All bars must belong to the requested ticker")
    with closing(_connect(_require(db_path))) as connection, connection:
        connection.execute(
            "DELETE FROM daily_bars WHERE ticker = ? AND source = ?", (ticker, SOURCE)
        )
        connection.executemany(
            "INSERT INTO daily_bars "
            "(ticker, bar_date, source, open, high, low, close, volume, vwap) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    ticker,
                    bar.bar_date.isoformat(),
                    SOURCE,
                    str(bar.open),
                    str(bar.high),
                    str(bar.low),
                    str(bar.close),
                    str(bar.volume),
                    str(bar.vwap) if bar.vwap is not None else None,
                )
                for bar in bars
            ],
        )
        connection.execute(
            "INSERT OR REPLACE INTO bar_fetches "
            "(ticker, source, from_date, to_date, fetched_at) VALUES (?, ?, ?, ?, ?)",
            (
                ticker,
                SOURCE,
                from_date.isoformat(),
                to_date.isoformat(),
                fetched_at.astimezone(UTC).isoformat(),
            ),
        )


def load_bars(db_path: Path, ticker: str) -> list[DailyBar]:
    """Stored bars, oldest first. Missing cache file or table means no bars."""
    ticker = normalize_ticker(ticker)
    db_path = Path(db_path)
    if not db_path.exists():
        return []
    with closing(_connect(db_path)) as connection:
        try:
            rows = connection.execute(
                "SELECT * FROM daily_bars WHERE ticker = ? AND source = ? ORDER BY bar_date",
                (ticker, SOURCE),
            ).fetchall()
        except sqlite3.OperationalError:
            return []
    return [
        DailyBar(
            ticker=row["ticker"],
            bar_date=date.fromisoformat(row["bar_date"]),
            open=Decimal(row["open"]),
            high=Decimal(row["high"]),
            low=Decimal(row["low"]),
            close=Decimal(row["close"]),
            volume=Decimal(row["volume"]),
            vwap=Decimal(row["vwap"]) if row["vwap"] is not None else None,
        )
        for row in rows
    ]


class BarClose(NamedTuple):
    price_date: date
    price: Decimal
    source: Literal["daily_bar"] = "daily_bar"


def latest_close(db_path: Path, ticker: str) -> BarClose | None:
    bars = load_bars(db_path, ticker)
    return BarClose(bars[-1].bar_date, bars[-1].close) if bars else None


def last_bar_fetch(db_path: Path, ticker: str) -> dict | None:
    ticker = normalize_ticker(ticker)
    db_path = Path(db_path)
    if not db_path.exists():
        return None
    with closing(_connect(db_path)) as connection:
        try:
            row = connection.execute(
                "SELECT * FROM bar_fetches WHERE ticker = ? AND source = ?", (ticker, SOURCE)
            ).fetchone()
        except sqlite3.OperationalError:
            return None
    if row is None:
        return None
    return {
        "from_date": row["from_date"],
        "to_date": row["to_date"],
        "fetched_at": row["fetched_at"],
    }


def refresh_bars(
    db_path: Path,
    ticker: str,
    provider: BarProvider,
    now: datetime,
    force: bool = False,
) -> dict:
    """Fetch about 2 years of bars once per US/Eastern day; failures keep the stored bars."""
    ticker = normalize_ticker(ticker)
    today = eastern_date(now)
    previous = last_bar_fetch(db_path, ticker)
    if (
        not force
        and previous is not None
        and eastern_date(datetime.fromisoformat(previous["fetched_at"])) == today
    ):
        return {"ticker": ticker, "status": "skipped", "count": len(load_bars(db_path, ticker))}
    start = today - timedelta(days=HISTORY_DAYS)
    bars = provider.daily_bars(ticker, start, today)
    if not bars:
        raise ProviderError(f"No daily bars returned for {ticker}")
    replace_bars(db_path, ticker, bars, start, today, now)
    return {"ticker": ticker, "status": "updated", "count": len(bars)}
