"""The agent loop with synthetic filings and a scripted Gemini (no network)."""

import json
import sqlite3
from contextlib import closing

import pytest

from app.agent.digest import CHANGE, OTHER_COSTS
from app.agent.loop import Loop
from app.agent.run_log import add_run, count_gemini_calls_since, list_runs
from app.demo import seed
from app.services.daily_bars import replace_bars
from app.services.financial_parser import parse
from app.services.financial_store import save
from tests.api_helpers import ApiClient
from tests.test_chat import FakeGemini, call, chat, use
from tests.test_financials import sample

ANSWER = "2024년 영업이익률은 18.00%입니다."


def filing(revenue=10_000_000_000, income=1_800_000_000):
    meta, facts = sample()
    gaap = facts["facts"]["us-gaap"]
    for fact in gaap["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"]:
        fact["val"] = revenue
    for fact in gaap["OperatingIncomeLoss"]["units"]["USD"]:
        fact["val"] = income
    return meta, facts


@pytest.fixture
def api(tmp_path) -> ApiClient:
    client = ApiClient(seed(tmp_path / "demo").data_dir, demo=False)
    for ticker in ("ABC", "DEF"):
        save(client.settings.financial_db, parse(ticker, *filing()))
    return client


def steps(*items) -> dict:
    return {"steps": list(items)}


def say(text) -> dict:
    return {"type": "model_output", "content": [{"type": "text", "text": text}]}


def returned(sent: dict) -> list[dict]:
    """What the app returned to the model in one request body, oldest first."""
    return [
        json.loads(item["result"][0]["text"])
        for item in sent["input"]
        if item["type"] == "function_result"
    ]


def ask(api, *responses, message="ABC 이익률이 왜 떨어졌어?"):
    fake = use(api, FakeGemini(*responses))
    return fake, chat(api, message).json()


def test_ratios_then_amounts_then_answer(api) -> None:
    first = steps(
        {"type": "thought", "signature": "abc=="}, call("get_financial_report", ticker="ABC")
    )
    second = steps(call("get_financials", ticker="ABC"))
    fake, body = ask(api, first, second, steps(say(ANSWER + " 매출은 100.0억 달러입니다.")))
    assert body["answer"] == {
        "status": "ok",
        "text": ANSWER + " 매출은 100.0억 달러입니다.",
        "sources": [{"ticker": "ABC", "period_end": "2024-12-31"}],
    }
    assert [r["tool"] for r in body["results"]] == ["get_financial_report", "get_financials"]
    assert (body["gemini_calls"], body["stop_reason"], body["error"]) == (3, "done", None)
    assert body["text"] is None

    sent = fake.sent[2]["input"]
    assert [item["type"] for item in sent] == [
        "user_input",
        "thought",
        "function_call",
        "function_result",
        "function_call",
        "function_result",
    ]
    assert sent[1:3] == first["steps"]  # unchanged
    assert sent[3]["call_id"] == "get_financial_report"
    ratios, amounts = returned(fake.sent[2])
    assert ratios["years"][0]["영업이익률"] == "18.00%"
    assert amounts["years"][0]["영업이익"] == "18.0억 달러"
    assert all("tool_choice" not in s["generation_config"] for s in fake.sent)


def test_yearly_changes_reach_the_model_and_may_be_quoted(api) -> None:
    meta, facts = filing()
    for tag, before, after in (
        ("GrossProfit", 5_000_000_000, 4_900_000_000),
        ("ResearchAndDevelopmentExpense", 1_000_000_000, 2_100_000_000),
    ):
        for fact in facts["facts"]["us-gaap"][tag]["units"]["USD"]:
            fact["val"] = after if fact["end"].startswith("2024") else before
    save(api.settings.financial_db, parse("ABC", meta, facts))
    text = "2024년 연구개발비가 11.0억 달러 늘고 매출총이익이 1.0억 달러 줄었습니다."
    fake, body = ask(api, steps(call("get_financials", ticker="ABC")), steps(say(text)))
    change = returned(fake.sent[1])[0]["years"][0][CHANGE]
    assert (change["연구개발비"], change["매출총이익"]) == ("+11.0억 달러", "-1.0억 달러")
    assert body["answer"]["text"] == text
    for key in (CHANGE, OTHER_COSTS):  # the instruction names the same keys
        assert key in fake.sent[0]["system_instruction"]


