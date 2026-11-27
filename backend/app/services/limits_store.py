"""User-set weight caps (investment policy), stored in the balance database.

Caps are % of total assets including cash. Changes require explicit confirmation and make a
backup first, like balance changes. Nothing here invents a cap.
"""

from contextlib import closing
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from app.services.balance_store import (
    _connect_existing,
    _read_balance,
    backup_balance_db,
    new_backup_path,
)
from app.services.portfolio_report import parse_limit
from app.services.tickers import normalize_ticker

_DEFAULT_KEY = "*"  # never a valid ticker
MAX_LIMITS = 50
_CREATE = (
    "CREATE TABLE IF NOT EXISTS weight_limits ("
    "ticker TEXT PRIMARY KEY NOT NULL, limit_pct TEXT NOT NULL)"
)


class WeightLimits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_pct: Decimal | None = None
    per_ticker: dict[str, Decimal] = {}

    def as_strings(self) -> tuple[str | None, dict[str, str]]:
        return (
            str(self.default_pct) if self.default_pct is not None else None,
            {ticker: str(value) for ticker, value in self.per_ticker.items()},
        )


def parse_limits(default_pct: str | None, per_ticker: dict[str, str]) -> WeightLimits:
    """Validate user input: 0 < cap <= 100 percent, valid unique tickers."""
    if len(per_ticker) > MAX_LIMITS:
        raise ValueError("Too many per-ticker limits")
    parsed: dict[str, Decimal] = {}
    for raw, value in per_ticker.items():
        ticker = normalize_ticker(raw)
        if ticker in parsed:
            raise ValueError(f"Duplicate limit for {ticker}")
        parsed[ticker] = parse_limit(value)
    default = parse_limit(default_pct) if default_pct not in (None, "") else None
    return WeightLimits(default_pct=default, per_ticker=dict(sorted(parsed.items())))


def load_limits(db_path: Path) -> WeightLimits:
    db_path = Path(db_path)
    if not db_path.exists():
        return WeightLimits()
    with closing(_connect_existing(db_path, read_only=True)) as connection:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'weight_limits'"
        ).fetchone()
        if not exists:
            return WeightLimits()
        rows = connection.execute("SELECT ticker, limit_pct FROM weight_limits").fetchall()
    default = None
    per_ticker = {}
    for row in rows:
        if row["ticker"] == _DEFAULT_KEY:
            default = row["limit_pct"]
        else:
            per_ticker[row["ticker"]] = row["limit_pct"]
    return parse_limits(default, per_ticker)


def limit_changes(old: WeightLimits, new: WeightLimits) -> list[dict]:
    changes = []
    if old.default_pct != new.default_pct:
        changes.append({"scope": "default", "old": old.default_pct, "new": new.default_pct})
    for ticker in sorted(set(old.per_ticker) | set(new.per_ticker)):
        before, after = old.per_ticker.get(ticker), new.per_ticker.get(ticker)
        if before != after:
            changes.append({"scope": ticker, "old": before, "new": after})
    return changes


def save_limits(db_path: Path, limits: WeightLimits, *, confirm: bool = False) -> WeightLimits:
    """Replace all caps after confirmation; backs up the database first. DB must be initialized."""
    if confirm is not True:
        raise PermissionError("Changing weight limits requires explicit confirmation")
    limits = parse_limits(*limits.as_strings())  # revalidate
    db_path = Path(db_path)
    with closing(_connect_existing(db_path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        _read_balance(connection)  # validates the balance schema
        backup_balance_db(db_path, new_backup_path(db_path))
        connection.execute(_CREATE)
        connection.execute("DELETE FROM weight_limits")
        rows = [(t, str(v)) for t, v in limits.per_ticker.items()]
        if limits.default_pct is not None:
            rows.append((_DEFAULT_KEY, str(limits.default_pct)))
        connection.executemany("INSERT INTO weight_limits (ticker, limit_pct) VALUES (?, ?)", rows)
    return load_limits(db_path)
