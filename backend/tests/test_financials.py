import json
from decimal import Decimal as D

import pytest

from app.providers import sec_edgar
from app.services.financial_metrics import compute
from app.services.financial_parser import INSTANT, TAGS, parse
from tests.api_helpers import ApiClient
from tests.test_chat import FakeGemini, call, chat, use


def sample():
    recent = {
        k: [] for k in ("form", "reportDate", "filingDate", "primaryDocument", "accessionNumber")
    }
    meta = {
        "name": "Example",
        "cik": "123",
        "tickers": ["ABC"],
        "filings": {"recent": recent},
        "sic": "3571",
    }
    gaap = {}
    for year in range(2019, 2025):
        end = f"{year}-12-31"
        acc = f"0000000123-{year % 100}-000001"
        for k, v in zip(recent, ["10-K", end, f"{year + 1}-02-01", "annual.htm", acc], strict=True):
            recent[k].append(v)
        for key, tags in TAGS.items():
            unit = {"shares_outstanding": "shares", "diluted_eps": "USD/shares"}.get(key, "USD")
            fact = dict(form="10-K", end=end, accn=acc, val=year)
            if key not in INSTANT:
                fact["start"] = f"{year}-01-01"
            gaap.setdefault(tags.split()[0], {"units": {unit: []}})["units"][unit].append(fact)
    return meta, {"cik": 123, "facts": {"us-gaap": gaap}}


def test_metrics():
    y = dict(
        end="2024-12-31",
        values=dict(
            revenue=120,
            operating_income=30,
            diluted_eps=5,
            net_income=20,
            equity=110,
            total_assets=165,
            total_liabilities=55,
            current_assets=80,
            current_liabilities=40,
            operating_cash_flow=40,
            capex=10,
            shares_outstanding=11,
        ),
    )
    prev = dict(
        end="2023-12-31",
        values=dict(revenue=100, operating_income=20, diluted_eps=4, equity=90, total_assets=155),
    )
    metrics, _ = compute(y, prev, D(30))
    assert metrics == dict(
        revenue_growth="20.00",
        operating_income_growth="50.00",
        diluted_eps_growth="25.00",
        operating_margin="25.00",
        roe="20.00",
        roa="12.50",
        debt_ratio="50.00",
        current_ratio="200.00",
        fcf="30.00",
        fcf_margin="25.00",
        per="6.00",
        pbr="3.00",
        p_fcf="11.00",
    )
    y["values"].update(equity=-1, diluted_eps=-2, capex=50, current_liabilities=0)
    values, states = compute(y, prev, D(30))
    assert all(
        values[k] is None for k in ["roe", "debt_ratio", "current_ratio", "per", "pbr", "p_fcf"]
    )
    assert states["diluted_eps_growth"] == "적자 전환"


def test_conflicts_and_period():
    meta, facts = sample()
    items = facts["facts"]["us-gaap"]["OperatingIncomeLoss"]["units"]["USD"]
    items.append(dict(items[-1], start="2024-10-01", val=8000))
    assert parse("ABC", meta, facts)["years"][0]["values"]["operating_income"] == "2024"
    items.append(dict(items[-2], val=99))
    row = parse("ABC", meta, facts)["years"][0]
    assert row["values"]["operating_income"] is None and row["issues"]


def test_manual_only_and_persistence(tmp_path, monkeypatch):
    api = ApiClient(tmp_path)
    monkeypatch.setenv("SEC_CONTACT_EMAIL", "test@example.invalid")
    calls = []
    monkeypatch.setattr(sec_edgar, "fetch", lambda t: calls.append(t) or sample())
    assert api.get("/api/financials/ABC").json() is None
    for payload in [
        {},
        {"tickers": ["ABC"]},
        {"ticker": "../abc"},
        {"ticker": "ABC", "force": True},
    ]:
        assert api.post("/api/financials/refresh", json=payload).status_code == 422
    assert not calls

    def refresh():
        j = api.post("/api/financials/refresh", json={"ticker": "abc"}).json()["job"]
        return api.app.state.jobs.wait(j["id"])["status"]

    assert refresh() == "succeeded" and calls == ["ABC"]
    data = ApiClient(tmp_path).get("/api/financials/ABC").json()
    assert len(data["years"]) == 5 and len(data["years"][0]["values"]) == 19
    assert data["years"][-1]["metrics"]["revenue_growth"] == "0.05"
    assert data["years"][0]["metrics"]["per"] is None
    monkeypatch.setattr(sec_edgar, "fetch", lambda t: ({}, {}))
    assert refresh() == "failed"
    assert api.get("/api/financials/ABC").json() == data
    assert (
        ApiClient(tmp_path / "demo", True)
        .post("/api/financials/refresh", json={"ticker": "ABC"})
        .status_code
        == 403
    )


def test_chat_confirmation(tmp_path, monkeypatch):
    api = ApiClient(tmp_path)
    monkeypatch.setenv("SEC_CONTACT_EMAIL", "test@example.invalid")
    calls = []
    monkeypatch.setattr(sec_edgar, "fetch", lambda t: calls.append(t) or sample())
    fake = use(
        api,
        FakeGemini(
            {"steps": [call("refresh_financials", ticker="ABC")]},
            {
                "steps": [
                    call("get_financial_report", ticker="ABC"),
                    call("get_financials", ticker="ABC"),
                ]
            },
            {"steps": []},
        ),
    )
    pending = chat(api, "ABC 재무 갱신").json()["pending"][0]
    assert not calls and "ABC" in pending["label"]
    job = api.post(
        "/api/chat/confirm", json={"action_id": pending["action_id"], "confirm": True}
    ).json()["job"]
    assert api.app.state.jobs.wait(job["id"])["status"] == "succeeded"
    assert calls == ["ABC"]
    assert len(chat(api, "ABC 재무를 자세히 알려줘").json()["results"]) == 2
    assert "annual.htm" not in json.dumps(fake.sent)


def test_provider(monkeypatch):
    meta, facts = sample()
    payloads = iter([{"0": {"ticker": "ABC", "cik_str": 123}}, meta, facts])
    monkeypatch.setattr(sec_edgar, "_get", lambda url: next(payloads))
    assert sec_edgar.fetch("ABC") == (meta, facts)
    monkeypatch.delenv("SEC_CONTACT_EMAIL", raising=False)
    with pytest.raises(ValueError):
        sec_edgar.contact()
