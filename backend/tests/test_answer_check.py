import pytest

from app.agent.answer_check import unsupported_numbers
from app.agent.digest import amount

SENT = [
    '{"years": [{"결산일": "2025-12-31", "공시일": "2026-02-01", "매출": "105.0억 달러", '
    '"영업이익률": "12.00%", "매출 성장률": "-5.20%", "희석 EPS": "8.98달러", '
    '"총자산": "3910.4억 달러"}]}'
]


@pytest.mark.parametrize(
    "answer",
    [
        "2025년 매출은 105.0억 달러입니다.",
        "매출 105억 달러, 이익률 12%",  # same value, fewer digits
        "총자산은 3,910.4억 달러",
        "매출은 5.20% 감소했습니다.",  # sign written as a word
        "2025-12-31 결산, 2025년 12월 31일 결산, 2025 회계연도 기준",
        "10-K 기준 EPS는 8.98 달러",
        "1. 매출 105.0억\n2. 이익률 12.00퍼센트",
        "최근 5년간, 5개년 동안",
        "2019년 자료는 없습니다.",  # the user asked about 2019
        "원인은 자료에서 확인되지 않습니다.",
    ],
)
def test_supported(answer) -> None:
    assert unsupported_numbers(answer, SENT, "2019년 매출은?", years=5) == []


@pytest.mark.parametrize(
    ("answer", "found"),
    [
        ("매출은 10.50억 달러", "10.50억달러"),  # the error seen in the live check
        ("매출은 105.0만 달러", "105.0만달러"),
        ("매출은 105.0억 원", "105.0억원"),
        ("이익률이 12.00%p 하락", "12.00%p"),
        ("이익률이 12.00퍼센트포인트 하락", "12.00%p"),
        ("이익률은 13%", "13%"),
        ("매출은 약 100억 달러", "100억달러"),
        ("EPS는 8.98", "8.98"),  # no unit
        ("2018년에는", "2018년"),
        ("최근 7년간", "7년"),
        ("매출은 １０.５억 달러", "10.5억달러"),  # full-width digits
    ],
)
def test_unsupported(answer, found) -> None:
    assert unsupported_numbers(answer, SENT, "2019년 매출은?", years=5) == [found]


def test_nothing_sent_allows_no_numbers() -> None:
    assert unsupported_numbers("매출은 5억 달러", []) == ["5억달러"]


@pytest.mark.parametrize(
    ("dollars", "text"),
    [
        ("10500000000", "105.0억 달러"),
        ("-1260000000.00", "-12.6억 달러"),
        ("100000000", "1.0억 달러"),
        ("99990000", "9999만 달러"),
        ("9999", "9999달러"),
        ("0", "0달러"),
    ],
)
def test_amount_units(dollars, text) -> None:
    assert amount(dollars) == text