def test_compares_companies(api) -> None:
    fake, body = ask(
        api,
        steps(
            call("get_financial_report", ticker="ABC"), call("get_financial_report", ticker="DEF")
        ),
        steps(say("두 회사의 2024년 영업이익률은 18.00%로 같습니다.")),
    )
    assert [s["ticker"] for s in body["answer"]["sources"]] == ["ABC", "DEF"]
    assert len(returned(fake.sent[1])) == 2


def test_only_listed_public_fields_are_sent(api, monkeypatch) -> None:
    """Prices, price ratios, scores, holdings, news and any new field stay on this computer."""
    from datetime import UTC, date, datetime, timedelta

    from app.services import financial_report
    from tests.test_signal_score import make_bars, wave

    bars = make_bars("ABC", wave(306))
    shift = date(2026, 12, 29) - bars[-1].bar_date
    bars = [b.model_copy(update={"bar_date": b.bar_date + shift}) for b in bars]
    assert shift > timedelta(0)
    replace_bars(
        api.settings.market_db, "ABC", bars, bars[0].bar_date, bars[-1].bar_date, datetime.now(UTC)
    )
    original = financial_report.build_report

    def with_new_field(*args):
        data = original(*args)
        data["years"][0]["metrics"]["secret_metric"] = "777.77"
        data["years"][0]["values"]["secret_value"] = "888.88"
        return data | {"held": True, "secret": "999.99"}

    monkeypatch.setattr(financial_report, "build_report", with_new_field)
    fake, body = ask(
        api,
        steps(
            call("get_financial_report", ticker="ABC"),
            call("get_financials", ticker="ABC"),
            call("get_portfolio_report"),
            call("get_news"),
            call("get_chart_analysis", ticker="ABC"),
        ),
        steps(say(ANSWER)),
    )
    assert body["answer"]["status"] == "ok" and len(body["results"]) == 5
    data = body["results"][0]["data"]
    assert data["price"] and data["years"][0]["metrics"]["per"]  # shown, so really withheld
    ratios, amounts, *others = returned(fake.sent[1])
    assert others == [{"status": "shown_on_screen"}] * 3
    assert set(ratios) == set(amounts) == {"status", "ticker", "years"}
    allowed = {"결산일", "공시일", "FCF", "ROE", "ROA", "부채비율", "유동비율", "FCF 이익률"}
    allowed |= {"매출 성장률", "영업이익 성장률", "희석 EPS 성장률", "영업이익률"}
    assert all(set(year) <= allowed for year in ratios["years"])
    allowed = {"결산일", "공시일", "매출", "매출총이익", "연구개발비", "영업이익", "순이익"}
    allowed |= {"영업현금흐름", "설비투자", "총자산", "총부채", "자기자본", "유동자산"}
    allowed |= {"유동부채", "FCF", OTHER_COSTS}
    assert all(set(year) <= allowed | {"희석 EPS", CHANGE} for year in amounts["years"])
    assert all(set(year[CHANGE]) <= allowed for year in amounts["years"][:-1])
    results = json.dumps(returned(fake.sent[1]), ensure_ascii=False)
    title = body["results"][3]["data"]["items"][0]["title"]
    for secret in (data["price"], "777.77", "888.88", "999.99", "held", "8730", title):
        assert secret not in results


