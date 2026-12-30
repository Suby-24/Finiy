"""HTTP entry point for the local finance assistant."""

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError

from app.agent.orchestrator import new_history
from app.api import (
    balance,
    chart,
    chat,
    financials,
    limits,
    market,
    profit_marks,
    rebalance,
    refresh,
    reports,
    signal,
    status,
)
from app.api.errors import ApiError, api_error_handler, error_response, validation_issues
from app.api.jobs import JobManager
from app.api.previews import PreviewStore
from app.api.security import LocalAccessMiddleware
from app.config import Settings, load_settings
from app.providers.gemini import GeminiClient
from app.providers.massive import MassiveClient
from app.schemas.portfolio import ValuationRequest, ValuationResponse
from app.services.portfolio import calculate_portfolio_valuation


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(title="Personal Finance Agent", version="0.1.0")
    app.state.settings = settings or load_settings()
    app.state.previews = PreviewStore()
    app.state.jobs = JobManager()
    # Real provider only when a refresh is requested; tests replace this factory.
    app.state.provider_factory = MassiveClient.from_env
    # Gemini is created only when a chat message is sent; tests replace this factory.
    app.state.gemini_factory = GeminiClient.from_env
    app.state.chat_history = new_history()
    app.add_middleware(LocalAccessMiddleware)
    app.add_exception_handler(ApiError, api_error_handler)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, error: RequestValidationError):
        if request.url.path.startswith("/api/"):
            return error_response(
                422, "validation_error", "Invalid request", validation_issues(error)
            )
        # Existing endpoints keep FastAPI's default 422 body.
        return await request_validation_exception_handler(request, error)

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

    app.include_router(status.router)
    app.include_router(balance.router)
    app.include_router(market.router)
    app.include_router(limits.router)
    app.include_router(rebalance.router)
    app.include_router(refresh.router)
    app.include_router(chat.router)
    app.include_router(financials.router)
    app.include_router(chart.router)
    app.include_router(signal.router)
    app.include_router(reports.router)
    app.include_router(profit_marks.router)
    return app


app = create_app()
