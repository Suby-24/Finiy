"""The scheduled command: publishes with a fake provider and prints ratios only (no network)."""

import json

import pytest

from app import report_cli
from app.config import Settings
from app.providers.massive import ProviderError, ProviderNotConfigured
from app.schemas.balance import BalanceInput
from app.services.balance_store import initialize_balance_db, save_balance
from app.services.limits_store import parse_limits, save_limits
from app.services.report_store import list_reports, load_report
from tests.test_api_reports import LAST, FakeProvider
from tests.test_daily_report import build


@pytest.fixture
def cfg(tmp_path, monkeypatch) -> Settings:
    settings = Settings(data_dir=tmp_path / "private")
    monkeypatch.setattr(report_cli, "load_settings", lambda: settings)
    return settings


def _save(cfg) -> None:
    initialize_balance_db(cfg.balance_db)
    data = {
        "currency": "USD",
        "balance_date": "2025-01-02",
        "cash": "98765.43",
        "holdings": [
            {"ticker": "AAA", "quantity": "1234.5", "average_cost": "47.11"},
            {"ticker": "BBB", "quantity": "777", "average_cost": "33.33"},
        ],
    }
    save_balance(cfg.balance_db, BalanceInput.model_validate(data), confirm=True)
    save_limits(cfg.balance_db, parse_limits("5", {}), confirm=True)


def _keys(value) -> set:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    return {k for v in value for k in _keys(v)} if isinstance(value, list) else set()


def test_publishes_and_prints_no_amounts(cfg, capsys) -> None:
    _save(cfg)
    assert report_cli.main(lambda: FakeProvider()) == 0
    out = capsys.readouterr().out
    shown = json.loads(out)
    assert shown["report_date"] == LAST.isoformat() and shown["status"] == "complete"
    saved = load_report(cfg.report_db, LAST)
    a = next(h for h in saved.holdings if h.ticker == "AAA")
    private = [saved.change.total, saved.change.amount, a.impact, a.average_cost]
    private += [a.close, a.peak_close, "98765.43", "1234.5", "777"]
    for value in private:
        assert str(value).lstrip("-") not in out
    assert "$" not in out and "합성" not in out  # no summary sentence, no news titles
    assert {c["kind"] for c in shown["checks"]} == {"limit", "support"}


def test_only_agreed_fields_are_shared() -> None:
    shown = report_cli.shared_summary(build(limits=("5", {})))
    assert _keys(shown) == {
        *("report_date", "previous_date", "status", "holdings", "checks", "notes"),
        *("total_change_pct", "spy_change_pct", "vs_spy_pct_points", "possible_split"),
        *("ticker", "change_pct", "gain_pct", "gain_at_peak_pct", "from_peak_pct"),
        *("peak_date", "missing", "profit_step_pct", "review_selling_one_third"),
        *("kind", "state", "reason", "weight_pct", "limit_pct"),
    }
    a = shown["holdings"][0]
    assert (a["ticker"], a["profit_step_pct"], a["review_selling_one_third"]) == ("AAA", 50, True)


def test_failures_print_a_code_only(cfg, capsys) -> None:
    def code(factory):
        assert report_cli.main(factory) == 1
        return json.loads(capsys.readouterr().out)

    assert code(FakeProvider) == {"error": "no_holdings"}
    _save(cfg)

    def missing():
        raise ProviderNotConfigured("no key")

    assert code(missing) == {"error": "massive_key_missing"}
    broken = FakeProvider(fail={"SPY": ProviderError("HTTP 500")})
    assert code(lambda: broken) == {"error": "massive_unavailable"}
    assert list_reports(cfg.report_db) == []
