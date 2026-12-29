"""Local SQLite cache for prices and news, separate from the balance database.

Only tickers, public market data and backtest statistics are stored here; no quantities,
cash, or costs.
"""

import json
import os
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from app.schemas.market import NewsItem, PriceQuote
from app.schemas.portfolio import check_decimal_size
from app.services.tickers import normalize_ticker

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS prices ("
    "ticker TEXT NOT NULL, price_date TEXT NOT NULL, source TEXT NOT NULL, "
    "price TEXT NOT NULL, currency TEXT NOT NULL CHECK (currency = 'USD'), "
    "fetched_at TEXT NOT NULL, PRIMARY KEY (ticker, price_date, source))",
    "CREATE TABLE IF NOT EXISTS news ("
    "source TEXT NOT NULL, provider_id TEXT NOT NULL, tickers TEXT NOT NULL, "
    "title TEXT NOT NULL, description TEXT, content_scope TEXT NOT NULL, publisher TEXT, "
    "url TEXT NOT NULL, published_at TEXT NOT NULL, fetched_at TEXT NOT NULL, "
    "PRIMARY KEY (source, provider_id))",
    "CREATE TABLE IF NOT EXISTS refresh_log ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL, "
    "requested TEXT NOT NULL, succeeded TEXT NOT NULL, failed TEXT NOT NULL, note TEXT)",
    "CREATE TABLE IF NOT EXISTS news_fetches ("
    "ticker TEXT NOT NULL, source TEXT NOT NULL, window_start TEXT NOT NULL, "
    "window_end TEXT NOT NULL, fetched_at TEXT NOT NULL, PRIMARY KEY (ticker, source))",
    "CREATE TABLE IF NOT EXISTS daily_bars ("
    "ticker TEXT NOT NULL, bar_date TEXT NOT NULL, source TEXT NOT NULL, "
    "open TEXT NOT NULL, high TEXT NOT NULL, low TEXT NOT NULL, close TEXT NOT NULL, "
    "volume TEXT NOT NULL, vwap TEXT, PRIMARY KEY (ticker, bar_date, source))",
    "CREATE TABLE IF NOT EXISTS bar_fetches ("
    "ticker TEXT NOT NULL, source TEXT NOT NULL, from_date TEXT NOT NULL, "
    "to_date TEXT NOT NULL, fetched_at TEXT NOT NULL, PRIMARY KEY (ticker, source))",
    "CREATE TABLE IF NOT EXISTS backtest_runs ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, run_at TEXT NOT NULL, tickers TEXT NOT NULL, "
    "missing TEXT NOT NULL, scored_samples INTEGER NOT NULL, skipped_samples INTEGER NOT NULL, "
    "sample_from TEXT, sample_to TEXT)",
    "CREATE TABLE IF NOT EXISTS backtest_results ("
    "run_id INTEGER NOT NULL REFERENCES backtest_runs(id) ON DELETE CASCADE, "
    "set_index INTEGER NOT NULL, weights TEXT NOT NULL, stats TEXT NOT NULL, spread TEXT, "
    "PRIMARY KEY (run_id, set_index))",
)


def _connect(db_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(Path(db_path))
    connection.row_factory = sqlite3.Row
    return connection


def initialize_market_db(db_path: Path) -> None:
    """Create the cache file (0600) and tables if missing; existing rows are kept."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.close(os.open(db_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except FileExistsError:
        pass
    with closing(_connect(db_path)) as connection, connection:
        for statement in _SCHEMA:
            connection.execute(statement)
        # 2026-12-07: in-sample spread interval per weight set; older rows keep NULL.
        columns = {row[1] for row in connection.execute("PRAGMA table_info(backtest_results)")}
        if "spread" not in columns:
            connection.execute("ALTER TABLE backtest_results ADD COLUMN spread TEXT")


def _require(db_path: Path) -> Path:
    db_path = Path(db_path)
    if not db_path.exists():
        raise FileNotFoundError(f"Market cache not initialized: {db_path.name}")
    return db_path


def store_price(db_path: Path, quote: PriceQuote) -> None:
    """Insert or replace the price for (ticker, date, source)."""
    with closing(_connect(_require(db_path))) as connection, connection:
        connection.execute(
            "INSERT OR REPLACE INTO prices "
            "(ticker, price_date, source, price, currency, fetched_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                quote.ticker,
                quote.price_date.isoformat(),
                quote.source,
                str(quote.price),
                quote.currency,
                quote.fetched_at.isoformat(),
            ),
        )


def set_manual_price(db_path: Path, ticker: str, price: str, price_date: str) -> PriceQuote:
    """Record a user-entered USD price for a trading date (YYYY-MM-DD)."""
    parsed_date = date.fromisoformat(price_date)
    if parsed_date.isoformat() != price_date:
        raise ValueError("Use a price date in YYYY-MM-DD format")
    if parsed_date > datetime.now(UTC).date():
        raise ValueError("Price date cannot be in the future")
    try:
        value = Decimal(price)
    except Exception as error:
        raise ValueError("Price must be a decimal string") from error
    if not value.is_finite() or value <= 0:
        raise ValueError("Price must be a positive finite number")
    check_decimal_size(value)
    quote = PriceQuote(
        ticker=normalize_ticker(ticker),
        price=value,
        price_date=parsed_date,
        source="manual",
        fetched_at=datetime.now(UTC),
    )
    store_price(db_path, quote)
    return quote


def _row_to_quote(row: sqlite3.Row) -> PriceQuote:
    return PriceQuote(
        ticker=row["ticker"],
        price=Decimal(row["price"]),
        currency=row["currency"],
        price_date=date.fromisoformat(row["price_date"]),
        source=row["source"],
        fetched_at=datetime.fromisoformat(row["fetched_at"]),
    )


def latest_price(db_path: Path, ticker: str) -> PriceQuote | None:
    """Most recent trading date wins; on the same date the most recently recorded wins."""
    db_path = Path(db_path)
    if not db_path.exists():
        return None
    with closing(_connect(db_path)) as connection:
        row = connection.execute(
            "SELECT * FROM prices WHERE ticker = ? "
            "ORDER BY price_date DESC, fetched_at DESC LIMIT 1",
            (normalize_ticker(ticker),),
        ).fetchone()
    return _row_to_quote(row) if row else None


def previous_price(db_path: Path, ticker: str) -> PriceQuote | None:
    """Most recent price on a trading date earlier than the latest price's date."""
    latest = latest_price(db_path, ticker)
    if latest is None:
        return None
    with closing(_connect(Path(db_path))) as connection:
        row = connection.execute(
            "SELECT * FROM prices WHERE ticker = ? AND price_date < ? "
            "ORDER BY price_date DESC, fetched_at DESC LIMIT 1",
            (latest.ticker, latest.price_date.isoformat()),
        ).fetchone()
    return _row_to_quote(row) if row else None


def add_refresh_log(
    db_path: Path,
    kind: str,
    *,
    requested: list[str],
    succeeded: list[str],
    failed: list[str],
    note: str | None = None,
    at: datetime | None = None,
) -> None:
    """Record an explicit refresh or manual entry. Tickers only; never keys or holdings."""
    with closing(_connect(_require(db_path))) as connection, connection:
        connection.execute(
            "INSERT INTO refresh_log (at, kind, requested, succeeded, failed, note) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                (at or datetime.now(UTC)).astimezone(UTC).isoformat(),
                kind,
                json.dumps(requested),
                json.dumps(succeeded),
                json.dumps(failed),
                note,
            ),
        )


