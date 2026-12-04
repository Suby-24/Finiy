"""Shared helpers for /api tests: an app on a temp data dir and a local-origin client."""

import asyncio
from pathlib import Path

import httpx

from app.config import Settings
from app.main import create_app

ORIGIN = "http://127.0.0.1:5173"


class ApiClient:
    def __init__(self, data_dir: Path, demo: bool = False) -> None:
        self.app = create_app(Settings(data_dir=data_dir, demo=demo))
        self.settings = self.app.state.settings

    def request(self, method: str, path: str, *, host="127.0.0.1:8000", origin=ORIGIN, **kw):
        headers = kw.pop("headers", {})
        if origin is not None:
            headers.setdefault("Origin", origin)

        async def run() -> httpx.Response:
            transport = httpx.ASGITransport(app=self.app)
            async with httpx.AsyncClient(transport=transport, base_url=f"http://{host}") as c:
                return await c.request(method, path, headers=headers, **kw)

        return asyncio.run(run())

    def get(self, path: str, **kw):
        return self.request("GET", path, **kw)

    def post(self, path: str, json=None, **kw):
        return self.request("POST", path, json=json, **kw)

    def delete(self, path: str, **kw):
        return self.request("DELETE", path, **kw)
