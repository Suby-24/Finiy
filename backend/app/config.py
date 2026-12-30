"""Runtime settings for the local app. Paths come from the environment, never from requests."""

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = PROJECT_ROOT / "data" / "private"

# Browser origins of the local UI (Vite dev server) and the API itself.
ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost"})
ALLOWED_ORIGINS = frozenset(
    {
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    }
)


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    demo: bool = False

    @property
    def balance_db(self) -> Path:
        return self.data_dir / "finiy.sqlite3"

    @property
    def market_db(self) -> Path:
        return self.data_dir / "market_cache.sqlite3"

    @property
    def financial_db(self) -> Path:
        return self.data_dir / "financials.sqlite3"

    @property
    def history_db(self) -> Path:
        """Long Stooq daily history for command-line backtests only, apart from the cache."""
        return self.data_dir / "history.sqlite3"

    @property
    def signal_db(self) -> Path:
        """Validation runs and forward records: user results, kept apart from the cache."""
        return self.data_dir / "signal.sqlite3"

    @property
    def report_db(self) -> Path:
        """Saved daily reports: personal amounts, kept apart from the cache."""
        return self.data_dir / "reports.sqlite3"


def load_settings() -> Settings:
    demo = os.environ.get("FINIY_DEMO", "") == "1"
    raw = os.environ.get("FINIY_DATA_DIR", "").strip()
    data_dir = Path(raw).expanduser().resolve() if raw else DEFAULT_DATA_DIR
    if demo and (data_dir == DEFAULT_DATA_DIR or DEFAULT_DATA_DIR in data_dir.parents):
        # Demo data must never be written next to real personal data.
        raise RuntimeError("Demo mode requires FINIY_DATA_DIR outside data/private")
    return Settings(data_dir=data_dir, demo=demo)
