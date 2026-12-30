"""Synthetic data only; expected values follow docs/done/financial-score-draft.md."""

import json
from decimal import Decimal as D

import pytest

from app.config import Settings
from app.services import financial_report
from app.services.financial_metrics import compute
from app.services.financial_parser import parse
from app.services.financial_score import RULES, interpolate, score
from app.services.financial_store import save
from tests.api_helpers import ApiClient
from tests.test_chat import FakeGemini, call, chat, use
from tests.test_financials import sample

# Every metric sits on its middle bound, so every interpolated score is 50.
MIDDLE = dict(
    revenue_growth="5",
    operating_income_growth="5",
    diluted_eps_growth="5",
    operating_margin="15",
    roe="15",
    roa="6",
    debt_ratio="150",
    current_ratio="120",
    fcf="10",
    fcf_margin="15",
    per="20",
    pbr="3",
    p_fcf="20",
)
RAW = dict(equity="100", total_liabilities="150", diluted_eps="1")


def year(values=None, states=None, **metrics):
    return dict(
        end="2024-12-31",
        values={**RAW, **(values or {})},
        metrics={**MIDDLE, **metrics},
        states=states or {},
    )


def item(result, key):
    return next(x for x in result["items"] if x["key"] == key)


def test_weights():
    assert sum(r.weight for r in RULES if r.axis == "quality") == 80
    assert sum(r.weight for r in RULES if r.axis == "price") == 20


@pytest.mark.parametrize("rule", [r for r in RULES if r.bounds], ids=lambda r: r.key)
def test_interpolation(rule):
    scale = [0, 25, 50, 75, 100] if rule.higher_is_better else [100, 75, 50, 25, 0]
    b = rule.bounds
    assert [interpolate(D(x), b, rule.higher_is_better) for x in b] == scale
    for i in range(4):
        middle = D(b[i] + b[i + 1]) / 2
        expected = D(scale[i] + scale[i + 1]) / 2
        assert interpolate(middle, b, rule.higher_is_better) == expected
    assert interpolate(D(b[0] - 1000), b, rule.higher_is_better) == scale[0]
    assert interpolate(D(b[-1] + 1000), b, rule.higher_is_better) == scale[-1]


def test_middle_company():
    result = score([year()] * 5, True)
    # FCF persistence is 100 at weight 10 of 80; everything else is 50.
    assert result["quality"] == dict(
        score="56.3",
        coverage="100.0",
        held_reasons=[],
        missing=[],
        areas=dict(growth="50.0", profitability="50.0", stability="50.0", cash="75.0"),
    )
    assert result["price"]["score"] == "50.0"
    assert result["strengths"] == ["FCF 지속성 5개년 중 5개년 양수"]
    assert result["risks"] == []


def test_long_term_blend():
    def revenue(*growth):
        return item(score([year(revenue_growth=g) for g in growth], True), "revenue_growth")

    # Scores 100, 0, 0: 0.6 * 100 + 0.4 * 0.
    assert revenue("15", "-10", "-10") == dict(
        key="revenue_growth", axis="quality", area="growth", weight=8, score="60.0", note=None
    )
    # Scores 100, 0, 50, 75: the even-count median is 62.5.
    assert revenue("15", "-10", "5", "10")["score"] == "85.0"
    assert revenue("15", "-10", None, None, "5")["score"] == "80.0"
    two = revenue("15", "-10")
    assert two["score"] == "100.0" and two["note"] == "장기 자료 부족"
    assert revenue(None, "15", "15", "15")["score"] is None
    # Stability uses the latest year only.
    years = [year(debt_ratio="50")] + [year(debt_ratio="300")] * 4
    assert item(score(years, True), "debt_ratio")["score"] == "100.0"


@pytest.mark.parametrize(
    "state,expected",
    [
        ("흑자 전환", "60.0"),
        ("손익분기", "30.0"),
        ("적자 전환", "0.0"),
        ("적자 지속", "0.0"),
        ("분할 확인 필요", None),
    ],
)
def test_growth_states(state, expected):
    y = year(states={"diluted_eps_growth": state}, diluted_eps_growth=None)
    got = item(score([y] * 3, True), "diluted_eps_growth")
    assert got["score"] == expected and got["note"] == state


