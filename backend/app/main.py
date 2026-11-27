"""HTTP entry point for the local finance assistant."""

from fastapi import FastAPI

from app.schemas.portfolio import ValuationRequest, ValuationResponse
from app.services.portfolio import calculate_portfolio_valuation

app = FastAPI(title="Personal Finance Agent", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    """Report process health; no external services are contacted."""
    return {"status": "ok"}


@app.post(
    "/portfolio/valuation",
    response_model=ValuationResponse,
    summary="Calculate USD portfolio value, unrealized P&L, and weights",
    description=(
        "Uses supplied prices only; no external API calls or persistence. "
        "The documented example is synthetic, not current market data. "
        "Money is rounded per position to cents using ROUND_HALF_UP. "
        "Cash is included in weights and excluded from cost basis and P&L. "
        "Percentage weights are rounded to four decimal places; their sum may differ "
        "slightly from 100. Amounts and quantities must be decimal strings."
    ),
)
def value_portfolio(request: ValuationRequest) -> ValuationResponse:
    return calculate_portfolio_valuation(request)
