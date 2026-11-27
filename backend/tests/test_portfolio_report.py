from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.schemas.balance import BalanceInput
from app.services.balance_store import initialize_balance_db, save_balance
from app.services.market_cache import initialize_market_db, set_manual_price
from app.services.portfolio_report import build_portfolio_report

# Synthetic known example: total 500, P&L +20, AAPL/VOO/cash = 40/40/20 %.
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
def dbs(tmp_path: Path) -> tuple[Path, Path]:
    balance_db = tmp_path / "private" / "finiy.sqlite3"
    market_db = tmp_path / "private" / "market_cache.sqlite3"
    initialize_balance_db(balance_db)
    initialize_market_db(market_db)
    save_balance(balance_db, BalanceInput.model_validate(BALANCE), confirm=True)
    return balance_db, market_db


def _prices(market_db: Path, aapl_date="2026-11-26", voo_date="2026-11-26") -> None:
    set_manual_price(market_db, "AAPL", "100.00", aapl_date)
    set_manual_price(market_db, "VOO", "200.00", voo_date)


def test_known_example_valuation_concentration_and_limits(dbs) -> None:
    balance_db, market_db = dbs
    _prices(market_db)
    report = build_portfolio_report(
        balance_db, market_db, weight_limits={"aapl": "35"}, default_limit="40"
    )
    assert report.status == "complete" and report.missing_prices == []
    v = report.valuation
    assert (v.total_value, v.unrealized_pnl, v.cash_weight_pct) == (
        Decimal("500.00"),
        Decimal("20.00"),
        Decimal("20.0000"),
    )
    assert v.as_of == date(2026, 11, 26)
    assert [p.weight_pct for p in v.positions] == [Decimal("40.0000")] * 2
    c = report.concentration
    assert c.largest_weight_pct == Decimal("40.0000")
    assert c.top3_weight_pct == Decimal("80.0000")
    assert [t.ticker for t in c.top_holdings] == ["AAPL", "VOO"]
    assert c.securities_hhi == Decimal("5000.00") and c.effective_holdings == Decimal("2.00")
    limits = report.weight_limits
    assert limits.status == "exceeded"
    assert {x.ticker: x.status for x in limits.checks} == {"AAPL": "exceeded", "VOO": "within"}
    assert not report.mixed_price_dates
    assert any("Manually entered" in n for n in report.notes)


def test_limits_not_set_are_reported_without_inventing_caps(dbs) -> None:
    balance_db, market_db = dbs
    _prices(market_db)
    report = build_portfolio_report(balance_db, market_db)
    assert report.weight_limits.status == "not_set"
    assert all(c.limit_pct is None and c.status == "not_set" for c in report.weight_limits.checks)


def test_partial_limits_and_unused_limits(dbs) -> None:
    balance_db, market_db = dbs
    _prices(market_db)
    report = build_portfolio_report(balance_db, market_db, weight_limits={"VOO": "50", "TSLA": "5"})
    assert report.weight_limits.status == "all_within"
    assert {x.ticker: x.status for x in report.weight_limits.checks} == {
        "AAPL": "not_set",
        "VOO": "within",
    }
    assert report.weight_limits.unused_limits == ["TSLA"]


@pytest.mark.parametrize("bad", ["0", "-1", "101", "abc", "NaN"])
def test_invalid_limits_rejected(dbs, bad: str) -> None:
    balance_db, market_db = dbs
    with pytest.raises(ValueError):
        build_portfolio_report(balance_db, market_db, weight_limits={"AAPL": bad})
    with pytest.raises(ValueError):
        build_portfolio_report(balance_db, market_db, default_limit=bad)


def test_missing_price_blocks_completion(dbs) -> None:
    balance_db, market_db = dbs
    set_manual_price(market_db, "AAPL", "100", "2026-11-26")
    report = build_portfolio_report(balance_db, market_db)
    assert report.status == "incomplete"
    assert report.missing_prices == ["VOO"]
    assert report.valuation is None and report.concentration is None
    assert [q.ticker for q in report.prices] == ["AAPL"]


def test_mixed_and_stale_price_dates_are_flagged(dbs) -> None:
    balance_db, market_db = dbs
    _prices(market_db, aapl_date="2026-11-19", voo_date="2026-11-26")
    report = build_portfolio_report(balance_db, market_db)
    assert report.status == "complete" and report.mixed_price_dates
    assert report.price_dates == [date(2026, 11, 19), date(2026, 11, 26)]
    assert report.valuation.as_of == date(2026, 11, 19)
    assert {q.ticker: q.price_date for q in report.prices}["AAPL"] == date(2026, 11, 19)
    assert any("not a same-day snapshot" in n for n in report.notes)
    assert any("before the balance date for: AAPL" in n for n in report.notes)


def test_no_balance_and_cash_only(tmp_path: Path) -> None:
    balance_db = tmp_path / "b.sqlite3"
    market_db = tmp_path / "m.sqlite3"
    initialize_balance_db(balance_db)
    assert build_portfolio_report(balance_db, market_db).status == "no_balance"
    save_balance(
        balance_db,
        BalanceInput.model_validate({**BALANCE, "holdings": [], "cash": "10"}),
        confirm=True,
    )
    report = build_portfolio_report(balance_db, market_db)
    assert report.status == "complete"
    assert report.valuation.cash_weight_pct == Decimal("100.0000")
    assert report.concentration.securities_hhi is None
    assert not market_db.exists()


def test_report_does_not_modify_balance(dbs) -> None:
    from app.services.balance_store import load_balance

    balance_db, market_db = dbs
    before = load_balance(balance_db)
    _prices(market_db)
    build_portfolio_report(balance_db, market_db)
    assert load_balance(balance_db) == before
