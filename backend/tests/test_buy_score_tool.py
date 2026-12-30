"""Buy score in chat and buy/sell questions: synthetic bars and a fake Gemini, no network."""

import json
from decimal import Decimal as D

import pytest

from app.config import Settings
from app.tools.registry import ToolArgsError, get_tool, validate_args
from tests.test_agent_loop import ask, say, steps
from tests.test_api_chart import synthetic_bars
from tests.test_chart_tool import api, bars_ending_below_support, store  # noqa: F401
from tests.test_chat import call


def run(cfg, **args) -> dict:
    spec = get_tool("get_buy_score")
    result = spec.run(cfg, validate_args(spec, args))
    assert result["kind"] == "buy_score"
    return result["data"]


@pytest.fixture
def spy(api):  # noqa: F811
    store(api.settings, "SPY", synthetic_bars("SPY", 270))
    return api


def test_same_score_as_the_analysis_screen(spy) -> None:
    for ticker, held in (("held", True), ("OTHER", False)):
        data = run(spy.settings, ticker=ticker)
        screen = spy.get(f"/api/signal/{ticker}").json()["signal"]
        assert data["status"] == "ok" and data["held"] is held
        assert data["signal"] == {key: screen[key] for key in data["signal"]}
        assert D(data["signal"]["buy_score"]) >= 0 and data["signal"]["buy_verdict"]


def test_no_sell_score_or_private_amounts(spy) -> None:
    text = json.dumps(run(spy.settings, ticker="HELD"))
    assert "sell" not in text
    for private in ("87.65", "7.654", "4321.09"):
        assert private not in text


def test_without_spy_bars_there_is_a_reason_and_no_verdict(api) -> None:  # noqa: F811
    signal = run(api.settings, ticker="OTHER")["signal"]
    assert signal["buy_score"] is None and signal["buy_verdict"] is None
    assert "no_benchmark" in {v["reason"] for v in signal["variables"]}


def test_no_bars_and_demo(api) -> None:  # noqa: F811
    missing = run(api.settings, ticker="NONE")
    assert missing["status"] == "no_bars" and missing["signal"] is None
    demo = run(Settings(data_dir=api.settings.data_dir, demo=True), ticker="HELD")
    assert demo["status"] == "demo" and demo["signal"] is None


@pytest.mark.parametrize("args", [{}, {"ticker": "../x"}, {"ticker": "AAA", "weights": {}}])
def test_bad_arguments_are_rejected(args) -> None:
    with pytest.raises(ToolArgsError):
        validate_args(get_tool("get_buy_score"), args)


def test_the_score_is_shown_but_never_sent(spy) -> None:
    fake, body = ask(
        spy,
        steps(call("get_buy_score", ticker="OTHER"), call("get_financials", ticker="OTHER")),
        steps(say("저장된 재무 자료가 없습니다.")),
    )
    score = next(r for r in body["results"] if r["kind"] == "buy_score")["data"]["signal"]
    assert get_tool("get_buy_score").digest is None
    replies = [i for i in fake.sent[1]["input"] if i["type"] == "function_result"]
    assert json.loads(replies[0]["result"][0]["text"]) == {"status": "shown_on_screen"}
    sent = json.dumps(fake.sent[1]["input"], ensure_ascii=False)
    for private in (score["buy_score"], score["buy_verdict"], score["close"], score["as_of"]):
        assert str(private) not in sent


def test_buy_question_shows_cards_and_sends_only_sec_data(spy) -> None:
    names = ("get_combined_analysis", "get_chart_analysis", "get_financial_report")
    fake, body = ask(
        spy,
        steps(*(call(name, ticker="HELD") for name in names)),
        steps(say("저장된 연간 재무 자료가 없습니다. 판단은 직접 하셔야 합니다.")),
    )
    assert [r["tool"] for r in body["results"]] == list(names)
    replies = [i for i in fake.sent[1]["input"] if i["type"] == "function_result"]
    assert [json.loads(r["result"][0]["text"])["status"] for r in replies] == [
        "shown_on_screen",
        "shown_on_screen",
        "no_data",
    ]
    system = fake.sent[0]["system_instruction"]
    assert "do not refuse" in system and all(name in system for name in (*names, "get_buy_score"))
