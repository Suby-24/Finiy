import json
from pathlib import Path

import pytest

import app.tools  # noqa: F401  (registers tools)
from app.config import Settings
from app.demo import seed
from app.tools.registry import ToolArgsError, all_tools, declarations, get_tool, validate_args


@pytest.fixture
def demo(tmp_path: Path) -> Settings:
    return seed(tmp_path / "demo")


def test_declarations_are_fixed_and_contain_no_user_data(demo) -> None:
    text = json.dumps(declarations(), ensure_ascii=False)
    for value in ("1500", "420", "VOO", "NVDA", "510"):
        assert value not in text
    names = {d["name"] for d in declarations()}
    assert names == {t.name for t in all_tools()}
    assert "save_balance" not in names and all(
        "title" not in json.dumps(d["parameters"]) for d in declarations()
    )


def test_only_read_and_external_permissions() -> None:
    perms = {t.name: t.permission for t in all_tools()}
    assert {n for n, p in perms.items() if p == "external"} == {
        "refresh_prices",
        "refresh_news",
        "refresh_financials",
    }
    assert all(get_tool(n).run is not None for n, p in perms.items() if p == "read")


@pytest.mark.parametrize(
    "name, raw",
    [
        ("get_news", {"days": 31}),
        ("get_news", {"ticker": "../x"}),
        ("get_prices", {"tickers": ["A"] * 11}),
        ("explain_metric", {"metric": "sharpe"}),
        ("open_screen", {"screen": "settings"}),
        ("get_balance", {"extra": 1}),
        ("get_balance", "not-an-object"),
    ],
)
def test_invalid_args_rejected(name, raw) -> None:
    with pytest.raises(ToolArgsError):
        validate_args(get_tool(name), raw)


def test_read_tools_run_locally(demo) -> None:
    def run(name, raw=None):
        spec = get_tool(name)
        return spec.run(demo, validate_args(spec, raw))

    assert run("get_portfolio_report")["data"]["report"]["status"] == "complete"
    assert len(run("get_balance")["data"]["balance"]["holdings"]) == 4
    prices = run("get_prices", {"tickers": ["voo", "QQQ"]})["data"]
    assert [p["ticker"] for p in prices["prices"]] == ["VOO", "QQQ"] and prices["not_held"] == [
        "QQQ"
    ]
    assert run("get_news", {"ticker": "aapl"})["data"]["tickers"][0]["ticker"] == "AAPL"
    assert run("explain_metric", {"metric": "hhi"})["data"]["title"] == "HHI"
    assert run("open_screen", {"screen": "balance", "reason": "edit_balance"})["kind"] == "screen"