def list_refresh_log(db_path: Path, limit: int = 20) -> list[dict]:
    db_path = Path(db_path)
    if not db_path.exists():
        return []
    with closing(_connect(db_path)) as connection:
        try:
            rows = connection.execute(
                "SELECT * FROM refresh_log ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        except sqlite3.OperationalError:
            return []  # cache created before the log table existed
    return [
        {
            "at": row["at"],
            "kind": row["kind"],
            "requested": json.loads(row["requested"]),
            "succeeded": json.loads(row["succeeded"]),
            "failed": json.loads(row["failed"]),
            "note": row["note"],
        }
        for row in rows
    ]


def latest_prices(db_path: Path, tickers: Iterable[str]) -> dict[str, PriceQuote | None]:
    return {normalize_ticker(ticker): latest_price(db_path, ticker) for ticker in tickers}


def store_news(
    db_path: Path,
    ticker: str,
    items: list[NewsItem],
    *,
    window_start: datetime,
    window_end: datetime,
    fetched_at: datetime,
) -> None:
    """Upsert items and record that this ticker's window was fetched (even with zero items)."""
    with closing(_connect(_require(db_path))) as connection, connection:
        connection.executemany(
            "INSERT OR REPLACE INTO news (source, provider_id, tickers, title, description, "
            "content_scope, publisher, url, published_at, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    item.source,
                    item.provider_id,
                    json.dumps(item.tickers),
                    item.title,
                    item.description,
                    item.content_scope,
                    item.publisher,
                    item.url,
                    item.published_at.astimezone(UTC).isoformat(),
                    item.fetched_at.isoformat(),
                )
                for item in items
            ],
        )
        connection.execute(
            "INSERT OR REPLACE INTO news_fetches "
            "(ticker, source, window_start, window_end, fetched_at) VALUES (?, 'massive', ?, ?, ?)",
            (
                ticker,
                window_start.astimezone(UTC).isoformat(),
                window_end.astimezone(UTC).isoformat(),
                fetched_at.astimezone(UTC).isoformat(),
            ),
        )


def last_news_fetch(db_path: Path, ticker: str) -> tuple[datetime, datetime, datetime] | None:
    """(window_start, window_end, fetched_at) of the last successful fetch, if any."""
    db_path = Path(db_path)
    if not db_path.exists():
        return None
    with closing(_connect(db_path)) as connection:
        row = connection.execute(
            "SELECT * FROM news_fetches WHERE ticker = ? AND source = 'massive'", (ticker,)
        ).fetchone()
    if row is None:
        return None
    return (
        datetime.fromisoformat(row["window_start"]),
        datetime.fromisoformat(row["window_end"]),
        datetime.fromisoformat(row["fetched_at"]),
    )


def cached_news(db_path: Path, ticker: str, since: datetime, until: datetime) -> list[NewsItem]:
    """Cached items mentioning the ticker, published in [since, until], newest first."""
    db_path = Path(db_path)
    if not db_path.exists():
        return []
    with closing(_connect(db_path)) as connection:
        rows = connection.execute(
            "SELECT * FROM news WHERE published_at >= ? AND published_at <= ? "
            "ORDER BY published_at DESC",
            (since.astimezone(UTC).isoformat(), until.astimezone(UTC).isoformat()),
        ).fetchall()
    items = []
    for row in rows:
        tickers = json.loads(row["tickers"])
        if ticker not in tickers:
            continue
        items.append(
            NewsItem(
                provider_id=row["provider_id"],
                tickers=tickers,
                title=row["title"],
                description=row["description"],
                content_scope=row["content_scope"],
                publisher=row["publisher"],
                url=row["url"],
                published_at=datetime.fromisoformat(row["published_at"]),
                source=row["source"],
                fetched_at=datetime.fromisoformat(row["fetched_at"]),
            )
        )
    return items
