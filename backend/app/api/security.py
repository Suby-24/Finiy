"""Local access control for /api: Host allow-list, Origin check and JSON-only writes.

Protects against other websites (CSRF, DNS rebinding). It does not stop other programs
running on the same computer, and it is not a login system.
"""

from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.errors import error_response
from app.config import ALLOWED_HOSTS, ALLOWED_ORIGINS

_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class LocalAccessMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host = headers.get("host", "")
        hostname = host.rsplit(":", 1)[0] if not host.startswith("[") else host
        problem = None
        if hostname not in ALLOWED_HOSTS:
            problem = ("forbidden_host", "Requests must use 127.0.0.1 or localhost")
        elif scope["method"] in _WRITE_METHODS:
            if headers.get("origin") not in ALLOWED_ORIGINS:
                problem = ("forbidden_origin", "Changes are only accepted from the local app")
            elif not headers.get("content-type", "").startswith("application/json"):
                problem = ("json_required", "Use Content-Type: application/json")
        if problem:
            response = error_response(403, *problem)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
