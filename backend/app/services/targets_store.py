"""User-set target weights (6a), stored in the balance database like the weight caps.

Targets are % of total assets including cash, for held tickers only, adding up to at most
100 (the rest is target cash). Each target must be at or under the ticker's effective cap.
Changes require explicit confirmation and back up the database first. Nothing here invents
a target.
"""

from collections.abc import Iterable
from contextlib import closing
from decimal import Decimal
from pathlib import Path

from app.services.balance_store import (
    _connect_existing,
    _read_balance,
    backup_balance_db,
    new_backup_path,
)
from app.services.limits_store import WeightLimits
from app.services.portfolio_report import parse_limit
from app.services.tickers import normalize_ticker

MAX_TARGETS = 50
_CREATE = (
    "CREATE TABLE IF NOT EXISTS weight_targets ("
    "ticker TEXT PRIMARY KEY NOT NULL, target_pct TEXT NOT NULL)"
)


def parse_targets(
    per_ticker: dict[str, str], held: Iterable[str], limits: WeightLimits
) -> dict[str, Decimal]:
    """Validate user input: 0 < target <= 100, held tickers only, sum <= 100, <= cap."""
    if len(per_ticker) > MAX_TARGETS:
        raise ValueError("Too many target weights")
    held = set(held)
    parsed: dict[str, Decimal] = {}
    for raw, value in per_ticker.items():
        ticker = normalize_ticker(raw)
        if ticker in parsed:
            raise ValueError(f"Duplicate target for {ticker}")
        if ticker not in held:
            raise ValueError(f"{ticker} is not held; targets are for held tickers only")
        try:
            target = parse_limit(value)
        except ValueError:
            raise ValueError(
                f"Target for {ticker} must be greater than 0 and at most 100 (percent)"
            ) from None
        cap = limits.per_ticker.get(ticker, limits.default_pct)
        if cap is not None and target > cap:
            raise ValueError(f"Target for {ticker} ({target}%) is above its cap ({cap}%)")
        parsed[ticker] = target
    if sum(parsed.values(), Decimal(0)) > 100:
        raise ValueError("Targets add up to more than 100%")
    return dict(sorted(parsed.items()))


def load_targets(db_path: Path) -> dict[str, Decimal]:
    db_path = Path(db_path)
    if not db_path.exists():
        return {}
    with closing(_connect_existing(db_path, read_only=True)) as connection:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'weight_targets'"
        ).fetchone()
        if not exists:
            return {}
        rows = connection.execute("SELECT ticker, target_pct FROM weight_targets").fetchall()
    return dict(sorted((row["ticker"], Decimal(row["target_pct"])) for row in rows))


def target_changes(old: dict[str, Decimal], new: dict[str, Decimal]) -> list[dict]:
    return [
        {"scope": t, "old": old.get(t), "new": new.get(t)}
        for t in sorted(set(old) | set(new))
        if old.get(t) != new.get(t)
    ]


def save_targets(
    db_path: Path, targets: dict[str, Decimal], *, confirm: bool = False
) -> dict[str, Decimal]:
    """Replace all targets after confirmation; backs up the database first."""
    if confirm is not True:
        raise PermissionError("Changing target weights requires explicit confirmation")
    db_path = Path(db_path)
    with closing(_connect_existing(db_path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        _read_balance(connection)  # validates the balance schema
        backup_balance_db(db_path, new_backup_path(db_path))
        connection.execute(_CREATE)
        connection.execute("DELETE FROM weight_targets")
        connection.executemany(
            "INSERT INTO weight_targets (ticker, target_pct) VALUES (?, ?)",
            [(t, str(v)) for t, v in targets.items()],
        )
    return load_targets(db_path)