def test_wrong_unit_hides_the_answer(api) -> None:
    fake, body = ask(
        api,
        steps(call("get_financials", ticker="ABC")),
        steps(say("2024년 매출은 10.00억 달러입니다.")),
    )
    assert body["answer"]["status"] == "hidden" and body["answer"]["text"] is None
    assert body["stop_reason"] == "answer_hidden" and len(body["results"]) == 1
    assert body["steps"][-1]["detail"] == "10.00억달러" and len(fake.sent) == 2
    assert "10.00억 달러" not in json.dumps(body, ensure_ascii=False)
    # The local log keeps it, to see why answers are hidden.
    run = api.get("/api/chat/runs").json()["runs"][0]
    assert "10.00억 달러" in run["run_steps"][-1]["reply"]


def test_last_call_may_only_answer(api) -> None:
    fake, body = ask(
        api,
        steps(call("get_financial_report", ticker="ABC"), call("get_balance")),
        steps(call("get_financials", ticker="ABC")),
        steps(call("get_news")),
        steps(call("get_prices"), say(ANSWER)),
    )
    choices = [s["generation_config"].get("tool_choice") for s in fake.sent]
    assert choices == [None, None, None, "none"]
    assert body["answer"]["status"] == "ok"
    assert "get_prices" not in [r["tool"] for r in body["results"]]


def test_no_answer_keeps_cards(api) -> None:
    _, body = ask(api, steps(call("get_financials", ticker="ABC")), steps())
    assert body["answer"] is None and body["stop_reason"] == "no_answer"
    assert len(body["results"]) == 1


def test_tool_limit_then_answer(api) -> None:
    calls = [call("explain_metric", metric=m) for m in ("hhi", "top3", "weight", "pnl_rate")]
    calls += [call("get_financials", ticker="ABC"), call("get_balance"), call("get_news")]
    fake, body = ask(api, steps(*calls), steps(say(ANSWER)))
    assert len(body["results"]) == 6
    assert returned(fake.sent[1])[-1] == {"status": "error", "reason": "tool limit reached"}
    assert fake.sent[1]["generation_config"]["tool_choice"] == "none"


def test_repeated_call_is_not_run_again(api) -> None:
    again = steps(call("get_financials", ticker="abc"))  # same after normalizing
    fake, body = ask(api, again, again, steps(say(ANSWER)))
    assert len(body["results"]) == 1
    assert returned(fake.sent[2])[-1] == {"status": "already_returned"}
    assert fake.sent[2]["generation_config"]["tool_choice"] == "none"


def test_companies_are_fixed_by_the_first_step(api) -> None:
    fake, body = ask(
        api,
        steps(call("get_financial_report", ticker="ABC")),
        steps(call("get_financials", ticker="DEF"), call("get_chart_analysis", ticker="DEF")),
        steps(say(ANSWER)),
    )
    assert [r["tool"] for r in body["results"]] == ["get_financial_report"]
    refused = {"status": "error", "reason": "ticker not allowed in this request"}
    assert returned(fake.sent[2])[-2:] == [refused] * 2


def test_at_most_three_companies_but_more_prices(api) -> None:
    calls = [call("get_financials", ticker=t) for t in ("A", "B", "C", "D")]
    fake, body = ask(api, steps(*calls), steps(say("저장된 자료가 없습니다.")))
    assert [r["status"] for r in returned(fake.sent[1])] == ["no_data"] * 3 + ["error"]
    assert body["answer"]["text"] == "저장된 자료가 없습니다." and body["answer"]["sources"] == []
    fake, body = ask(api, steps(call("get_prices", tickers=["A", "B", "C", "D", "E"])))
    assert len(body["results"][0]["data"]["prices"]) == 5 and len(fake.sent) == 1


def test_bad_arguments_can_be_corrected(api) -> None:
    fake, body = ask(
        api,
        steps(call("get_financials", ticker="not a ticker"), call("nope")),
        steps(call("get_financials", ticker="ABC")),
        steps(say(ANSWER.replace("영업이익률은 18.00%", "매출은 100.0억 달러"))),
    )
    assert [r["reason"] for r in returned(fake.sent[1])] == ["invalid arguments", "unknown tool"]
    assert body["answer"]["status"] == "ok"


