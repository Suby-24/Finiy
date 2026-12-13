"""Hide amounts and quantities in chat text before it leaves the computer (Gemini free tier).

Kept as-is: dates (2026-11-27), periods (7일, 2주일, 3 months), small plain integers (top 3)
and letters. Percentages (25%, -3.5%, 2%p, 10퍼센트, 5프로, 20 percent) are hidden with their
sign as [비율] (user decision 2026-12-13). The original text stays only in the local run log.
"""

import re

_PATTERN = re.compile(
    r"""
    (?P<date>\d{4}-\d{2}-\d{2})
    | (?P<money>
        \$\s?\d[\d,]*(?:\.\d+)?(?:\s?[kKmMbB])?
        | \d[\d,]*(?:\.\d+)?\s?(?:만|억|천)?\s?(?:원|달러|불|USD|usd|dollars?)
      )
    | (?P<qty>\d[\d,]*(?:\.\d+)?\s?(?:주(?!일)|shares?\b))
    | (?P<period>\d+\s?(?:일|주일|개월|달|년|days?\b|weeks?\b|months?\b|years?\b))
    | (?P<pct>[+\-−]?\d+(?:\.\d+)?\s?(?:%p?|퍼센트|프로|percent\b))
    | (?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+|\d{4,})
    """,
    re.VERBOSE,
)
_LABELS = {"money": "[금액]", "qty": "[수량]", "num": "[숫자]", "pct": "[비율]"}


def mask_numbers(text: str) -> tuple[str, int]:
    """Return (masked text, number of masked spans)."""
    count = 0

    def replace(match: re.Match) -> str:
        nonlocal count
        label = _LABELS.get(match.lastgroup or "")
        if label is None:
            return match.group(0)
        count += 1
        return label

    return _PATTERN.sub(replace, text), count
