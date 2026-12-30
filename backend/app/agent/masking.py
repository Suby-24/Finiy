"""Hide numbers in chat text before it leaves the computer (Gemini free tier).

Every digit is hidden except the few expressions a request needs: dates, short periods, ranks
and ticker counts, index names, SEC form names and 52-week highs/lows. Numbers written as words
are hidden only with a unit or a large place value, so ordinary words survive. Rules and known
limits: docs/done/chat-masking-draft.md. The original text stays only in the local run log.
"""

import re
import unicodedata

# Expressions sent as they are.
_KEEP = r"""
    (?P<keep>
        (?<![\d-])(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])(?![\d-])
      | (?<![\d.,-])(?:19|20)\d{2}\s?년(?!\s?치)
      | (?<![\d.,-])(?:1[0-2]|[1-9])\s?월(?![가-힣]*세)
      # "20일 때" or "30일이" may be a price, not a period.
      | (?<![\d.,-])(?:3[01]|[12]\d|[1-9])\s?(?:일(?!\s?(?:때|이|인|경우|주))|days?\b)
      # A bare "2주" means shares.
      | (?<![\d.,-])[1-5]\s?(?:주일(?!\s?때)|주\s?(?:동안|간)|weeks?\b)
      | (?<![\d.,-])(?:1[0-2]|[1-9])\s?(?:개월|달(?!러)|months?\b)
      | (?<![\d.,-])(?:10|[1-9])\s?(?:년|years?\b)
      | (?:상위|top)\s?(?:10|[1-9])
        (?![\d.,%]|\s?(?:주|만|천|억|원|달러|불|퍼|프로))(?:\s?개)?
      | (?<![\d.,-])(?:10|[1-9])\s?(?:개\s?)?종목
      | S&P\s?500(?![\d.,])
      | (?:나스닥|nasdaq)[\s-]?100(?![\d.,])
      | (?:러셀|russell)\s?2000(?![\d.,])
      | (?<![\w-])(?:10-[KQ]|8-K)(?![\w-])
      | (?<![\d.,-])52\s?주\s?(?=(?:신)?(?:최)?(?:고|저))
    )
"""

_DIGITS = r"\d(?:[\d,./:\-]*\d)?"
_PLACE = r"[십백천만억조]"
_DIGIT_WORD = r"[일이삼사오육륙칠팔구]"
_MONEY = r"(?:원|달러|불|유로|엔|usd|krw|eur|dollars?|bucks?)"
_PERCENT = r"(?:%p?|퍼센트|퍼|프로|percent|pct|bps?)"
_SHARES = r"(?:주(?!일|년)|shares?)"
# After a lone 천/만/백 these letters continue an ordinary word (만 원래, 백 프로그램).
_NOT_A_UNIT = (
    r"(?!래|칙|유|인|하|본|문|금|화|자|러|식|가|간|의|당|주|동|요|말|변|그|필|젝|세|덕|토)"
)
_NATIVE = r"(?:한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|스물|스무|서른|마흔|쉰|예순|일흔|여든|아흔)"
_ENGLISH = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen|twenty|thirty"
    r"|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion)"
)

_PATTERN = re.compile(
    _KEEP
    + rf"""
    # Any other digits, with their sign, currency, place values (1억 5천만) and unit.
    | (?P<num>
        (?P<prefix>
            (?:[+\-−]\s?)?(?:[$€£¥₩]|(?:usd|krw|eur)\b)\s?[+\-−]?
          | [+\-−]
        )?
        \.?{_DIGITS}
        (?:\s?{_PLACE}+(?:\s?{_DIGITS}(?=\s?{_PLACE}))?)*
        (?:\s?(?:[kmb]|thousand|million|billion)\b)?
        (?:\s?(?:(?P<num_money>{_MONEY})|(?P<num_pct>{_PERCENT})|(?P<num_qty>{_SHARES})))?
      )
    # Korean numerals with a unit: 오백만원, 천 달러, 삼십 퍼센트.
    | (?P<korean>
        (?:
            (?:{_DIGIT_WORD}?{_PLACE}){{2,}}{_DIGIT_WORD}?
          | {_DIGIT_WORD}{_PLACE}{_DIGIT_WORD}?
          | (?<![가-힣]){_PLACE}(?=\s?(?:{_MONEY}|{_PERCENT}|주){_NOT_A_UNIT})
        )
        \s?(?:(?P<ko_money>{_MONEY})|(?P<ko_pct>{_PERCENT})|(?P<ko_qty>주(?!일|식|가|간)))
      )
    # A large Korean amount without a unit: 오백만.
    | (?P<ko_large>(?:{_DIGIT_WORD}?[십백천])+[만억조](?!에|다행))
    # Native Korean counts of shares: 열 주, 스무주.
    | (?P<native_qty>
        (?<![가-힣]){_NATIVE}{{1,2}}\s?주(?!일|식|가|간|\s?(?:동안|간)|년|주)
      )
    | (?P<english>
        \b{_ENGLISH}(?:[\s-]+(?:and\s+)?{_ENGLISH})*\s+
        (?:(?P<en_money>dollars?|bucks?)|(?P<en_pct>percent|pct)|(?P<en_qty>shares?))\b
      )
    """,
    re.VERBOSE | re.IGNORECASE,
)
_CURRENCY_PREFIX = re.compile(r"[$€£¥₩a-z]", re.IGNORECASE)


def _normalize(text: str) -> str:
    """Full-width and circled digits become plain ones; invisible characters are dropped."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(c for c in text if unicodedata.category(c) != "Cf")


def _label(match: re.Match) -> str:
    group = match.groupdict()
    if group["num_pct"] or group["ko_pct"] or group["en_pct"]:
        return "[비율]"
    if group["num_qty"] or group["ko_qty"] or group["native_qty"] or group["en_qty"]:
        return "[수량]"
    if (
        group["num_money"]
        or group["ko_money"]
        or group["ko_large"]
        or group["en_money"]
        or _CURRENCY_PREFIX.search(group["prefix"] or "")
        or re.search(_PLACE, match.group(0))
    ):
        return "[금액]"
    return "[숫자]"


def mask_numbers(text: str) -> tuple[str, int]:
    """Return (masked text, number of masked spans)."""
    count = 0

    def replace(match: re.Match) -> str:
        nonlocal count
        if match["keep"]:
            return match.group(0)
        count += 1
        return _label(match)

    return _PATTERN.sub(replace, _normalize(text)), count
