"""Synthetic figures only; expected values follow docs/done/fair-value-draft.md section 27."""

from decimal import Decimal as D
from statistics import median

import pytest

from app.services import fair_value
from app.services.fair_value import (
    DISCOUNT,
    HISTORY,
    RATIOS,
    REACHED,
    REASONS,
    evaluate,
    present_value,
    required_ratio,
)


def year(end="2025-12-31", **changes):
    """1,000 sales, 200 operating profit, 25% tax: 150 net income, 1.50 a share."""
    row = dict(
        revenue="1000",
        net_income="150",
        operating_income="200",
        tax="50",
        interest=None,
        depreciation="40",
        amortization=None,
        operating_cash_flow="200",
        capex="40",
        shares="100",
    )
    return dict(end=end, filed="2026-02-01") | row | changes


def inputs(latest=None, older=None, quarter=None, balance=None, count=5, sic=3571):
    years = [year(**(latest or {}))]
    years += [year(f"{2025 - i}-12-31", **(older or {})) for i in range(1, count)]
    return dict(
        version=1,
        sic=sic,
        years=years,
        quarter=quarter,
        balance=dict(equity="500", debt=None, goodwill=None, intangibles=None) | (balance or {}),
    )


def test_history_matches_ratios():
    assert [len(HISTORY[k]) for k in ("sound", "peak")] == [116, 22]
    for state, values in HISTORY.items():
        assert list(values) == sorted(values)
        assert abs(values[len(values) // 5] - RATIOS[state][0]) < D("0.005")
        assert abs(median(values) - RATIOS[state][1]) < D("0.01")
        assert abs(values[len(values) * 4 // 5] - RATIOS[state][2]) < D("0.005")
    assert sum(hits for _, hits, _ in REACHED) == 24 and sum(n for *_, n in REACHED) == 69


def test_present_value():
    # No growth at all is earnings / discount rate.
    assert abs(present_value(D(9), D(1), D("0.3"), D(0)) - 100) < D("1e-15")
    # Flat for five years, then 3% growth that costs 10% of earnings (3% / 30%).
    flat = sum(9 / D("1.09") ** t for t in range(1, 6))
    after = 9 * D("1.03") * D("0.9") / D("0.06") / D("1.09") ** 5
    assert abs(present_value(D(9), D(1), D("0.3"), D("0.03")) - flat - after) < D("1e-15")
    # Growth that needs more than all earnings pays nothing until it stops.
    doubled = present_value(D(9), D(2), D("0.1"), D(0))
    assert abs(doubled - 18 / DISCOUNT / D("1.09") ** 5) < D("1e-15")
    # Shrinking earnings free up no cash.
    assert present_value(D(9), D("0.5"), D("0.1"), D(0)) == present_value(
        D(9), D("0.5"), D("0.5"), D(0)
    )


@pytest.mark.parametrize("tail", [D(0), D("0.03")])
@pytest.mark.parametrize("return_on_capital", [D("0.1"), D("0.25"), D("0.5")])
def test_required_ratio_returns_the_price(return_on_capital, tail):
    for ratio in map(D, ("0.4", "1", "1.8", "6")):
        price = present_value(D(5), ratio, return_on_capital, tail)
        assert abs(required_ratio(price, D(5), return_on_capital, tail) - ratio) < D("1e-9")
    assert required_ratio(D(1000000), D(5), return_on_capital, tail) is None
    assert required_ratio(D("0.01"), D(5), return_on_capital, tail) is None


def test_sound_company():
    result = evaluate(inputs(), D(20))
    assert (result["status"], result["state"], result["reason"]) == ("ok", "sound", None)
    assert result["basis"] == dict(
        end="2025-12-31",
        quarters=False,
        eps="1.50",
        earnings="1.50",
        cash_ratio="1.00",
        free_cash="1.60",
    )
    assert result["other"]["current"] == "16.67"
    assert result["margin"] == {"now": "15.0", "average": "15.0"}
    # Return on capital 150 / 500.
    expected = [present_value(D("1.5"), r, D("0.3"), D("0.03")) for r in RATIOS["sound"]]
    assert abs(D(result["range"]["low"]) - expected[1]) < D("0.006")
    assert abs(D(result["range"]["high"]) - expected[2]) < D("0.006")
    assert abs(D(result["other"]["weaker"]) - expected[0]) < D("0.006")
    expectation = result["expectation"]
    assert expectation["reached"] == sum(x >= D(expectation["ratio"]) for x in HISTORY["sound"])
    assert (expectation["total"], expectation["firms"]) == (116, 21)
    assert (expectation["discount_pct"], expectation["growth_after_pct"]) == ("9", "3")
    assert [c["passed"] for c in result["checks"]] == [True] * 3
    assert result["checks"][2]["detail"] is None  # no interest filed


def test_price_position_and_reach():
    low, high = (D(evaluate(inputs())["range"][k]) for k in ("low", "high"))

    def at(price):
        return evaluate(inputs(), D(price))

    assert at(low + 1)["position"] == {"place": "inside", "gap_pct": None}
    assert at(high * 2)["position"] == {"place": "above", "gap_pct": "100.0"}
    assert at(low / 2)["position"] == {"place": "below", "gap_pct": "-50.0"}
    assert at(low / 2)["reach"] is None
    for fall, hits in (("0.19", 12), ("0.21", 10), ("0.39", 10), ("0.41", 2)):
        assert at(low / (1 - D(fall)))["reach"]["reached"] == hits
    no_price = evaluate(inputs())
    assert no_price["range"]
    assert no_price["position"] is no_price["expectation"] is no_price["reach"] is None
    assert at(100000)["expectation"] is None and at(100000)["position"]["place"] == "above"


def test_state_limits():
    # Average margin a = (x + 4 * 0.15) / 5; the peak limit is x = 1.3a.
    limit = D("1.3") * D("0.6") / D("3.7")
    for margin, state in ((limit + D("0.0001"), "peak"), (limit - D("0.0001"), "sound")):
        operating = margin * 1000 / D("0.75")
        latest = dict(
            operating_income=str(operating),
            net_income=str(margin * 1000),
            tax=str(operating - margin * 1000),
            operating_cash_flow="400",
        )
        assert evaluate(inputs(latest))["state"] == state
    assert evaluate(inputs({"interest": "66"}))["state"] == "sound"
    weak = evaluate(inputs({"interest": "67"}), D(20))
    assert (weak["status"], weak["state"]) == ("current_only", "weak")
    assert weak["checks"][2] == {"key": "interest", "passed": False, "detail": "3.0"}
    assert weak["range"] is weak["position"] is weak["expectation"] is weak["reach"] is None
    assert weak["other"]["current"] and weak["other"]["weaker"] is None


def test_peak_has_no_later_growth_or_reach():
    latest = dict(operating_income="400", net_income="300", tax="100", operating_cash_flow="350")
    result = evaluate(inputs(latest), D(60))
    assert result["state"] == "peak" and result["reach"] is None
    assert result["expectation"]["growth_after_pct"] == "0"
    assert result["expectation"]["total"] == 22


def test_far_above_average_margin_is_held():
    # Average margin a = (x + 4 * 0.15) / 5; twice the average is x = 0.4.
    def at(margin):
        operating = D(margin) * 1000 / D("0.75")
        latest = dict(
            operating_income=str(operating),
            net_income=str(D(margin) * 1000),
            tax=str(operating - D(margin) * 1000),
            operating_cash_flow="600",
        )
        return evaluate(inputs(latest), D(60))

    assert at("0.399")["state"] == "peak" and at("0.399")["range"]
    result = at("0.401")
    assert (result["status"], result["reason"]) == ("held", REASONS["cycle"])
    assert result["range"] is result["expectation"] is result["other"] is result["position"] is None
    assert result["basis"] and result["checks"] and result["margin"]["now"] == "40.1"


def test_cash_check_separates_growth_investment():
    # All operating cash is reinvested, but upkeep needs only 40.
    result = evaluate(inputs({"capex": "260"}, {"capex": "260"}))
    assert result["state"] == "sound" and result["basis"]["free_cash"] == "-0.60"
    assert result["investment"] == {
        "extra": "220",
        "needed_profit": "60",
        "needed_pct": "30.0",
        "capex_to_cash_pct": "130.0",
    }
    assert evaluate(inputs({"capex": "59"}))["investment"] is None  # under 1.5 x depreciation
    assert evaluate(inputs({"capex": "99"}))["investment"] is None  # under 10% of sales


def test_investment_gains_are_left_out():
    gain = evaluate(inputs({"net_income": "450", "tax": "150"}, None))
    # Core profit stays 1.50 a share; five-year cash backs 800 / 1,050 of net income.
    assert gain["basis"]["eps"] == "4.50" and gain["basis"]["earnings"] == "1.14"


def test_amortization_is_added_back_and_cash_ratio_applied():
    row = {"amortization": "20", "operating_cash_flow": "100"}
    # (150 + 20 x 0.85) / 100 shares x (100 - 40) / 150
    assert evaluate(inputs(row, row))["basis"]["earnings"] == "0.67"


def quarter(**changes):
    row = dict(
        revenue="100",
        net_income="15",
        operating_income="20",
        tax="5",
        interest=None,
        depreciation="4",
        amortization=None,
        operating_cash_flow="20",
        capex="4",
        shares="110",
    )
    return dict(end="2026-06-30", filed="2026-08-01", complete=True) | row | changes


def test_last_four_quarters():
    result = evaluate(inputs(quarter=quarter()))
    assert result["basis"]["end"] == "2026-06-30" and result["basis"]["quarters"]
    assert result["basis"]["eps"] == result["basis"]["earnings"] == "1.50"  # 165 / 110
    annual = evaluate(inputs(quarter=quarter(complete=False, capex=None)))
    assert annual["basis"]["end"] == "2025-12-31" and not annual["basis"]["quarters"]


def test_return_on_capital_limits():
    def rate(**balance):
        source = inputs(balance=balance)
        numbers = fair_value._numbers
        return fair_value._return_on_capital(
            numbers(source["years"][0]), numbers(source["balance"])
        )

    assert rate(equity="500", debt="250") == D("0.2")
    assert rate(equity="500", debt="250", goodwill="100", intangibles="50") == D("0.25")
    assert rate(equity="100000") == D("0.1")
    assert rate(equity="100") == rate(equity="0") == rate(equity="-50") == D("0.5")
    assert rate(equity=None) is None


@pytest.mark.parametrize(
    ("reason", "source"),
    [
        ("refresh", None),
        ("refresh", inputs() | {"version": 0}),
        ("utility", inputs(sic=4911)),
        ("years", inputs(count=2)),
        ("missing", inputs({"operating_income": None})),
        ("missing", inputs({"shares": None})),
        ("missing", inputs(older={"depreciation": None})),
        ("missing", inputs(balance={"equity": None})),
        ("loss", inputs({"operating_income": "-10", "net_income": "-10"})),
        ("history", inputs(older={"net_income": "-100", "operating_income": "-100"})),
        ("no_cash", inputs({"operating_cash_flow": "-1"}, {"operating_cash_flow": "-1"})),
    ],
)
def test_held(reason, source):
    result = evaluate(source, D(20))
    assert (result["status"], result["reason"]) == ("held", REASONS[reason])
    assert result["range"] is result["other"] is result["expectation"] is result["reach"] is None
