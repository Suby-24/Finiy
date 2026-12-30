"""Take-profit steps: every +50% over the average cost, review selling a third (user rule).

docs/done/sell-review-chat-draft.md, section 3. Shared by the daily report and the sell review.

There is no trade history, so the user marks a step as handled (sold, or decided not to sell).
Marks live in the balance database. One counts only while the average cost it was made with is
unchanged. Like cap changes, a change needs confirmation and backs up the database first.
"""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple

from app.schemas.balance import BalanceHolding
from app.schemas.portfolio import ValuationRequest
from app.services.balance_store import (
    _connect_existing,
    _read_balance,
    backup_balance_db,
    new_backup_path,
)
from app.services.portfolio import calculate_portfolio_valuation
from app.services.portfolio_report import pnl_rate

STAGE_PCT = 50
_CREATE = (
    "CREATE TABLE IF NOT EXISTS profit_marks ("
    "ticker TEXT NOT NULL, stage INTEGER NOT NULL CHECK (stage >= 1), "
    "average_cost TEXT NOT NULL, marked_at TEXT NOT NULL, "
    "PRIMARY KEY (ticker, stage, average_cost))"
)


class Handled(NamedTuple):
    stage: int
    marked_at: datetime


def holding_pnl_pct(holding: BalanceHolding, close: Decimal) -> Decimal | None:
    """Profit rate at `close` by the agreed valuation rule; None if the average cost is 0."""
    [position] = calculate_portfolio_valuation(
        ValuationRequest.model_validate(
            {
                "currency": "USD",
                "as_of": "2000-01-01",  # required by the schema; does not affect the rate
                "cash": "0",
                "holdings": [
                    {
                        "ticker": holding.ticker,
                        "quantity": str(holding.quantity),
                        "average_cost": str(holding.average_cost),
                        "price": str(close),
                    }
                ],
            }
        )
    ).positions
    return pnl_rate(position.unrealized_pnl, position.cost_basis)


def stage_of(pnl_pct: Decimal) -> int:
    """+49.99% is step 0, +50.00% step 1, +120% step 2. A loss is step 0."""
    return int(pnl_pct // STAGE_PCT) if pnl_pct >= STAGE_PCT else 0


def third_of(quantity: Decimal) -> int:
    """Whole shares in a third of the holding, rounded down."""
    return int(quantity // 3)


def _marks(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'profit_marks'"
    ).fetchone()
    return connection.execute("SELECT * FROM profit_marks").fetchall() if exists else []


def handled_steps(db_path: Path) -> dict[str, Handled]:
    """The highest handled step of each current holding, at its current average cost."""
    if not Path(db_path).exists():
        return {}
    with closing(_connect_existing(db_path, read_only=True)) as connection:
        connection.execute("BEGIN")
        balance, rows = _read_balance(connection), _marks(connection)
    costs = {h.ticker: h.average_cost for h in balance.holdings} if balance else {}
    found: dict[str, Handled] = {}
    for row in sorted(rows, key=lambda r: r["stage"]):
        if costs.get(row["ticker"]) == Decimal(row["average_cost"]):
            found[row["ticker"]] = Handled(row["stage"], datetime.fromisoformat(row["marked_at"]))
    return found


def _average_cost(connection: sqlite3.Connection, ticker: str) -> Decimal:
    balance = _read_balance(connection)
    holding = next((h for h in balance.holdings if h.ticker == ticker), None) if balance else None
    if holding is None:
        raise ValueError(f"{ticker} is not held")
    return holding.average_cost


def mark_step(db_path: Path, ticker: str, stage: int, *, confirm: bool = False) -> None:
    """Remember a step as handled. Marking it again keeps the first date."""
    if confirm is not True:
        raise PermissionError("Marking a step requires explicit confirmation")
    with closing(_connect_existing(db_path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        cost = _average_cost(connection, ticker)
        if any(
            (r["ticker"], r["stage"], Decimal(r["average_cost"])) == (ticker, stage, cost)
            for r in _marks(connection)
        ):
            return
        backup_balance_db(db_path, new_backup_path(db_path))
        connection.execute(_CREATE)
        connection.execute(
            "INSERT INTO profit_marks (ticker, stage, average_cost, marked_at) VALUES (?, ?, ?, ?)",
            (ticker, stage, str(cost), datetime.now(UTC).isoformat()),
        )


def unmark_step(db_path: Path, ticker: str, stage: int, *, confirm: bool = False) -> bool:
    """Remove one mark made at the current average cost; False when there is none."""
    if confirm is not True:
        raise PermissionError("Removing a mark requires explicit confirmation")
    with closing(_connect_existing(db_path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        cost = _average_cost(connection, ticker)
        stored = [
            r["average_cost"]
            for r in _marks(connection)
            if (r["ticker"], r["stage"], Decimal(r["average_cost"])) == (ticker, stage, cost)
        ]
        if not stored:
            return False
        backup_balance_db(db_path, new_backup_path(db_path))
        connection.executemany(
            "DELETE FROM profit_marks WHERE ticker = ? AND stage = ? AND average_cost = ?",
            [(ticker, stage, text) for text in stored],
        )
        return True
