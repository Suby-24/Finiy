"""Pick a tool for common requests without the LLM (docs/done/chat-reliability-draft.md, section 3).

A rule applies only when the whole sentence matches. Anything else returns None and goes to
Gemini, so a wrong guess is avoided at the cost of covering fewer phrasings. Refreshing data,
changing data and buy questions are never handled here. Sell questions go to the review of the
user's own rules (docs/done/sell-review-chat-draft.md, section 7).
"""

import re
import unicodedata

# Shown on the chat screen; every one must be handled by a rule (tested).
QUICK_REQUESTS = ("내 포트폴리오 평가해줘", "비중 조절안 보여줘", "최근 뉴스 보여줘")

# Finance words that look like tickers. Some are real tickers too; Gemini decides those.
_NOT_TICKERS = frozenset(
    "AI ATR CEO CPI CSV EPS ETF FCF FED GDP HHI IPO PBR PER ROA ROE SEC SMA USD".split()
)

_TICKER = r"(?P<ticker>[a-z][a-z0-9.\-]{0,9})(?:\s?(?:의|에 대한|관련))?"
_MY = r"(?:(?:내|나의|제|전체|현재|지금)\s?)*"
_P = r"(?:을|를|은|는|이|가)?"
_ASK = (
    r"(?:\s?(?:좀|한번|다시))?"
    r"(?:\s?(?:(?:보여|알려|확인해|해)\s?(?:줘|주세요)|볼래|보기|조회))?"
)
_SELL = (
    r"(?:팔아야\s?(?:할까|하나|해|돼|되나)|팔까|팔아도\s?(?:될까|돼|되나)|매도할까|매도해야\s?(?:할까|하나|해)"
    r"|줄일까|줄여야\s?(?:할까|하나|해)|계속\s?(?:들고\s?갈까|가져갈까|보유할까))(?:요)?"
)

_RULES = [
    (tool, re.compile(pattern))
    for tool, pattern in (
        (
            "get_portfolio_report",
            rf"{_MY}(?:포트폴리오|자산)(?:\s?(?:평가|리포트|현황|점검|요약))?{_P}{_ASK}",
        ),
        (
            "get_portfolio_report",
            r"(?:비중\s?)?상한(?:을)?\s?(?:넘은|초과한|초과)\s?종목(?:이)?"
            r"(?:\s?(?:있어|있나|있나요|뭐야))?",
        ),
        ("get_balance", rf"{_MY}(?:잔고|보유\s?종목|보유\s?현황){_P}{_ASK}"),
        (
            "get_rebalance_plan",
            rf"{_MY}(?:비중\s?)?(?:조절안|조정안|리밸런싱(?:안)?|재분배(?:안)?){_P}{_ASK}",
        ),
        (
            "get_rebalance_plan",
            r"상한(?:에|을)?\s?맞추려면\s?(?:몇\s?주(?:를)?\s?)?팔아야\s?(?:해|돼|하나|하나요)",
        ),
        (
            "get_news",
            rf"{_MY}(?:최근\s?)?(?:보유\s?종목\s?)?(?:최근\s?)?뉴스{_P}{_ASK}",
        ),
        ("get_news", rf"{_TICKER}\s(?:최근\s?)?뉴스{_P}{_ASK}"),
        ("get_prices", rf"{_MY}(?:보유\s?종목\s?)?(?:가격|시세|주가){_P}{_ASK}"),
        ("get_prices", rf"{_TICKER}\s(?:현재\s?)?(?:가격|시세|주가){_P}{_ASK}"),
        ("get_chart_analysis", rf"{_TICKER}\s차트(?:\s?분석)?{_P}{_ASK}"),
        ("get_financials", rf"{_TICKER}\s재무제표{_P}{_ASK}"),
        ("review_sell", rf"{_TICKER}{_P}\s(?:지금\s|이제\s)?(?:좀\s|일부\s)?{_SELL}"),
        (
            "review_sell",
            rf"(?:{_MY}(?:보유\s?)?종목\s?중(?:에|에서)?\s?)?"
            rf"(?:(?:뭘|뭐|무엇을|어떤\s?(?:걸|종목을?))\s?{_SELL}"
            r"|(?:팔|팔아야\s?할)\s?(?:거|것|게|종목)\s?(?:있어|있나|있을까)(?:요)?)",
        ),
        ("get_combined_analysis", rf"{_TICKER}\s종합\s?분석{_P}{_ASK}"),
        ("get_financial_report", rf"{_TICKER}\s재무(?:\s?(?:분석|상태|요약))?{_P}{_ASK}"),
    )
]


def route(text: str) -> tuple[str, dict] | None:
    """(tool name, arguments) when a rule matches the whole sentence, else None."""
    sentence = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip().lower()
    sentence = sentence.rstrip(" ?.!~")
    for tool, pattern in _RULES:
        match = pattern.fullmatch(sentence)
        if match is None:
            continue
        ticker = match.groupdict().get("ticker")
        if ticker is None:
            return tool, {}
        ticker = ticker.upper()
        if ticker in _NOT_TICKERS:
            return None
        return tool, {"tickers": [ticker]} if tool == "get_prices" else {"ticker": ticker}
    return None