@pytest.mark.parametrize("bad", ["-1", "0"])
def test_nonpositive_is_zero_not_missing(bad):
    y = year(
        values=dict(equity=bad, diluted_eps=bad),
        per=None,
        pbr=None,
        p_fcf=None,
        debt_ratio=None,
        fcf=bad,
    )
    result = score([y] * 3, True)
    assert [item(result, k)["score"] for k in ("per", "pbr", "p_fcf", "debt_ratio")] == ["0.0"] * 4
    assert result["price"]["score"] == "0.0" and result["price"]["coverage"] == "100.0"
    assert result["risks"][0] == "자본잠식 (자기자본 0 이하)" and len(result["risks"]) == 4

    held = score([y] * 3, False)
    assert held["price"]["score"] is None and held["price"]["coverage"] == "0.0"
    assert held["price"]["held_reasons"] == ["사용 가능한 주가 없음"]
    assert item(held, "debt_ratio")["score"] == "0.0"


def test_absent_values_stay_missing():
    y = year(
        values=dict(equity=None, diluted_eps=None, total_liabilities=None),
        per=None,
        pbr=None,
        p_fcf=None,
        debt_ratio=None,
        fcf=None,
    )
    result = score([y] * 3, True)
    assert result["price"]["missing"] == ["per", "pbr", "p_fcf"]
    assert item(result, "debt_ratio")["score"] is None
    assert not any("자본잠식" in x for x in result["risks"])
    no_debt = year(values=dict(equity="-1", total_liabilities=None), debt_ratio=None)
    assert item(score([no_debt], True), "debt_ratio")["score"] is None


def test_coverage_limits():
    # Growth 8 + stability 8 missing: 64 of 80 is exactly 80%.
    exact = score([year(revenue_growth=None, debt_ratio=None)] * 3, True)["quality"]
    assert exact["coverage"] == "80.0" and exact["score"] is not None
    assert exact["missing"] == ["revenue_growth", "debt_ratio"]
    # 15 + 7 missing: 72.5%.
    below = score([year(operating_margin=None, current_ratio=None)] * 3, True)["quality"]
    assert below["score"] is None and below["held_reasons"] == ["충족도 80% 미만"]
    # A whole area missing holds the axis even at 81.25%.
    area = score([year(debt_ratio=None, current_ratio=None)] * 3, True)["quality"]
    assert area["coverage"] == "81.3" and area["score"] is None
    assert area["held_reasons"] == ["안정성 영역 자료 없음"]
    # PBR alone may be missing on the price axis (90%); PER may not (55%).
    assert score([year(pbr=None)] * 3, True)["price"]["score"] == "50.0"
    assert score([year(per=None)] * 3, True)["price"]["score"] is None


def test_strengths_and_risks():
    # 75 and 25 are included, 74.9 and 25.1 are not.
    y = year(debt_ratio="100", current_ratio="149.9", per="30", p_fcf="29.9")
    result = score([y] * 3, True)
    assert result["strengths"] == ["FCF 지속성 3개년 중 3개년 양수", "부채비율 100%"]
    assert result["risks"] == ["PER 30배"]
    burning = score([year(fcf="-1", p_fcf=None)] * 3, True)
    assert burning["risks"] == ["FCF 지속성 3개년 중 0개년 양수", "P/FCF FCF 0 이하"]
    good = score([year(per="10", p_fcf="10", operating_margin="30", roa="15")] * 3, True)
    # 15 * 100 first; then ROA and FCF persistence tie at 10 * 100 in table order.
    assert good["strengths"] == ["영업이익률 30%", "ROA 15%", "FCF 지속성 3개년 중 3개년 양수"]


