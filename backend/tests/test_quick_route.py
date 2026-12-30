"""Rule routing of common chat requests (docs/done/chat-reliability-draft.md, section 3)."""

import pytest

import app.tools  # noqa: F401  (registers the tools)
from app.agent.quick_route import _RULES, QUICK_REQUESTS, route
from app.tools.registry import get_tool, validate_args


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("내 포트폴리오 평가해줘", ("get_portfolio_report", {})),
        ("내 자산 리포트 보여줘", ("get_portfolio_report", {})),
        ("자산 현황", ("get_portfolio_report", {})),
        ("비중 상한 넘은 종목 있어?", ("get_portfolio_report", {})),
        ("잔고 보여줘", ("get_balance", {})),
        ("내 보유 종목 알려줘", ("get_balance", {})),
        ("비중 조절안 보여줘", ("get_rebalance_plan", {})),
        ("리밸런싱 해줘", ("get_rebalance_plan", {})),
        ("상한에 맞추려면 몇 주 팔아야 해?", ("get_rebalance_plan", {})),
        ("TSLA 종합 분석해줘", ("get_combined_analysis", {"ticker": "TSLA"})),
        ("AAPL 팔아야 할까?", ("review_sell", {"ticker": "AAPL"})),
        ("ko 팔까요?", ("review_sell", {"ticker": "KO"})),
        ("BRK.B를 지금 팔아야 해?", ("review_sell", {"ticker": "BRK.B"})),
        ("KO 계속 들고 갈까?", ("review_sell", {"ticker": "KO"})),
        ("KO 좀 줄일까?", ("review_sell", {"ticker": "KO"})),
        ("뭘 팔아야 해?", ("review_sell", {})),
        ("팔 거 있어?", ("review_sell", {})),
        ("내 종목 중에 팔아야 할 게 있어?", ("review_sell", {})),
        ("최근 뉴스 보여줘", ("get_news", {})),
        ("AAPL 뉴스 보여줘", ("get_news", {"ticker": "AAPL"})),
        ("aapl 최근 뉴스", ("get_news", {"ticker": "AAPL"})),
        ("NVDA 주가 알려줘", ("get_prices", {"tickers": ["NVDA"]})),
        ("가격 보여줘", ("get_prices", {})),
        ("AAPL 재무 분석 보여줘", ("get_financial_report", {"ticker": "AAPL"})),
        ("KO 재무제표 보여줘", ("get_financials", {"ticker": "KO"})),
        ("MSFT 차트 보여줘", ("get_chart_analysis", {"ticker": "MSFT"})),
        ("BRK.B 차트 분석해줘", ("get_chart_analysis", {"ticker": "BRK.B"})),
        ("  ＡＡＰＬ   차트  보여줘!! ", ("get_chart_analysis", {"ticker": "AAPL"})),
    ],
)
def test_common_requests(text, expected) -> None:
    assert route(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "비중이 제일 큰 종목 뉴스 보여줘",
        "AAPL 뉴스 말고 차트 보여줘",
        "AAPL이랑 MSFT 차트 보여줘",
        "AAPL 살까?",
        "AAPL 더 살까?",
        "AAPL 팔고 MSFT 살까?",
        "AAPL이랑 MSFT 중 뭘 팔까?",
        "AAPL 10주 팔까?",
        "지금 팔아야 할까?",
        "애플 팔까?",
        "비중이 제일 큰 종목 팔까?",
        "AAPL 팔아줘",
        "애플 뉴스 보여줘",
        "뉴스 갱신해줘",
        "가격 새로 받아줘",
        "AAPL 가격 갱신해줘",
        "포트폴리오에서 AAPL 빼줘",
        "잔고 수정해줘",
        "잔고 보여주지 마",
        "한 달 전보다 자산 얼마나 늘었어?",
        "HHI가 뭐야?",
        "ETF 뉴스 보여줘",
        "그 종목 차트도",
        "AAPL 뉴스 30일치 보여줘",
        "AAPL 재무 보고 뉴스도 보여줘",
        "시장 분석해줘",
        "현금 $1,000 추가해줘",
        "2주 전 가격 보여줘",
        "NVDA 10주 사면 비중 어떻게 돼?",
        "AAPL 주가 왜 떨어졌어?",
        "오늘 뉴스 보여줘",
        "AAPL 3개월 차트 보여줘",
        "",
    ],
)
def test_everything_else_goes_to_gemini(text) -> None:
    assert route(text) is None


def test_rules_only_use_registered_read_tools() -> None:
    for tool, _ in _RULES:
        assert get_tool(tool).permission == "read"
    for text in QUICK_REQUESTS:
        tool, args = route(text)
        validate_args(get_tool(tool), args)
