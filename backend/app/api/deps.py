"""Shared per-app state for API routers."""

from fastapi import Request

from app.config import Settings


def settings(request: Request) -> Settings:
    return request.app.state.settings
