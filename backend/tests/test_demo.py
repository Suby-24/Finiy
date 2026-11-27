from pathlib import Path

import pytest

from app.config import DEFAULT_DATA_DIR
from app.demo import seed
from tests.api_helpers import ApiClient


def test_demo_seed_gives_complete_report_and_news(tmp_path: Path) -> None:
    settings = seed(tmp_path / "demo")
    api = ApiClient(settings.data_dir, demo=True)
    assert api.get("/api/status").json()["demo"] is True
    report = api.get("/api/report").json()["report"]
    assert report["status"] == "complete" and report["mixed_price_dates"] is True
    assert report["weight_limits"]["status"] == "exceeded"
    assert {p["latest"]["source"] for p in api.get("/api/prices").json()["prices"]} == {"demo"}
    assert len(api.get("/api/news").json()["items"]) == 4


def test_demo_refuses_private_or_non_empty(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        seed(DEFAULT_DATA_DIR / "demo-test")
    assert not (DEFAULT_DATA_DIR / "demo-test").exists()
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "file").write_text("keep")
    with pytest.raises(SystemExit):
        seed(tmp_path / "x")
