"""US ticker normalization shared by imports and external lookups."""

import re

# Letters first, then letters, digits, '.' or '-' (e.g. BRK.B, BF-B); at most 10 characters.
_TICKER_PATTERN = re.compile(r"[A-Z][A-Z0-9.\-]{0,9}")


def normalize_ticker(value: str) -> str:
    """Strip and uppercase; raise ValueError for characters a US ticker never uses."""
    ticker = value.strip().upper()
    if not _TICKER_PATTERN.fullmatch(ticker):
        raise ValueError(
            "Ticker must start with a letter and use only letters, digits, '.' or '-' "
            "(at most 10 characters)"
        )
    return ticker
