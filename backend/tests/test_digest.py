"""Year-over-year changes sent to Gemini, on synthetic filings."""

import json

from app.agent.answer_check import unsupported_numbers
from app.agent.digest import CHANGE, MAX_YEARS, OTHER_COSTS, ratios_digest, statements_digest


def year(end, *, fcf=None, **values):
    return {
        "end": end,
        "filed": f"{int(end[:4]) + 1}-02-01",
        "values": values,
        "metrics": {"fcf": fcf},
        "states": {},
    }


def changes(*years) -> list[dict | None]:
    return [y.get(CHANGE) for y in statements_digest("ABC", {"years": list(years)})["years"]]


def test_signed_changes_with_units() -> None:
    newest, oldest = changes(
        year("2025-12-31", fcf="-50000000", research_expense="6411000000", equity="5", capex="7"),
        year("2024-12-31", fcf="250000000", research_expense="4540000000", equity="5", capex="9"),
    )
    assert newest == {
        "연구개발비": "+18.7억 달러",
        "설비투자": "-2달러",
        "자기자본": "0달러",
        "FCF": "-3.0억 달러",
    }
    assert oldest is None  # nothing to compare with


def test_change_uses_filed_values_not_rounded_ones() -> None:
    # Shown as 1.0 and 1.1, but the filed values differ by 0.02.
    newest, _ = changes(
        year("2025-12-31", revenue="106000000"), year("2024-12-31", revenue="104000000")
    )
    assert newest == {"매출": "+200만 달러"}


def test_missing_values_and_eps_have_no_change() -> None:
    newest, _ = changes(
        year("2025-12-31", revenue="200000000", diluted_eps="2.5"),
        year("2024-12-31", net_income="100000000", diluted_eps="10"),
    )
    assert newest == {}


def test_no_change_across_a_gap_or_a_shifted_year() -> None:
    values = {"revenue": "200000000"}
    assert changes(year("2025-12-31", **values), year("2023-12-31", **values)) == [None, None]
    assert changes(year("2025-12-31", **values), year("2025-06-30", **values)) == [None, None]
    # A 52/53-week fiscal year still counts as the next one.
    assert changes(year("2025-09-27", **values), year("2024-09-28", **values))[0] is not None


def test_at_most_five_years_and_none_in_ratios() -> None:
    years = [year(f"{y}-12-31", revenue="200000000") for y in range(2025, 2018, -1)]
    found = statements_digest("ABC", {"years": years})["years"]
    assert len(found) == MAX_YEARS and [CHANGE in y for y in found] == [True] * 4 + [False]
    assert all(CHANGE not in y for y in ratios_digest("ABC", {"years": years})["years"])


def test_an_answer_may_quote_a_change_but_not_invent_one() -> None:
    sent = statements_digest(
        "ABC",
        {
            "years": [
                year("2025-12-31", research_expense="6411000000"),
                year("2024-12-31", research_expense="4540000000"),
            ]
        },
    )
    text = [json.dumps(sent, ensure_ascii=False)]
    good = "2025년 연구개발비가 45.4억 달러에서 64.1억 달러로 18.7억 달러 늘었습니다."
    assert unsupported_numbers(good, text, years=2) == []
    assert unsupported_numbers("연구개발비가 19.7억 달러 늘었습니다.", text) == ["19.7억달러"]


def costs(end, gross, operating, research=None) -> dict:
    values = {"gross_profit": gross, "operating_income": operating, "research_expense": research}
    return year(end, **{key: value for key, value in values.items() if value is not None})


def test_other_operating_costs_and_their_change() -> None:
    newest, oldest = statements_digest(
        "ABC",
        {
            "years": [
                costs("2025-12-31", "1000000000", "500000000", "200000000"),
                costs("2024-12-31", "900000000", "100000000", "150000000"),
            ]
        },
    )["years"]
    assert (newest[OTHER_COSTS], oldest[OTHER_COSTS]) == ("3.0억 달러", "6.5억 달러")
    assert newest[CHANGE][OTHER_COSTS] == "-3.5억 달러"


def test_other_operating_costs_without_research_or_a_needed_value() -> None:
    newest, _ = changes(
        costs("2025-12-31", "1000000000", "500000000"),
        costs("2024-12-31", "900000000", "100000000"),
    )
    assert newest[OTHER_COSTS] == "-3.0억 달러"
    for missing in (costs("2025-12-31", None, "5"), costs("2025-12-31", "5", None)):
        found = statements_digest("ABC", {"years": [missing]})["years"][0]
        assert OTHER_COSTS not in found


def test_other_operating_costs_are_not_compared_when_research_is_listed_in_one_year() -> None:
    with_research = costs("2025-12-31", "1000000000", "500000000", "200000000")
    without = costs("2024-12-31", "900000000", "100000000")
    assert OTHER_COSTS not in changes(with_research, without)[0]