def test_roa_needs_two_adjacent_years():
    now = dict(end="2024-12-31", values=dict(net_income="12", total_assets="110"))
    before = dict(end="2023-12-31", values=dict(total_assets="90"))
    assert compute(now, before)[0]["roa"] == "12.00"
    assert compute(now)[0]["roa"] is None
    assert compute(now, dict(before, end="2022-12-31"))[0]["roa"] is None
    zero = dict(end="2024-12-31", values=dict(net_income="12", total_assets="0"))
    assert compute(zero, dict(before, values=dict(total_assets="0")))[0]["roa"] is None


def fallback_sample(drop, **extra):
    """Newest-year facts under other tags; `drop` lists standard tags to remove."""
    meta, facts = sample()
    gaap = facts["facts"]["us-gaap"]
    for tag in drop:
        del gaap[tag]
    for tag, val in extra.items():
        fact = dict(form="10-K", end="2024-12-31", accn="0000000123-24-000001", val=val)
        unit = "shares" if "Stock" in tag and "Equity" not in tag else "USD"
        if tag.startswith("Payments"):
            fact["start"] = "2024-01-01"
        gaap[tag] = {"units": {unit: [fact]}}
    return parse("ABC", meta, facts)["years"][0]


EQUITY = "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"
CAPEX = "PaymentsToAcquirePropertyPlantAndEquipment"


def test_fallback_values():
    row = fallback_sample(
        [CAPEX, "Liabilities", "CommonStockSharesOutstanding"],
        PaymentsToAcquireProductiveAssets=7,
        CommonStockSharesIssued=100,
        TreasuryStockCommonShares=40,
        **{EQUITY: 24},
    )
    values, sources = row["values"], row["sources"]
    assert values["capex"] == "7" and values["shares_outstanding"] == "60"
    assert values["total_liabilities"] == "2000"  # 2024 assets - 24
    assert sources["total_liabilities"] == "Assets - " + EQUITY
    assert any("무형자산" in x for x in row["issues"])


def test_fallback_is_not_used():
    kept = fallback_sample([], PaymentsToAcquireProductiveAssets=7, **{EQUITY: 24})
    assert kept["values"]["capex"] == kept["values"]["total_liabilities"] == "2024"
    assert not kept["issues"]

    assert (
        fallback_sample(["CommonStockSharesOutstanding"], CommonStockSharesIssued=100)["values"][
            "shares_outstanding"
        ]
        is None
    )
    assert fallback_sample(["Liabilities"])["values"]["total_liabilities"] is None
    mezzanine = {EQUITY: 24, "RedeemableNoncontrollingInterestEquityCarryingAmount": 5}
    assert fallback_sample(["Liabilities"], **mezzanine)["values"]["total_liabilities"] is None

    meta, facts = sample()
    gaap = facts["facts"]["us-gaap"]
    rows = gaap[CAPEX]["units"]["USD"]
    rows.append(dict(rows[-1], val=99))
    gaap["PaymentsToAcquireProductiveAssets"] = {"units": {"USD": [dict(rows[-1], val=7)]}}
    assert parse("ABC", meta, facts)["years"][0]["values"]["capex"] is None


def test_report_api_and_chat(tmp_path, monkeypatch):
    api = ApiClient(tmp_path)
    assert api.get("/api/financials/ABC").json() is None
    cfg = Settings(data_dir=tmp_path)
    save(cfg.financial_db, parse("ABC", *sample()))
    result = api.get("/api/financials/ABC").json()["score"]
    assert result["version"] == "v1" and len(result["items"]) == len(RULES)
    assert result["price"]["held_reasons"] == ["사용 가능한 주가 없음"]
    assert result == financial_report.report(cfg, "ABC")["score"]

    fake = use(
        api,
        FakeGemini(
            {"steps": [call("get_financial_report", ticker="ABC")]},
            {"steps": []},
            {"steps": [call("get_financial_report", ticker="ABC")]},
            {"steps": []},
        ),
    )
    assert chat(api, "ABC 재무 분석").json()["results"][0]["data"]["score"] == result
    chat(api, "다시 보여줘")
    sent = json.dumps(fake.sent, ensure_ascii=False, default=str)
    assert "coverage" not in sent and "충족도" not in sent and "strengths" not in sent
