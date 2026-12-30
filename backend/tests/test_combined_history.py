"""Synthetic annual filings, timing and execution checks."""

from datetime import date, timedelta
from decimal import Decimal as D
from types import SimpleNamespace

from app import compare_combined as cc
from app.services import financial_history as fh
from app.services.trade_sim import Signal, simulate
from tests.test_financials import sample
from tests.test_trade_sim import cfg, flat, market


def raw():
    meta, facts = sample()
    recent = meta["filings"]["recent"]
    dates = dict(zip(recent["accessionNumber"], recent["filingDate"], strict=True))
    for entry in facts["facts"]["us-gaap"].values():
        for rows in entry["units"].values():
            for row in rows:
                row["filed"] = dates[row["accn"]]
    return dict(facts, entityName="Example")


def test_no_future_comparatives_or_amendment():
    data = raw()
    old = list(fh.snapshots("ABC", data))
    assert len(old) == 6 and old[1][-1]["score"] is None and old[-1][-1]["score"] is not None
    units = data["facts"]["us-gaap"]["EarningsPerShareDiluted"]["units"]["USD/shares"]
    units.extend(
        [
            dict(units[0], filed="2028-02-01", accn="0000000123-28-000001", val=999),
            dict(units[0], form="10-K/A", val=888),
        ]
    )
    assert list(fh.snapshots("ABC", data))[:6] == old


def test_future_period_removed():
    data = raw()
    for entry in data["facts"]["us-gaap"].values():
        for rows in entry["units"].values():
            rows.append(dict(rows[-1], start="2030-01-01", end="2030-12-31"))
    assert list(fh.filings(data))[-1][2] == "2024-12-31"


def test_release_and_expiry(tmp_path):
    import gzip
    import json

    with gzip.open(tmp_path / "ABC.json.gz", "wt") as file:
        json.dump(raw(), file)
    filed = date(2025, 2, 1)
    records = fh.build(
        tmp_path / "test.db",
        tmp_path,
        ["ABC"],
        [date(2024, 3, 1), filed, filed + timedelta(days=2)],
    )["ABC"]
    assert records[-1][0] == date(2025, 2, 3)
    end = date(2024, 12, 31)
    r = records[-1:]
    assert fh.at(r, filed) is None
    assert fh.at(r, end + timedelta(days=460)) is not None
    assert fh.at(r, end + timedelta(days=461)) is None
    r.append((date(2025, 3, 1), None, None))
    assert fh.at(r, date(2025, 3, 2)) is None


def test_trace_does_not_change_trading():
    m = market({"ABC": flat("ABC", 4)}, 4, {0: [Signal("ABC", D(80), True)]})
    config = cfg(cost_pct=D(".1"))
    trace = {}
    actual = simulate(m, config, trace=trace)
    assert actual == simulate(m, config)
    assert trace["fees"] == D("99.95")
    assert trace["curve"][-1][1] == actual.final_equity == D("99900.05")


def test_annual_uses_last_close_and_keeps_cash(monkeypatch):
    prior = date(2019, 12, 31)
    days = [prior, cc.START, cc.END]
    m = SimpleNamespace(
        calendar=days[1:],
        spy_close=dict.fromkeys(days, 100),
        bars={"ABC": flat("ABC", 3)},
        index={"ABC": dict(zip(days, range(3), strict=True))},
    )
    monkeypatch.setattr(cc.h, "is_liquid", lambda *args: True)
    values = {"ABC": [(prior, prior, "75"), (cc.START, prior, "0")]}
    trace, legs = cc.annual(m, ["ABC"], values, D(0))
    assert legs[0] == (prior, cc.START, "ABC", "buy", 5000)
    assert trace["exposure"][0] == D(".05")
    assert trace["curve"][-1][1] == 100000
