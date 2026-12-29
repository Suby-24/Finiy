import random
import re
import time

import pytest

from app.agent.masking import _PATTERN, _normalize, mask_numbers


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
        ("상한 25%", "상한 [비율]", 1),
        ("수익률 -3.5%", "수익률 [비율]", 1),
        ("+12.3 % 올랐어", "[비율] 올랐어", 1),
        ("SPY보다 2%p 높아", "SPY보다 [비율] 높아", 1),
        ("10퍼센트 넘으면", "[비율] 넘으면", 1),
        ("5프로 빠졌어", "[비율] 빠졌어", 1),
        ("up 20 percent", "up [비율]", 1),
        ("2026-11-27 기준 −4% 하락", "2026-11-27 기준 [비율] 하락", 1),
        ("NVDA 10주 비중 12%", "NVDA [수량] 비중 [비율]", 2),
        ("상위 3개 종목", "상위 3개 종목", 0),
        ("AAPL 비중 알려줘", "AAPL 비중 알려줘", 0),
    ],
)
def test_mask_numbers(text, expected, count) -> None:
    assert mask_numbers(text) == (expected, count)


@pytest.mark.parametrize(
    "text, expected, count",
    [
        ("현금 1억 5천만원, 계좌 123-456-789", "현금 [금액], 계좌 [숫자]", 2),
        ("5천만원", "[금액]", 1),
        ("3백만원", "[금액]", 1),
        ("2만5천원", "[금액]", 1),
        ("1억 2,000만원", "[금액]", 1),
        ("50만 있어", "[금액] 있어", 1),
        ("상위 3만원", "상위 [금액]", 1),
        ("3개월치 300만원", "3개월치 [금액]", 1),
        ("USD 500 있어", "[금액] 있어", 1),
        ("USD500", "USD[숫자]", 1),
        ("₩500", "[금액]", 1),
        ("€500", "[금액]", 1),
        ("$.50", "[금액]", 1),
        ("-$500", "[금액]", 1),
        ("$1.5 million", "[금액]", 1),
        ("500 bucks", "[금액]", 1),
        ("25％", "[비율]", 1),
        ("15 pct", "[비율]", 1),
        ("1,234.56%", "[비율]", 1),
        (".5주", "[수량]", 1),
        ("10 share", "[수량]", 1),
        ("평단 95", "평단 [숫자]", 1),
        ("현금 500 있어", "현금 [숫자] 있어", 1),
        ("95에 10개 샀어", "[숫자]에 [숫자]개 샀어", 2),
        ("주가가 95일 때", "주가가 [숫자]일 때", 1),
        ("20일 때 샀어", "[숫자]일 때 샀어", 1),
        ("100주일 때 팔까", "[숫자]주일 때 팔까", 1),
        ("12.5k", "[숫자]", 1),
        ("1E5", "[숫자]E[숫자]", 2),
        ("１２３４", "[숫자]", 1),
        ("①", "[숫자]", 1),
        ("1\u200b23", "[숫자]", 1),
        ("계좌 110 234 567890", "계좌 [숫자] [숫자] [숫자]", 3),
        # Not real dates.
        ("2026-13-45", "[숫자]", 1),
        ("1234-56-7890", "[숫자]", 1),
        # Numbers written as words.
        ("오백만원 있어", "[금액] 있어", 1),
        ("현금오백만원", "현금[금액]", 1),
        ("오백만 있어", "[금액] 있어", 1),
        ("천 달러 있어", "[금액] 있어", 1),
        ("삼십 퍼센트", "[비율]", 1),
        ("열 주 샀어", "[수량] 샀어", 1),
        ("스무주", "[수량]", 1),
        ("five hundred dollars", "[금액]", 1),
        ("ten shares", "[수량]", 1),
    ],
)
def test_unlisted_notations_are_masked(text, expected, count) -> None:
    assert mask_numbers(text) == (expected, count)


@pytest.mark.parametrize(
    "text",
    [
        "2주 동안 뉴스",
        "2026년 실적",
        "11월 27일 뉴스",
        "3개월 수익률",
        "5년 추세",
        "top 3",
        "3개 종목 비교",
        "S&P 500이랑 비교",
        "나스닥 100",
        "러셀 2000",
        "10-K 보여줘",
        "52주 최고가",
        "이 주식 어때",
        "하지만 원래",
        "만일 떨어지면",
        "구조 설명",
        "조사해줘",
        "천만에",
        "이만 끝",
        "네 주식",
        "한 주 동안",
        "이번 주 뉴스",
        "일주일 뉴스",
        "백 프로그램",
        "BRK.B 가격",
    ],
)
def test_needed_expressions_and_words_are_kept(text) -> None:
    assert mask_numbers(text) == (text, 0)


@pytest.mark.parametrize(
    "inside, outside",
    [
        ("31일 뉴스", "32일 뉴스"),
        ("5주일", "6주일"),
        ("12개월", "13개월"),
        ("10년", "11년"),
        ("상위 10", "상위 11"),
        ("10종목", "11종목"),
    ],
)
def test_range_limits(inside, outside) -> None:
    assert mask_numbers(inside) == (inside, 0)
    masked, count = mask_numbers(outside)
    assert count == 1 and not re.search(r"\d", masked)


def test_random_text_keeps_only_allowed_digits() -> None:
    rng = random.Random(0)
    alphabet = "0123456789５①½,.-/ 만천원주일%$년월개상위종목"
    for _ in range(5000):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 30)))
        kept = "".join(m[0] for m in _PATTERN.finditer(_normalize(text)) if m["keep"])
        masked, _count = mask_numbers(text)
        assert re.findall(r"\d", masked) == re.findall(r"\d", kept), text


def test_longest_message_is_fast() -> None:
    started = time.perf_counter()
    for text in ("1," * 250, "1 " * 250, "천만" * 250, "one " * 125):
        mask_numbers(text)
    assert time.perf_counter() - started < 1
