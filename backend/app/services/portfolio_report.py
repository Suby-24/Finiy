"""Connect the stored balance and cached prices to the existing valuation function.

No network calls: prices must already be in the cache (refreshed or entered manually).
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from pathlib import Path

from app.schemas.portfolio import ValuationRequest, ValuationResponse
from app.schemas.report import (
    Concentration,
    LimitCheck,
    PortfolioReport,
    TopHolding,
    WeightLimitReport,
)
from app.services.balance_store import load_balance
from app.services.market_cache import latest_prices
from app.services.portfolio import calculate_portfolio_valuation
from app.services.tickers import normalize_ticker

_PCT = Decimal("0.0001")
_TWO = Decimal("0.01")
TOP_N = 3


def pnl_rate(pnl: Decimal, cost: Decimal) -> Decimal | None:
    """Agreed rule: rounded P&L / rounded cost x 100, 2 dp ROUND_HALF_UP; None if cost is 0."""
    if cost <= 0:
        return None
    with localcontext() as context:
        context.prec = 60
        return (pnl / cost * 100).quantize(_TWO, rounding=ROUND_HALF_UP)


def parse_limit(value: str) -> Decimal:
    try:
        limit = Decimal(value)
    except (InvalidOperation, TypeError):
        raise ValueError("Weight limit must be a decimal percentage string") from None
    if not limit.is_finite() or limit <= 0 or limit > 100:
        raise ValueError("Weight limit must be greater than 0 and at most 100 (percent)")
    return limit


def concentration(valuation: ValuationResponse) -> Concentration:
    ranked = sorted(valuation.positions, key=lambda p: (-p.weight_pct, p.ticker))
    top = [TopHolding(ticker=p.ticker, weight_pct=p.weight_pct) for p in ranked[:TOP_N]]
    largest = ranked[0].weight_pct if ranked else Decimal("0.0000")
    top3 = sum((p.weight_pct for p in ranked[:TOP_N]), Decimal("0.0000"))
    hhi = effective = None
    if valuation.securities_value > 0:
        shares = [p.market_value / valuation.securities_value * 100 for p in valuation.positions]
        hhi_exact = sum(share * share for share in shares)
        hhi = hhi_exact.quantize(_TWO, rounding=ROUND_HALF_UP)
        effective = (Decimal(10000) / hhi_exact).quantize(_TWO, rounding=ROUND_HALF_UP)
    return Concentration(
        top_holdings=top,
        largest_weight_pct=largest,
        top3_weight_pct=top3.quantize(_PCT),
        securities_hhi=hhi,
        effective_holdings=effective,
    )


def check_weight_limits(
    valuation: ValuationResponse,
    limits: dict[str, str] | None = None,
    default_limit: str | None = None,
) -> WeightLimitReport:
    """Compare each position's rounded weight (% of total incl. cash) with user-set caps.

    No cap is invented: tickers without a user limit (and no default) are "not_set".
    """
    per_ticker = {normalize_ticker(t): parse_limit(v) for t, v in (limits or {}).items()}
    default = parse_limit(default_limit) if default_limit is not None else None
    held = {p.ticker for p in valuation.positions}
    checks = []
    for position in valuation.positions:
        limit = per_ticker.get(position.ticker, default)
        if limit is None:
            status = "not_set"
        elif position.weight_pct > limit:
            status = "exceeded"
        else:
            status = "within"
        checks.append(
            LimitCheck(
                ticker=position.ticker,
                weight_pct=position.weight_pct,
                limit_pct=limit,
                status=status,
            )
        )
    if not per_ticker and default is None:
        overall = "not_set"
    elif any(c.status == "exceeded" for c in checks):
        overall = "exceeded"
    else:
        overall = "all_within"
    return WeightLimitReport(
        status=overall,
        checks=checks,
        unused_limits=sorted(set(per_ticker) - held),
    )


def build_portfolio_report(
    balance_db: Path,
    market_db: Path,
    *,
    weight_limits: dict[str, str] | None = None,
    default_limit: str | None = None,
) -> PortfolioReport:
    # Validate limits up front so bad input fails even for incomplete reports.
    for value in (weight_limits or {}).values():
        parse_limit(value)
    if default_limit is not None:
        parse_limit(default_limit)

    balance = load_balance(Path(balance_db))
    if balance is None:
        return PortfolioReport(
            status="no_balance",
            balance_date=None,
            balance_updated_at=None,
            prices=[],
            missing_prices=[],
            price_dates=[],
            mixed_price_dates=False,
            valuation=None,
            concentration=None,
            weight_limits=None,
            notes=["No stored balance; import a CSV first"],
        )

    quotes = latest_prices(Path(market_db), [h.ticker for h in balance.holdings])
    found = [q for q in quotes.values() if q is not None]
    missing = [t for t, q in quotes.items() if q is None]
    price_dates = sorted({q.price_date for q in found})
    notes = []
    if len(price_dates) > 1:
        notes.append(
            "Prices come from different dates "
            f"({price_dates[0]} to {price_dates[-1]}); this is not a same-day snapshot"
        )
    older = sorted(q.ticker for q in found if q.price_date < balance.balance_date)
    if older:
        notes.append("Price date is before the balance date for: " + ", ".join(older))
    manual = sorted(q.ticker for q in found if q.source == "manual")
    if manual:
        notes.append("Manually entered prices used for: " + ", ".join(manual))

    valuation = conc = limit_report = total_rate = None
    position_rates: dict = {}
    status = "incomplete"
    if missing:
        notes.append("Valuation not completed; no price for: " + ", ".join(missing))
    else:
        status = "complete"
        valuation = calculate_portfolio_valuation(
            ValuationRequest.model_validate(
                {
                    "currency": "USD",
                    # Earliest price date; cash-only balances fall back to the balance date.
                    "as_of": (price_dates[0] if price_dates else balance.balance_date).isoformat(),
                    "cash": str(balance.cash),
                    "holdings": [
                        {
                            "ticker": h.ticker,
                            "quantity": str(h.quantity),
                            "average_cost": str(h.average_cost),
                            "price": str(quotes[h.ticker].price),
                        }
                        for h in balance.holdings
                    ],
                }
            )
        )
        conc = concentration(valuation)
        total_rate = pnl_rate(valuation.unrealized_pnl, valuation.total_cost_basis)
        position_rates = {
            p.ticker: pnl_rate(p.unrealized_pnl, p.cost_basis) for p in valuation.positions
        }
        limit_report = check_weight_limits(valuation, weight_limits, default_limit)

    return PortfolioReport(
        status=status,
        balance_date=balance.balance_date,
        balance_updated_at=balance.updated_at,
        prices=found,
        missing_prices=missing,
        price_dates=price_dates,
        mixed_price_dates=len(price_dates) > 1,
        valuation=valuation,
        pnl_rate_pct=total_rate,
        position_pnl_rates=position_rates,
        concentration=conc,
        weight_limits=limit_report,
        notes=notes,
    )
