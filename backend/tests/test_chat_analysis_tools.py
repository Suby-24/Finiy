"""Rebalance plan and combined analysis in chat, on synthetic data (no network)."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.demo import seed
from app.services.combined import SIGNAL_MISSING
from app.services.daily_bars import replace_bars
from app.services.financial_parser import parse
from app.services.financial_store import save
from app.services.limits_store import parse_limits, save_limits
from app.services.market_cache import initialize_market_db
from tests.api_helpers import ApiClient
from tests.test_chat import FakeGemini, call, chat, use
from tests.test_financials import sample
from tests.test_signal_score import make_bars, wave


@pytest.fixture
def api(tmp_path: Path) -> ApiClient:
    return ApiClient(seed(tmp_path / "demo").data_dir, demo=False)


def only_result(api, message) -> dict:
    body = chat(api, message).json()
    assert body["error"] is None and body["model"] is None
    [result] = body["results"]
    return result


def test_plan_matches_the_dashboard(api) -> None:
    save_limits(api.settings.balance_db, parse_limits("10", {}), confirm=True)
    result = only_result(api, "비중 조절안 보여줘")
    assert result["tool"] == "get_rebalance_plan" and result["kind"] == "rebalance"
    data = result["data"]
    assert data.pop("configured") is True
    assert data == api.get("/api/rebalance").json()
    assert any(a["action"] == "sell" and a["quantity"] > 0 for a in data["plan"]["actions"])


def test_plan_without_caps_balance_or_prices(tmp_path, api) -> None:
    save_limits(api.settings.balance_db, parse_limits(None, {}), confirm=True)
    assert only_result(api, "비중 조절안 보여줘")["data"]["configured"] is False
    api.settings.market_db.unlink()
    initialize_market_db(api.settings.market_db)
    data = only_result(api, "비중 조절안 보여줘")["data"]
    assert data["plan"]["status"] == "incomplete" and data["missing_prices"]
    empty = ApiClient(tmp_path / "empty")
    assert only_result(empty, "비중 조절안 보여줘")["data"]["plan"]["status"] == "no_balance"


def test_plan_in_demo_mode(tmp_path) -> None:
    demo = ApiClient(seed(tmp_path / "d").data_dir, demo=True)
    assert only_result(demo, "비중 조절안 보여줘")["data"]["plan"]["status"] == "ok"


def test_plan_chosen_by_gemini_is_not_sent_back(api) -> None:
    fake = use(api, FakeGemini({"steps": [call("get_rebalance_plan")]}, {"steps": []}))
    chat(api, "상한에 맞게 정리하려면 어떻게 하지")
    chat(api, "그다음은?")
    assert "sell_total" not in json.dumps(fake.sent) and len(fake.sent) == 2


def test_combined_leaves_out_buy_and_sell_signals(api) -> None:
    cfg = api.settings
    save(cfg.financial_db, parse("ABC", *sample()))
    bars = make_bars("ABC", wave(306))
    replace_bars(cfg.market_db, "ABC", bars, bars[0].bar_date, bars[-1].bar_date, datetime.now(UTC))
    full = api.get("/api/financials/ABC/combined").json()
    assert SIGNAL_MISSING in full["warnings"]  # no SPY bars
    result = only_result(api, "ABC 종합 분석 보여줘")
    data = result["data"]
    assert result["kind"] == "combined" and data["status"] == "ok"
    assert not {"verdict", "buy", "buy_score", "sell", "conflict", "price_score"} & set(data)
    assert SIGNAL_MISSING not in data["warnings"]
    for key in ("quality", "candidate", "close", "as_of", "filed", "price_range", "position"):
        assert data[key] == full[key]


def test_combined_without_data_and_in_demo_mode(tmp_path, api) -> None:
    data = only_result(api, "ABC 종합 분석 보여줘")["data"]
    assert data["status"] == "no_financials" and data["close"] is None
    demo = ApiClient(seed(tmp_path / "d").data_dir, demo=True)
    data = only_result(demo, "ABC 종합 분석 보여줘")["data"]
    assert data == {"status": "demo", "ticker": "ABC"}


def test_combined_rejects_a_bad_ticker(api) -> None:
    bad = {"steps": [call("get_combined_analysis", ticker="not a ticker")]}
    use(api, FakeGemini(bad, {"steps": []}))
    body = chat(api, "이 회사 종합해서 봐줘").json()
    assert body["results"] == [] and "rejected" in [s["status"] for s in body["steps"]]
