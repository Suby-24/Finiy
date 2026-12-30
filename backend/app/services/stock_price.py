"""Latest known price of one stock for the chat price card. Local data only, no network.

The free Massive plan has daily closes only, so this is never a live price. The later of the
stored price and the last daily bar is used, and the stored one wins a tie, the same as in the
financial analysis.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext

from app.config import Settings
from app.services.daily_bars import eastern_date, load_bars
from app.services.market_cache import latest_price, previous_price
from app.services.tickers import normalize_ticker


def last_weekday_before(day: date) -> date:
    """The latest day whose close can be expected. Market holidays are not known here."""
    day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def price_card(cfg: Settings, ticker: str, now: datetime | None = None) -> dict:
    """`previous` is only the close of the trading day right before, so a gap in the stored data
    gives no change rather than a misleading one."""
    ticker = normalize_ticker(ticker)
    stored, bars = latest_price(cfg.market_db, ticker), load_bars(cfg.market_db, ticker)
    bar = bars[-1] if bars else None
    price = day = source = None
    if stored and (bar is None or stored.price_date >= bar.bar_date):
        price, day, source = stored.price, stored.price_date, stored.source
    elif bar:
        price, day, source = bar.close, bar.bar_date, "daily_bar"

    previous = previous_day = change_pct = None
    if day:
        earlier = next((b for b in reversed(bars) if b.bar_date < day), None)
        # Between two stored bars nothing is missing, so this also holds after a holiday.
        adjacent = earlier is not None and any(b.bar_date == day for b in bars)
        if earlier:
            previous, previous_day = earlier.close, earlier.bar_date
        older = previous_price(cfg.market_db, ticker) if source != "daily_bar" else None
        if older and older.source != "manual" and (not earlier or older.price_date > previous_day):
            previous, previous_day, adjacent = older.price, older.price_date, False
        if previous_day and not adjacent and previous_day < last_weekday_before(day):
            previous = previous_day = None
    if previous:
        with localcontext() as context:
            context.prec = 60
            change_pct = ((price - previous) / previous * 100).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )

    expected = last_weekday_before(eastern_date(now or datetime.now(UTC)))
    return {
        "ticker": ticker,
        "price": str(price) if price is not None else None,
        "price_date": day.isoformat() if day else None,
        "source": source,
        "previous_date": previous_day.isoformat() if previous_day else None,
        "change": str(price - previous) if previous else None,
        "change_pct": str(change_pct) if change_pct is not None else None,
        "bar_date": bar.bar_date.isoformat() if bar else None,
        "expected_date": expected.isoformat(),
        # The demo has made-up prices and no outside connection.
        "stale": not cfg.demo and (day is None or day < expected),
    }
