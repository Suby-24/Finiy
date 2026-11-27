import pytest

from app.agent.masking import mask_numbers


@pytest.mark.parametrize(
    "text, expected, count",
    [
        ("현금 $1,500 있어", "현금 [금액] 있어", 1),
        ("$1.2k 넣었어", "[금액] 넣었어", 1),
        ("1500달러랑 150만원", "[금액]랑 [금액]", 2),
        ("1,500 USD", "[금액]", 1),
        ("NVDA 10주 샀어", "NVDA [수량] 샀어", 1),
        ("3.5 shares of VOO", "[수량] of VOO", 1),
        ("평균단가 95.5에 샀어", "평균단가 [숫자]에 샀어", 1),
        ("계좌 12345678", "계좌 [숫자]", 1),
        ("최근 7일 뉴스", "최근 7일 뉴스", 0),
        ("2주일 동안", "2주일 동안", 0),
        ("last 30 days", "last 30 days", 0),
        ("2026-11-27 가격", "2026-11-27 가격", 0),
        ("상한 25%", "상한 25%", 0),
        ("상위 3개 종목", "상위 3개 종목", 0),
        ("AAPL 비중 알려줘", "AAPL 비중 알려줘", 0),
    ],
)
def test_mask_numbers(text, expected, count) -> None:
    assert mask_numbers(text) == (expected, count)
