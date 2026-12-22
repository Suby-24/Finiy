"""Forward record storage and evaluation. Synthetic bars only, not real prices."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path

from app import history_cli
from app.config import load_settings
from app.services.daily_bars import replace_bars
from app.services.forward_record import build_record, summarize
from app.services.market_cache import initialize_market_db
from app.services.signal_score import DEFAULT_WEIGHTS
from app.services.signal_store import initialize_signal_db, iso_week, load_forward, save_forward
from tests.test_signal_score import make_bars, wave

NOW = datetime(2026, 12, 7, 15, tzinfo=UTC)


def test_build_record_uses_current_default_weights() -> None:
    bars = make_bars("XYZ", wave(306))
    record = build_record(bars, make_bars("SPY", wave(306)), NOW)
    assert record["ticker"] == "XYZ" and record["iso_week"] == iso_week(bars[-1].bar_date)
    assert json.loads(record["weights"]) == DEFAULT_WEIGHTS
    assert record["buy_score"] is not None and record["reason"] is None
    no_spy = build_record(bars, [], NOW)
    assert no_spy["buy_score"] is None and no_spy["reason"] == "no_benchmark"


def test_a_scored_week_is_never_overwritten(tmp_path: Path) -> None:
    db = tmp_path / "signal.sqlite3"
    initialize_signal_db(db)
    bars, spy = make_bars("XYZ", wave(306)), make_bars("SPY", wave(306))
    assert save_forward(db, build_record(bars, [], NOW))  # unscored first
    assert save_forward(db, build_record(bars, spy, NOW))  # replaces the unscored row
    assert not save_forward(db, build_record(bars, spy, NOW + timedelta(hours=1)))
    rows = load_forward(db)
    assert len(rows) == 1 and rows[0]["buy_score"] is not None
    assert rows[0]["recorded_at"] == NOW.isoformat()


def test_summarize_evaluates_only_finished_horizons() -> None:
    bars = make_bars("XYZ", wave(400))
    spy = make_bars("SPY", [100] * 400)  # flat SPY: excess = own return
    start = bars[-40]  # about 8 weeks before the last bar
    record = {
        "ticker": "XYZ",
        "as_of": start.bar_date.isoformat(),
        "buy_score": "75.0",
        "weights": json.dumps(DEFAULT_WEIGHTS),
    }
    unscored = {**record, "buy_score": None}
    summary = summarize([record, unscored], {"XYZ": bars}, spy)
    assert (summary.records, summary.scored) == (2, 1)
    four, thirteen = summary.horizons["4w"], summary.horizons["13w"]
    assert (four.evaluated, four.pending) == (1, 0)
    assert (thirteen.evaluated, thirteen.pending) == (0, 1)
    end = next(b for b in reversed(bars) if b.bar_date <= start.bar_date + timedelta(days=28))
    expected = (end.close / start.close - 1) * 100
    assert four.stats["high"].mean == expected.quantize(D("0.01"))
    assert four.spread.verdict == "few_samples"
    assert [w.as_dict() for w in summary.weights_used] == [DEFAULT_WEIGHTS]


def test_cli_forward_shows_evaluated_and_pending(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("FINIY_DATA_DIR", str(tmp_path / "private"))
    monkeypatch.delenv("FINIY_DEMO", raising=False)
    assert history_cli.main(["forward"]) == 0
    assert "No forward records yet" in capsys.readouterr().out

    cfg = load_settings()
    initialize_market_db(cfg.market_db)
    initialize_signal_db(cfg.signal_db)
    bars, spy = make_bars("AAA", wave(306)), make_bars("SPY", wave(306))
    for ticker, rows in (("AAA", bars), ("SPY", spy)):
        replace_bars(
            cfg.market_db, ticker, rows, rows[0].bar_date, rows[-1].bar_date, datetime.now(UTC)
        )
    save_forward(cfg.signal_db, build_record(bars[:276], spy[:276], datetime.now(UTC)))
    assert history_cli.main(["forward"]) == 0
    out = capsys.readouterr().out
    assert "Records 1 (scored 1)" in out and "Weights 0/0/0/30/70" in out
    assert "4w: evaluated 1, pending 0" in out and "13w: evaluated 0, pending 1" in out
