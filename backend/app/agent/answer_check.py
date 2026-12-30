"""Check that every number in a model's answer was in the data it was given.

A number and its unit must both match: 10.5억 달러 does not pass for 105억 달러. The sign is
ignored because Korean writes a -12% change as "12% 감소". The check cannot tell whether a number
is attached to the right item, or read numbers spelled out as words (두 배).
"""

import re
import unicodedata
from decimal import Decimal

_DATE = re.compile(r"(?<!\d)((?:19|20)\d{2})-(\d{2})-(\d{2})(?!\d)")
_FORM = re.compile(r"(?<![\w-])10-[KQ](?![\w-])", re.IGNORECASE)
_LIST_MARK = re.compile(r"^\s*\d{1,2}[.)]\s+", re.MULTILINE)
_NUMBER = re.compile(
    r"""(?P<number>\d[\d,]*(?:\.\d+)?)\s*
    (?P<unit>
        %\s?p(?![a-z]) | %\s?포인트 | 퍼센트\s?포인트 | % | 퍼센트
      | [조억만천]?\s?달러 | [조억만천]\s?원 | [조억만천] | 원
      | 회계\s?연도 | 개년 | 년 | 월 | 일
    )?""",
    re.VERBOSE | re.IGNORECASE,
)
_UNITS = {"퍼센트": "%", "%포인트": "%p", "퍼센트포인트": "%p", "회계연도": "년"}


def _numbers(text: str) -> set[tuple[Decimal, str]]:
    text = _LIST_MARK.sub("", unicodedata.normalize("NFKC", text))
    text = _FORM.sub(" ", text)
    text = _DATE.sub(lambda m: f" {m[1]}년 {m[2]}월 {m[3]}일 ", text)
    found = set()
    for match in _NUMBER.finditer(text):
        unit = re.sub(r"\s", "", match["unit"] or "").lower()
        unit = _UNITS.get(unit, unit)
        if unit in {"조", "억", "만", "천"}:  # 105억 for 105억 달러
            unit += "달러"
        found.add((Decimal(match["number"].replace(",", "")), unit))
    return found


def unsupported_numbers(answer: str, sent: list[str], question: str = "", years: int = 0) -> list:
    """Numbers in the answer that are not in `sent`, as readable text; empty when all are.

    Years named in the question may be repeated, and so may a period up to `years` long.
    """
    allowed = {number for text in sent for number in _numbers(text)}
    allowed |= {(n, unit) for n, unit in _numbers(question) if unit == "년" and n >= 1900}
    allowed |= {(Decimal(n), unit) for n in range(1, years + 1) for unit in ("년", "개년")}
    return [f"{n}{unit}" for n, unit in sorted(_numbers(answer) - allowed)]
