"""Handled take-profit steps: storage, API and daily report, on synthetic data (no network)."""

import sqlite3
from decimal import Decimal as D

import pytest

from app.services.balance_store import load_balance
from app.services.limits_store import load_limits
from app.services.profit_marks import handled_steps, mark_step, unmark_step
from tests.api_helpers import ApiClient
from tests.test_daily_report import build, rows, series
from tests.test_sell_review import World, waves


@pytest.fixture
def world(tmp_path) -> World:
    """ABC at +66.67% (step 1) today; the cap of 90% is not reached."""
    world = World(tmp_path / "private")
    world.balance(("ABC", "10", "60"))
    world.limit("90")
    world.recent_bars("ABC", waves(100))
    return world


def stages(world) -> dict:
    return {t: h.stage for t, h in handled_steps(world.cfg.balance_db).items()}


def mark(world, stage=1, ticker="ABC", confirm=True):
    body = {"ticker": ticker, "stage": stage, "confirm": confirm}
    return world.api.post("/api/profit-marks", json=body)


def cancel(world, stage=1, confirm=True):
    path = f"/api/profit-marks/ABC/{stage}"
    return world.api.delete(path, json={"confirm": confirm})


def test_marking_clears_the_step_and_cancelling_restores_it(world) -> None:
    before = load_balance(world.cfg.balance_db), load_limits(world.cfg.balance_db)
    response = mark(world)
    review = response.json()["review"]
    assert response.status_code == 200 and review["opinion"] == "none"
    assert (review["checks"]["profit"]["state"], review["checks"]["profit"]["handled"]) == (
        "clear",
        1,
    )
    assert any(line.startswith("+50% 단계까지 처리함") for line in review["clear"])
    assert "수익률 +66.67%" in review["situation"]
    assert (load_balance(world.cfg.balance_db), load_limits(world.cfg.balance_db)) == before
    review = cancel(world).json()["review"]
    assert review["opinion"] == "trim_review" and review["checks"]["profit"]["handled"] == 0
    assert cancel(world).status_code == 404


def test_stays_quiet_after_a_dip_and_returns_at_the_next_step(world) -> None:
    mark(world)
    world.recent_bars("ABC", waves(85))
    world.recent_bars("ABC", waves(100))
    assert world.review("ABC", None)["checks"]["profit"]["state"] == "clear"
    world.recent_bars("ABC", waves(125))
    profit = world.review("ABC", None)["checks"]["profit"]
    assert (profit["state"], profit["stage"], profit["handled"]) == ("hit", 2, 1)


def test_cancelling_a_higher_step_keeps_the_lower_one(world) -> None:
    mark(world)
    world.recent_bars("ABC", waves(125))
    assert mark(world, 2).status_code == 200 and stages(world) == {"ABC": 2}
    cancel(world, 2)
    assert stages(world) == {"ABC": 1}


def test_a_new_average_cost_starts_over_but_the_same_value_does_not(world) -> None:
    mark(world)
    world.balance(("ABC", "7", "60.00"))  # sold a third; same cost written differently
    assert stages(world) == {"ABC": 1}
    world.balance(("ABC", "9", "61"))
    assert stages(world) == {}
    world.balance(("XYZ", "9", "60"))
    assert stages(world) == {}


def test_wrong_step_ticker_or_confirmation_changes_nothing(world) -> None:
    assert mark(world, 2).json()["error"]["code"] == "stale_step"
    assert mark(world, ticker="XYZ").status_code == 409
    assert mark(world, ticker="../x").status_code == 422
    assert mark(world, 0).status_code == 422
    for bad in (False, 1, "true"):
        assert mark(world, confirm=bad).status_code == 422
        assert cancel(world, confirm=bad).status_code == 422
    foreign = {"ticker": "ABC", "stage": 1, "confirm": True}
    response = world.api.post("/api/profit-marks", json=foreign, origin="https://evil.example")
    assert response.status_code == 403
    assert stages(world) == {}
    with pytest.raises(PermissionError):
        mark_step(world.cfg.balance_db, "ABC", 1)
    with pytest.raises(PermissionError):
        unmark_step(world.cfg.balance_db, "ABC", 1)


def test_an_old_price_cannot_be_marked(world) -> None:
    world.bars("ABC", waves(100))  # ends in January 2026
    assert mark(world).status_code == 409


def test_demo_is_refused(tmp_path) -> None:
    demo = ApiClient(tmp_path / "demo", demo=True)
    body = {"ticker": "ABC", "stage": 1, "confirm": True}
    assert demo.post("/api/profit-marks", json=body).json()["error"]["code"] == "demo_mode"


def test_backs_up_before_a_change_only(world) -> None:
    folder = world.cfg.balance_db.parent / "backups"
    old = set(folder.iterdir())
    mark(world)
    [backup] = set(folder.iterdir()) - old
    with sqlite3.connect(backup) as connection:
        names = {r[0] for r in connection.execute("SELECT name FROM sqlite_master")}
    assert "holdings" in names and "profit_marks" not in names
    mark(world)  # already marked: nothing to save
    assert len(set(folder.iterdir()) - old) == 1


def test_database_without_the_table_or_missing(tmp_path, world) -> None:
    assert handled_steps(world.cfg.balance_db) == {}
    assert handled_steps(tmp_path / "none.sqlite3") == {}
    assert unmark_step(world.cfg.balance_db, "ABC", 1, confirm=True) is False


def test_daily_report_does_not_repeat_a_handled_step() -> None:
    def report(close, previous=None, **kw):
        bars = {"SPY": series("SPY", ["1", "1"]), "AAA": series("AAA", ["100", close])}
        return build([("AAA", "1", "100")], bars, previous=previous, **kw)

    first = report("155")
    dipped = report("140", previous=first)
    assert rows(report("155", previous=dipped))["AAA"].stage_new is True
    handled = rows(report("155", previous=dipped, handled={"AAA": 1}))["AAA"]
    assert (handled.stage, handled.stage_new) == (1, False)
    assert rows(report("210", previous=dipped, handled={"AAA": 1}))["AAA"].stage_new is True
    assert report("155", previous=dipped, handled={}) == report("155", previous=dipped)


def test_published_report_uses_the_marks(world, monkeypatch) -> None:
    from app.services import report_publish

    seen = {}

    def capture(*args, **kw):
        seen.update(kw["handled"])
        raise RuntimeError("stop")

    monkeypatch.setattr(report_publish, "build_daily_report", capture)
    mark(world)
    from tests.test_api_reports import FakeProvider

    with pytest.raises(RuntimeError, match="stop"):
        report_publish.publish_daily_report(
            world.cfg, FakeProvider(), ["ABC"], record=lambda cfg, tickers: {}
        )
    assert seen == {"ABC": 1}


def test_review_and_daily_report_agree_on_the_rate(world) -> None:
    bars = {
        "SPY": series("SPY", ["1", "1"]),
        "ABC": series("ABC", ["100", "100"]),
    }
    row = rows(build([("ABC", "10", "60")], bars))["ABC"]
    profit = world.review("ABC", None)["checks"]["profit"]
    assert (row.pnl_pct, row.stage) == (D(profit["pnl_pct"]), profit["stage"])