def test_refresh_waits_for_the_user(api) -> None:
    fake, body = ask(
        api,
        steps(call("get_financials", ticker="NEW")),
        steps(call("refresh_financials", ticker="NEW")),
        message="NEW 회사 재무가 궁금해",
    )
    assert body["pending"][0]["args"] == {"ticker": "NEW"}
    assert body["stop_reason"] == "waiting_for_user" and len(fake.sent) == 2


def test_tool_failure_is_reported_without_details(api, monkeypatch) -> None:
    def broken(*_):
        raise OSError("/private/path")

    monkeypatch.setattr("app.tools.fundamentals.report", broken)
    fake, body = ask(
        api, steps(call("get_financials", ticker="ABC")), steps(say("조회하지 못했습니다."))
    )
    assert returned(fake.sent[1]) == [{"status": "failed"}]
    assert "/private/path" not in json.dumps(fake.sent) and body["results"] == []


def test_later_failure_keeps_cards_and_is_counted(api) -> None:
    fake, body = ask(api, steps(call("get_financials", ticker="ABC")), 503)
    assert "응답하지 않습니다" in body["error"] and len(body["results"]) == 1
    assert body["stop_reason"] == "model_error" and body["answer"] is None
    assert api.get("/api/chat/status").json()["used_today"] == len(fake.sent) == 2


def test_fallback_is_kept_for_later_steps(api) -> None:
    fake = FakeGemini(
        503,
        steps(call("get_financial_report", ticker="ABC")),
        steps(call("get_financials", ticker="ABC")),
        steps(say(ANSWER)),
    )
    api.app.state.gemini_factory = fake.factory_with_fallback
    body = chat(api, "ABC 이익률이 왜 떨어졌어?").json()
    assert [s["model"] for s in fake.sent] == ["main", "spare", "spare", "spare"]
    assert body["gemini_calls"] == 4 and body["answer"]["status"] == "ok"


def test_fallback_on_the_last_call_may_only_answer(api) -> None:
    fake = FakeGemini(
        steps(call("get_financial_report", ticker="ABC")),
        steps(call("get_financials", ticker="ABC")),
        503,
        steps(say(ANSWER)),
    )
    api.app.state.gemini_factory = fake.factory_with_fallback
    assert chat(api, "ABC 이익률이 왜 떨어졌어?").json()["answer"]["status"] == "ok"
    choices = [s["generation_config"].get("tool_choice") for s in fake.sent]
    assert choices == [None, None, None, "none"]


def test_daily_limit_inside_the_loop(api, monkeypatch) -> None:
    monkeypatch.setenv("FINIY_GEMINI_DAILY_LIMIT", "1")
    fake, body = ask(api, steps(call("get_financials", ticker="ABC")))
    assert body["stop_reason"] == "daily_limit" and len(body["results"]) == 1
    assert len(fake.sent) == 1 and chat(api, "안녕").status_code == 429


def test_time_limit(api) -> None:
    now = [0.0]
    timeouts = []
    fake = FakeGemini(
        steps(call("get_financial_report", ticker="ABC")),
        steps(call("get_financials", ticker="ABC")),
    )

    def slow(url, headers, body, timeout):
        timeouts.append(timeout)
        now[0] += [52.0, 7.5][len(timeouts) - 1]
        return fake.post(url, headers, body, timeout)

    client = fake.factory()
    client.http_post = slow
    out = Loop(api.settings, lambda _: "id", clock=lambda: now[0]).run(client, "s", "t", "t", 100)
    assert timeouts == [15.0, 8.0]  # the second call gets only what is left
    assert out.stop_reason == "time_limit" and len(out.results) == 2


