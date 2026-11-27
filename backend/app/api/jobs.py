"""One-at-a-time refresh jobs started by an explicit request.

Runs in a daemon thread inside the app process, so it stops when the app stops. There is no
schedule and no background service; finished jobs are kept in memory only.
"""

import secrets
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from app.api.errors import ApiError

MAX_KEPT_JOBS = 20


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, dict[str, Any]] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.Lock()

    def start(
        self,
        kind: str,
        total: int,
        work: Callable[[Callable[[Any], None]], Any],
    ) -> dict[str, Any]:
        """`work(progress)` calls `progress(item)` after each ticker and returns the result."""
        with self._lock:
            if any(job["status"] == "running" for job in self._jobs.values()):
                raise ApiError(409, "job_running", "Another refresh is already running")
            job_id = secrets.token_urlsafe(12)
            job = {
                "id": job_id,
                "kind": kind,
                "status": "running",
                "done": 0,
                "total": total,
                "items": [],
                "result": None,
                "error": None,
                "started_at": datetime.now(UTC).isoformat(),
                "finished_at": None,
            }
            self._jobs[job_id] = job
            for old in list(self._jobs)[:-MAX_KEPT_JOBS]:
                self._jobs.pop(old, None)
                self._threads.pop(old, None)

        def progress(item: Any) -> None:
            with self._lock:
                job["done"] += 1
                job["items"].append(item)

        def run() -> None:
            try:
                result = work(progress)
            except Exception as error:  # report, never crash the server
                with self._lock:
                    job["status"] = "failed"
                    job["error"] = f"{type(error).__name__}: {error}"
            else:
                with self._lock:
                    job["status"] = "succeeded"
                    job["result"] = result
            finally:
                with self._lock:
                    job["finished_at"] = datetime.now(UTC).isoformat()

        thread = threading.Thread(target=run, name=f"finiy-{kind}-{job_id}", daemon=True)
        self._threads[job_id] = thread
        thread.start()
        return self.get(job_id)

    def get(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise ApiError(404, "job_not_found", "Job not found")
            return {**job, "items": list(job["items"])}

    def wait(self, job_id: str, timeout: float = 10) -> dict[str, Any]:
        """For tests and shutdown: block until the job's thread ends."""
        thread = self._threads.get(job_id)
        if thread is not None:
            thread.join(timeout)
        return self.get(job_id)
