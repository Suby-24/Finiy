"""Extraction from synthetic SEC facts, and the report and refresh path around it."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.config import Settings
from app.providers import sec_edgar
from app.schemas.chart import DailyBar
from app.services import financial_report
from app.services.daily_bars import replace_bars
from app.services.fair_value import REASONS
from app.services.fair_value_inputs import extract
from app.services.financial_parser import parse
from app.services.financial_store import load, save
from app.services.market_cache import initialize_market_db, latest_price, set_manual_price
from tests.api_helpers import ApiClient

ANNUAL = {
    "Revenues": 1000,
    "NetIncomeLoss": 150,
    "OperatingIncomeLoss": 200,
    "IncomeTaxExpenseBenefit": 50,
    "DepreciationDepletionAndAmortization": 40,
    "NetCashProvidedByUsedInOperatingActivities": 200,
    "PaymentsToAcquirePropertyPlantAndEquipment": 40,
}
LAST = date.today().year - 1


class Filings:
    """Six annual reports, plus a 10-Q when asked."""

    def __init__(self):
        self.gaap = {}
        self.recent = {
            k: []
            for k in ("form", "reportDate", "filingDate", "primaryDocument", "accessionNumber")
        }
        for y in range(LAST - 5, LAST + 1):
            acc, end, filed = f"0000000123-{y % 100:02}-000001", f"{y}-12-31", f"{y + 1}-01-02"
            for k, v in zip(self.recent, ["10-K", end, filed, "a.htm", acc], strict=True):
                self.recent[k].append(v)
            for tag, value in ANNUAL.items():
                self.add(tag, value, end, acc, filed, f"{y}-01-01")
            self.add("EarningsPerShareDiluted", "1.5", end, acc, filed, f"{y}-01-01", "USD/shares")
            self.add(
                "WeightedAverageNumberOfDilutedSharesOutstanding",
                100,
                end,
                acc,
                filed,
                f"{y}-01-01",
                "shares",
            )
            self.add("StockholdersEquity", 500, end, acc, filed)
            self.add("Assets", 900, end, acc, filed)
        self.acc, self.end, self.filed = acc, end, filed

    def add(self, tag, value, end, acc, filed, start=None, unit="USD", form="10-K"):
        fact = dict(form=form, end=end, accn=acc, filed=filed, val=D(str(value)))
        if start:
            fact["start"] = start
        self.gaap.setdefault(tag, {"units": {}})["units"].setdefault(unit, []).append(fact)

    def replace(self, tag, value, unit="USD"):
        rows = self.gaap[tag]["units"][unit]
        for row in rows:
            if row["accn"] == self.acc:
                row["val"] = D(str(value))

    def add_quarter(self, skip=(), now=60, before=50):
        y, acc, filed = LAST + 1, "0000000123-99-000002", f"{LAST + 1}-05-01"
        for tag in ANNUAL:
            if tag not in skip:
                for value, x in ((now, y), (before, y - 1)):
                    self.add(tag, value, f"{x}-03-31", acc, filed, f"{x}-01-01", form="10-Q")
        self.add(
            "WeightedAverageNumberOfDilutedSharesOutstanding",
            "0.11",
            f"{y}-03-31",
            acc,
            filed,
            f"{y}-01-01",
            "shares",
            "10-Q",
        )

    def meta(self):
        return dict(
            name="Example",
            cik="123",
            sic="3571",
            tickers=["ABC"],
            filings={"recent": self.recent},
        )

    def facts(self):
        return {"cik": 123, "facts": {"us-gaap": self.gaap}}

    def parsed(self):
        return parse("ABC", self.meta(), self.facts())

    def inputs(self):
        return extract(3571, self.facts(), self.parsed()["years"])


def test_annual_values():
    found = Filings().inputs()
    row = found["years"][0]
    assert len(found["years"]) == 6 and found["quarter"] is None
    assert (row["revenue"], row["operating_income"], row["shares"]) == ("1000", "200", "100")
    assert row["interest"] is None and row["amortization"] is None
    assert found["balance"] == dict(equity="500", debt=None, goodwill=None, intangibles=None)


def test_quarter_change():
    source = Filings()
    source.add_quarter()
    quarter = source.inputs()["quarter"]
    assert quarter["complete"] and quarter["end"] == f"{LAST + 1}-03-31"
    assert quarter["net_income"] == quarter["capex"] == "10"
    assert quarter["interest"] is None
    assert D(quarter["shares"]) == 110  # filed in thousands


def test_incomplete_quarter():
    source = Filings()
    source.add_quarter(skip=("PaymentsToAcquirePropertyPlantAndEquipment",))
    quarter = source.inputs()["quarter"]
    assert not quarter["complete"] and quarter["capex"] is None
    # Last year's comparative is missing.
    source = Filings()
    source.add_quarter()
    rows = source.gaap["OperatingIncomeLoss"]["units"]["USD"]
    rows[:] = [r for r in rows if r["end"] != f"{LAST}-03-31"]
    assert not source.inputs()["quarter"]["complete"]


def test_conflicting_values_are_missing():
    source = Filings()
    source.add("OperatingIncomeLoss", 7, source.end, source.acc, source.filed, f"{LAST}-01-01")
    assert source.inputs()["years"][0]["operating_income"] is None


def test_total_revenue_wins():
    source = Filings()
    tag = "RevenueFromContractWithCustomerExcludingAssessedTax"
    source.add(tag, 900, source.end, source.acc, source.filed, f"{LAST}-01-01")
    assert source.inputs()["years"][0]["revenue"] == "1000"


def test_share_units_follow_eps():
    tag = "WeightedAverageNumberOfDilutedSharesOutstanding"
    source = Filings()
    source.replace(tag, "0.1", "shares")
    assert D(source.inputs()["years"][0]["shares"]) == 100
    source.replace(tag, 20, "shares")
    assert source.inputs()["years"][0]["shares"] is None


@pytest.mark.parametrize(
    ("tags", "debt"),
    [
        ({"DebtLongtermAndShorttermCombinedAmount": 70, "LongTermDebt": 60}, "70"),
        ({"LongTermDebt": 60, "LongTermDebtNoncurrent": 50}, "60"),
        ({"LongTermDebtNoncurrent": 50, "LongTermDebtCurrent": 5}, "55"),
        ({"LongTermDebtAndCapitalLeaseObligations": 40, "DebtCurrent": 3}, "43"),
    ],
)
def test_debt_priority(tags, debt):
    source = Filings()
    for tag, value in tags.items():
        source.add(tag, value, source.end, source.acc, source.filed)
    assert source.inputs()["balance"]["debt"] == debt


def test_intangibles_priority_and_later_amortization():
    source = Filings()
    source.add("FiniteLivedIntangibleAssetsNet", 5, source.end, source.acc, source.filed)
    source.add("IntangibleAssetsNetExcludingGoodwill", 9, source.end, source.acc, source.filed)
    older = f"{LAST - 1}-12-31"
    tag = "AmortizationOfIntangibleAssets"
    source.add(tag, 12, older, source.acc, source.filed, f"{LAST - 1}-01-01")
    found = source.inputs()
    assert found["balance"]["intangibles"] == "9"
    assert [y["amortization"] for y in found["years"][:2]] == [None, "12"]


def stored(tmp_path, source, **changes):
    cfg = Settings(data_dir=tmp_path, demo=False)
    data = source.parsed()
    data["fair_value_inputs"] = source.inputs()
    save(cfg.financial_db, data | changes)
    initialize_market_db(cfg.market_db)
    return cfg


def test_report(tmp_path):
    cfg = stored(tmp_path, Filings())
    result = financial_report.report(cfg, "ABC")
    assert "fair_value_inputs" not in result and result["score"]
    value = result["fair_value"]
    assert value["status"] == "ok" and value["price"] is value["market"] is None

    today = datetime.now(UTC).date()
    set_manual_price(cfg.market_db, "ABC", "40", (today - timedelta(days=1)).isoformat())
    stored_bars = bars(today)
    first, last = stored_bars[0].bar_date, stored_bars[-1].bar_date
    replace_bars(cfg.market_db, "ABC", stored_bars, first, last, datetime.now(UTC))
    value = financial_report.report(cfg, "ABC")["fair_value"]
    assert value["price"] == "40" and value["expectation"] and value["position"]
    assert set(value["market"]) == {"as_of", "support", "resistance"}


def bars(today):
    first = today - timedelta(days=60)
    return [
        DailyBar(
            ticker="ABC",
            bar_date=first + timedelta(days=i),
            open=D(20),
            high=D(21),
            low=D(19),
            close=D(20),
            volume=D(100),
        )
        for i in range(55)
    ]


def with_bars(cfg, last):
    """Synthetic bars closing at 20, the last one on `last`."""
    found = bars(last + timedelta(days=6))
    assert found[-1].bar_date == last
    replace_bars(cfg.market_db, "ABC", found, found[0].bar_date, last, datetime.now(UTC))


@pytest.mark.parametrize(
    ("price_age", "bar_age", "price", "source"),
    [
        (None, 2, "20", "daily_bar"),
        (400, 2, "20", "daily_bar"),
        (30, 2, "20", "daily_bar"),
        (1, 2, "40", "manual"),
        (2, 2, "40", "manual"),  # same day: the user's own price stays
        (1, None, "40", "manual"),
        (None, None, None, None),
    ],
)
def test_newer_price_is_used(tmp_path, price_age, bar_age, price, source):
    cfg = stored(tmp_path, Filings())
    today = datetime.now(UTC).date()
    if price_age is not None:
        day = (today - timedelta(days=price_age)).isoformat()
        set_manual_price(cfg.market_db, "ABC", "40", day)
    if bar_age is not None:
        with_bars(cfg, today - timedelta(days=bar_age))
    before = latest_price(cfg.market_db, "ABC")
    result = financial_report.report(cfg, "ABC")
    assert (result["price"], result["price_source"]) == (price, source)
    assert result["fair_value"]["price"] == price
    assert (result["years"][0]["metrics"]["per"] is None) == (price is None)
    assert any("일봉이 없어" in w for w in result["warnings"]) == (price is None)
    assert latest_price(cfg.market_db, "ABC") == before  # bars never become a stored price


def test_bar_close_keeps_price_rules(tmp_path):
    today = datetime.now(UTC).date()
    cfg = stored(tmp_path / "old", Filings())
    with_bars(cfg, date(LAST, 6, 30))
    result = financial_report.report(cfg, "ABC")
    assert result["years"][0]["metrics"]["per"] is result["fair_value"]["price"] is None
    assert any("공시일보다" in w for w in result["warnings"])

    cfg = stored(tmp_path / "week", Filings())
    with_bars(cfg, today - timedelta(days=9))
    result = financial_report.report(cfg, "ABC")
    assert result["years"][0]["metrics"]["per"] and any("7일" in w for w in result["warnings"])

    for name, changes in (
        ("classes", {"multiple_classes": True}),
        ("split", {"splits": [f"{LAST + 1}-01-15"]}),
    ):
        cfg = stored(tmp_path / name, Filings(), **changes)
        with_bars(cfg, today - timedelta(days=2))
        result = financial_report.report(cfg, "ABC")
        assert result["years"][0]["metrics"]["per"] is result["fair_value"]["range"] is None


def test_report_holds(tmp_path):
    source = Filings()
    cfg = Settings(data_dir=tmp_path, demo=False)
    save(cfg.financial_db, source.parsed())  # stored before these figures existed
    before = financial_report.report(cfg, "ABC")
    assert before["fair_value"]["reason"] == REASONS["refresh"]
    for name, changes in (
        ("classes", {"multiple_classes": True}),
        ("split", {"splits": [f"{LAST + 1}-01-15"]}),
    ):
        cfg = stored(tmp_path / name, source, **changes)
        value = financial_report.report(cfg, "ABC")["fair_value"]
        assert value["reason"] == REASONS["shares"] and value["range"] is None
        assert load(cfg.financial_db, "ABC")["fair_value_inputs"]


def test_old_price_is_not_compared(tmp_path):
    cfg = stored(tmp_path, Filings())
    set_manual_price(cfg.market_db, "ABC", "40", f"{LAST}-06-30")
    value = financial_report.report(cfg, "ABC")["fair_value"]
    assert value["range"] and value["price"] is value["expectation"] is None
    assert any("오래되어" in w for w in value["warnings"])


def test_refresh_stores_inputs(tmp_path, monkeypatch):
    api = ApiClient(tmp_path)
    source = Filings()
    monkeypatch.setenv("SEC_CONTACT_EMAIL", "test@example.invalid")
    monkeypatch.setattr(sec_edgar, "fetch", lambda t: (source.meta(), source.facts()))
    job = api.post("/api/financials/refresh", json={"ticker": "ABC"}).json()["job"]
    assert api.app.state.jobs.wait(job["id"])["status"] == "succeeded"
    assert api.get("/api/financials/ABC").json()["fair_value"]["status"] == "ok"


def annual(operating, cash, growth="10"):
    return {
        "end": "2025-12-31",
        "values": {"operating_income": operating},
        "metrics": {"fcf": cash, "revenue_growth": growth},
    }


@pytest.mark.parametrize(
    ("operating", "cash", "reason", "verdict"),
    [
        ("10", "5", "refresh", "earning_cash"),
        ("10", "-5", "refresh", "earning_no_cash"),
        ("10", "0", "missing", "earning_no_cash"),
        ("10", None, "missing", "earning"),
        ("0", "5", "refresh", "losing"),
        (None, "5", "missing", None),
        ("10", "5", "loss", "losing"),  # later quarters turned to a loss
        ("10", "5", "cycle", "cycle"),
    ],
)
def test_finances_verdict(operating, cash, reason, verdict):
    years = [annual(operating, cash), annual("-1", None)]
    found = financial_report._finances(years, REASONS[reason])
    assert found["verdict"] == verdict
    assert found["operating"] == {
        "good": int(operating == "10"),
        "years": 1 + (operating is not None),
    }
    assert found["cash"]["years"] == (cash is not None)


def test_finances_only_when_price_is_not_interpreted(tmp_path):
    cfg = stored(tmp_path, Filings())
    assert financial_report.report(cfg, "ABC")["fair_value"]["finances"] is None
    cfg = stored(tmp_path, Filings(), multiple_classes=True)
    value = financial_report.report(cfg, "ABC")["fair_value"]
    assert value["finances"]["verdict"] == "earning_cash"
    assert value["checks"] and value["margin"]
    assert value["basis"] is None and value["other"] is None  # nothing per share