def test_steps_are_logged_with_what_was_sent(api) -> None:
    fake, body = ask(api, steps(call("get_financials", ticker="ABC")), steps(say(ANSWER)))
    run = api.get("/api/chat/runs").json()["runs"][0]
    assert run["id"] == body["run_id"] and run["stop_reason"] == body["stop_reason"]
    log = run["run_steps"]
    assert [(s["step"], s["kind"], s["name"]) for s in log] == [
        (1, "model", "fake-model"),
        (2, "tool", "get_financials"),
        (3, "model", "fake-model"),
    ]
    assert log[1]["args"] == {"ticker": "ABC"}
    assert [json.loads(log[1]["sent"])] == returned(fake.sent[1])
    assert [s.get("sent") for s in body["steps"]] == [log[0]["sent"], log[1]["sent"], None, None]
    assert all(s["duration_ms"] >= 0 for s in log)
    chat(api, "ABC 재무 보여줘")  # a rule: no model step, nothing sent
    run = api.get("/api/chat/runs").json()["runs"][0]
    assert run["stop_reason"] == "rule" and [s["kind"] for s in run["run_steps"]] == ["tool"]
    assert run["run_steps"][0]["sent"] is None


def test_sent_means_it_really_left(api, monkeypatch) -> None:
    """Everything shown as sent was in a request, and results of a loop that ended were not."""
    fake, body = ask(
        api,
        steps(call("get_financials", ticker="ABC")),
        503,
        message="평단 $1,500인데 ABC 재무 어때?",
    )
    shown = [s["sent"] for s in body["steps"] if s.get("sent")]
    assert shown[0] == "Current request: 평단 [금액]인데 ABC 재무 어때?"
    assert shown[0] == fake.sent[0]["input"][0]["content"][0]["text"]
    assert json.loads(shown[1]) == returned(fake.sent[1])[0] and len(shown) == 2

    # Cards only, waiting for approval, and the daily limit: the result never left.
    for last in (call("get_balance"), call("refresh_financials", ticker="NEW")):
        fake, body = ask(api, steps(last))
        assert [bool(s.get("sent")) for s in body["steps"]] == [True, False]
    used = api.get("/api/chat/status").json()["used_today"]
    monkeypatch.setenv("FINIY_GEMINI_DAILY_LIMIT", str(used + 1))
    fake, body = ask(api, steps(call("get_financials", ticker="ABC")))
    assert body["stop_reason"] == "daily_limit" and len(fake.sent) == 1
    log = api.get("/api/chat/runs").json()["runs"][0]["run_steps"]
    assert [bool(s["sent"]) for s in log] == [True, False]


RUN = {
    "id": "new",
    "at": "2026-12-30T00:00:00+00:00",
    "original_text": "x",
    "gemini_called": 2,
    "status": "answered",
    "stop_reason": "done",
}
STEP = {"kind": "model", "name": "m", "status": "done", "duration_ms": 1}


def test_old_log_is_upgraded_in_place(tmp_path) -> None:
    from datetime import UTC, datetime

    path = tmp_path / "agent_runs.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE runs (id TEXT PRIMARY KEY, at TEXT NOT NULL, original_text TEXT NOT "
            "NULL, sent_text TEXT, masked INTEGER NOT NULL, model TEXT, gemini_called INTEGER NOT "
            "NULL, status TEXT NOT NULL, tools TEXT NOT NULL, error TEXT, duration_ms INTEGER NOT "
            "NULL)"
        )
        db.execute(
            "INSERT INTO runs VALUES ('old', '2026-12-29T00:00:00+00:00', '예전', NULL, 0, 'm', 1, "
            "'failed', '[]', 'e', 5)"
        )
    assert count_gemini_calls_since(path, datetime(2026, 12, 1, tzinfo=UTC)) == 1
    add_run(path, RUN, [STEP])
    new, old = list_runs(path)
    assert (old["original_text"], old["stop_reason"], old["run_steps"]) == ("예전", None, [])
    assert new["stop_reason"] == "done" and len(new["run_steps"]) == 1


def test_run_and_steps_are_saved_together_or_not_at_all(tmp_path) -> None:
    path = tmp_path / "agent_runs.sqlite3"
    with pytest.raises(sqlite3.IntegrityError):
        add_run(path, RUN, [STEP, STEP | {"kind": "other"}])
    assert list_runs(path) == []
