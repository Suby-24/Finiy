"""Synthetic, local-only checks for the combined screen."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.services.combined import summarize
from app.services.daily_bars import replace_bars
from app.services.financial_parser import parse
from app.services.financial_store import save
from app.services.market_cache import initialize_market_db, set_manual_price
from app.services.signal_score import score_signal
from tests.api_helpers import ApiClient
from tests.test_fair_value import inputs, quarter
from tests.test_financials import sample
from tests.test_signal_score import make_bars, wave


def summary(
    quality="75.0",
    buy="buy_candidate",
    sell="none",
    held=False,
    filed="2025-02-01",
    position="above",
    income=("1", "2"),
    cash=("2", "3"),
):
    bars = make_bars("ABC", wave(306))
    day = bars[-1].bar_date
    signal = score_signal(bars, bars, day).model_copy(
        update=dict(buy_verdict=buy, sell_verdict=sell, as_of=date(2025, 2, 1))
    )
    financial = dict(
        years=[
            dict(
                end=f"{2024 - i}-12-31",
                values=dict(operating_income=income[i]),
                metrics=dict(fcf=cash[i]),
            )
            for i in range(2)
        ],
        score=dict(quality=dict(score=quality, held_reasons=[]), price=dict(score="10")),
        fair_value=dict(position={"place": position}, reason=None, warnings=[]),
        warnings=[],
    )
    return summarize(financial, signal, filed, held)


@pytest.mark.parametrize(
    "quality,expected",
    [("74.9", "observe"), ("75.0", "review"), ("75.1", "review"), (None, "quality_missing")],
)
def test_quality(quality, expected):
    result = summary(quality)
    assert result["verdict"] == expected
    assert result["buy"] == "buy_candidate"


@pytest.mark.parametrize("position", ["above", "below", "inside", None])
def test_price_never_blocks_entry(position):
    assert summary(position=position)["verdict"] == "review"


@pytest.mark.parametrize(
    "buy,expected", [("watch", "watch"), ("none", "wait"), (None, "signal_missing")]
)
def test_preserve_verdict(buy, expected):
    assert summary(buy=buy)["verdict"] == expected


def test_conflict_and_holding():
    r = summary(sell="sell_review")
    assert r["verdict"] == "conflict" and r["sell"] is None
    assert summary(buy="watch", sell="sell_review")["sell"] is None
    h = summary(held=True, sell="sell_review")
    assert h["verdict"] == "held" and h["sell"] == "sell_review"


def test_alerts_only():
    r = summary(income=("-1", "0"), cash=("-2", "-1"))
    assert len(r["warnings"]) == 2 and r["verdict"] == "review"
    assert summary(income=("-1", "-2"), cash=("-1", "0"))["warnings"] == []
    assert summary(held=True, income=("-1", "1"), cash=("-2", "-1"))["sell"] == "none"
    assert "부족" in summary(cash=(None, "-1"))["warnings"][0]


def test_no_data_and_invalid_ticker(tmp_path):
    api = ApiClient(tmp_path)
    assert api.get("/api/financials/1bad/combined").status_code == 422
    body = api.get("/api/financials/abc/combined").json()
    assert body["ticker"] == "ABC" and body["candidate"] is None
    assert body["position"] is None and body["buy"] is None
    assert not api.settings.balance_db.exists()


def test_close_and_filing_dates(tmp_path):
    api = ApiClient(tmp_path)
    cfg = api.settings
    initialize_market_db(cfg.market_db)
    set_manual_price(cfg.market_db, "ABC", "1", "2025-04-01")
    data = parse("ABC", *sample())
    data["fair_value_inputs"] = inputs(
        latest={"end": "2024-12-31", "filed": "2025-02-01"},
        quarter=quarter(end="2025-03-31", filed="2025-05-01"),
    )
    save(cfg.financial_db, data)
    path = "/api/financials/ABC"
    assert api.get(path + "/combined").json()["position"] is None
    for ticker in ["SPY", "ABC"]:
        bars = make_bars(ticker, wave(400))
        bars = [b for b in bars if b.bar_date <= date(2025, 4, 30)]
        replace_bars(
            cfg.market_db, ticker, bars, bars[0].bar_date, bars[-1].bar_date, datetime.now(UTC)
        )
    report = api.get(path + "/combined").json()
    assert report["verdict"] == "before_filing" and report["position"] is None
    assert report["price_score"] is None and report["price_range"] is None
    data["fair_value_inputs"]["quarter"]["filed"] = "2025-04-30"
    save(cfg.financial_db, data)
    report = api.get(path + "/combined").json()
    assert report["as_of"] == report["filed"] == "2025-04-30"
    assert Decimal(report["close"]) == bars[-1].close and report["position"] == "above"
    alone = api.get(path).json()  # the bar is newer than the stored price
    assert Decimal(alone["price"]) == bars[-1].close and alone["price_source"] == "daily_bar"
