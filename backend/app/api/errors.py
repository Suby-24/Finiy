"""Uniform JSON errors for /api routes: {"error": {"code", "message", "issues"?}}."""

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ApiError(Exception):
    def __init__(
        self, status: int, code: str, message: str, issues: list[dict] | None = None
    ) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.issues = status, code, message, issues


def error_response(
    status: int, code: str, message: str, issues: list[dict] | None = None
) -> JSONResponse:
    body: dict = {"code": code, "message": message}
    if issues is not None:
        body["issues"] = issues
    return JSONResponse({"error": body}, status_code=status)


async def api_error_handler(_: Request, error: ApiError) -> JSONResponse:
    return error_response(error.status, error.code, error.message, error.issues)


def validation_issues(error: RequestValidationError) -> list[dict]:
    issues = []
    for detail in error.errors():
        location = [str(part) for part in detail.get("loc", ()) if part != "body"]
        issues.append(
            {
                "row": None,
                "field": ".".join(location) or None,
                "message": detail.get("msg", "Invalid value"),
            }
        )
    return issues
