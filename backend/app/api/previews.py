"""Server-side store of previews awaiting confirmation.

The client only gets an opaque id; the data that will be saved is what the server validated,
so a confirm request cannot swap in different values. Ids expire and are single-use.
"""

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.api.errors import ApiError

PREVIEW_TTL_SECONDS = 600


@dataclass
class _Entry:
    kind: str
    payload: Any
    created: float


class PreviewStore:
    def __init__(
        self, ttl: float = PREVIEW_TTL_SECONDS, clock: Callable[[], float] = time.monotonic
    ):
        self._items: dict[str, _Entry] = {}
        self._lock = threading.Lock()
        self.ttl, self.clock = ttl, clock

    def put(self, kind: str, payload: Any) -> str:
        preview_id = secrets.token_urlsafe(18)
        with self._lock:
            now = self.clock()
            self._items = {k: v for k, v in self._items.items() if now - v.created < self.ttl}
            self._items[preview_id] = _Entry(kind, payload, now)
        return preview_id

    def take(self, kind: str, preview_id: str) -> Any:
        """Remove and return the payload; unknown, expired or wrong-kind ids raise 404/410."""
        with self._lock:
            entry = self._items.pop(preview_id, None)
        if entry is None or entry.kind != kind:
            raise ApiError(
                404, "preview_not_found", "Preview not found or already used; preview again"
            )
        if self.clock() - entry.created >= self.ttl:
            raise ApiError(410, "preview_expired", "Preview expired; preview again")
        return entry.payload
