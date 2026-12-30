import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.demo import seed
from app.providers.gemini import GeminiClient, GeminiNotConfigured, GeminiUnavailable
from app.schemas.market import PriceQuote
from tests.api_helpers import ApiClient


class FakeGemini:
    """Captures exactly what would be sent to Gemini; returns scripted responses. No network."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.sent: list[dict] = []

    def post(self, url, headers, body, timeout):
        self.sent.append(json.loads(body))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        if isinstance(response, int):
            return response, b"{}"
        return 200, json.dumps(response).encode()

    def factory(self):
        return GeminiClient(api_key="test-key", model="fake-model", http_post=self.post)

    def factory_with_fallback(self):
        return GeminiClient(
            api_key="test-key", model="main", http_post=self.post, fallback_model="spare"
        )


def call(name, **args):
    return {"type": "function_call", "id": name, "name": name, "arguments": args}


@pytest.fixture
def api(tmp_path: Path) -> ApiClient:
    settings = seed(tmp_path / "demo")
    return ApiClient(settings.data_dir, demo=False)


def asked(sent: dict) -> str:
    """The text of the first user input in one request body."""
    return sent["input"][0]["content"][0]["text"]


def use(api, fake):
    api.app.state.gemini_factory = fake.factory
    return fake


def chat(api, message):
    return api.post("/api/chat", json={"message": message})


def test_read_tool_runs_locally_and_results_not_sent(api) -> None:
    fake = use(api, FakeGemini({"steps": [call("get_portfolio_report")]}))
    body = chat(api, "내 포트폴리오가 어떤지 평가해줘").json()
    assert [r["tool"] for r in body["results"]] == ["get_portfolio_report"]
    assert body["results"][0]["data"]["report"]["status"] == "complete"
    assert body["pending"] == [] and body["error"] is None
    # Exactly one Gemini call, carrying no stored values.
    assert len(fake.sent) == 1
    sent = json.dumps(fake.sent[0], ensure_ascii=False)
    for secret in ("1500", "420", "8730", "510", "29.21"):
        assert secret not in sent


def test_numbers_masked_before_sending(api) -> None:
    fake = use(api, FakeGemini({"steps": [call("get_balance")]}))
    body = chat(api, "현금 $1,500 있고 NVDA 10주 있어. 잔고 보여줘").json()
    assert body["masked_count"] == 2
    assert "[금액]" in body["sent_text"] and "[수량]" in body["sent_text"]
    sent = asked(fake.sent[0])
    assert "1,500" not in sent and "10주" not in sent
    run = api.get("/api/chat/runs").json()["runs"][0]
    assert run["original_text"].startswith("현금 $1,500")  # original stays local only


def test_unlisted_amounts_never_reach_gemini_or_history(api) -> None:
    fake = use(api, FakeGemini({"steps": [call("get_balance")]}, {"steps": [call("get_balance")]}))
    body = chat(api, "현금 1억 5천만원, 계좌 123-456-789, 평단 95").json()
    assert body["sent_text"] == "현금 [금액], 계좌 [숫자], 평단 [숫자]"
    assert body["masked_count"] == 3
    chat(api, "다시 보여줘")
    sent = json.dumps(fake.sent, ensure_ascii=False, default=str)
    assert sent.count("현금 [금액], 계좌 [숫자], 평단 [숫자]") == 2
    assert not any(x in sent for x in ("5천만", "123-456", "평단 95"))
    assert "[비율]" in sent  # the instruction names every token


def test_history_contains_masked_text_and_tool_names_only(api) -> None:
    fake = use(
        api, FakeGemini({"steps": [call("get_portfolio_report")]}, {"steps": [call("get_news")]})
    )
    chat(api, "평가해줘 $2,000")
    chat(api, "그럼 뉴스는?")
    second = asked(fake.sent[1])
    assert "평가해줘 [금액] -> get_portfolio_report" in second
    assert "2,000" not in second and "8730" not in second
    assert second.endswith("Current request: 그럼 뉴스는?")


def test_text_only_answer_returned_as_general(api) -> None:
    use(api, FakeGemini({"steps": [{"type": "text", "text": "가능한 요청 예시를 알려드릴게요."}]}))
    body = chat(api, "안녕").json()
    assert body["text"] == "가능한 요청 예시를 알려드릴게요." and body["results"] == []


def test_unknown_tool_bad_args_and_repeated_calls_rejected(api) -> None:
    calls = [
        call("save_balance", cash="0"),
        call("get_news", days=99),
        call("get_balance"),
        call("get_balance"),
    ]
    use(api, FakeGemini({"steps": calls}, {"steps": []}))
    body = chat(api, "다 해줘").json()
    statuses = [s["status"] for s in body["steps"]]
    assert "rejected" in statuses and "skipped" in statuses
    assert [r["tool"] for r in body["results"]] == ["get_balance"]  # the repeat is not run


def test_external_tool_needs_confirmation(api) -> None:
    use(api, FakeGemini({"steps": [call("refresh_prices", tickers=["voo"])]}))

    class Provider:
        def previous_close(self, ticker):
            from datetime import UTC, date, datetime

            return PriceQuote(
                ticker=ticker,
                price=Decimal("1"),
                price_date=date(2026, 11, 26),
                source="massive",
                fetched_at=datetime.now(UTC),
            )

    started = []
    api.app.state.provider_factory = lambda: started.append(1) or Provider()
    body = chat(api, "가격 갱신해줘").json()
    assert body["results"] == [] and body["pending"][0]["tool"] == "refresh_prices"
    assert started == []  # nothing external until confirmed
    action_id = body["pending"][0]["action_id"]
    assert (
        api.post("/api/chat/confirm", json={"action_id": action_id, "confirm": 1}).status_code
        == 422
    )
    job = api.post("/api/chat/confirm", json={"action_id": action_id, "confirm": True}).json()[
        "job"
    ]
    done = api.app.state.jobs.wait(job["id"])
    assert done["status"] == "succeeded" and started == [1]
    again = api.post("/api/chat/confirm", json={"action_id": action_id, "confirm": True})
    assert again.status_code == 404


def test_external_confirm_blocked_in_demo(tmp_path) -> None:
    settings = seed(tmp_path / "d")
    demo = ApiClient(settings.data_dir, demo=True)
    use(demo, FakeGemini({"steps": [call("refresh_news", days=7)]}))
    action_id = chat(demo, "뉴스 새로 받아줘").json()["pending"][0]["action_id"]
    response = demo.post("/api/chat/confirm", json={"action_id": action_id, "confirm": True})
    assert response.json()["error"]["code"] == "demo_mode"


def test_gemini_errors_reported(api) -> None:
    use(api, FakeGemini(429, 500))
    first = chat(api, "평가해줘").json()
    assert "무료 한도" in first["error"]
    assert "HTTP 500" in chat(api, "평가해줘").json()["error"]


def test_not_configured_and_validation(api) -> None:
    def missing():
        raise GeminiNotConfigured("Set GEMINI_API_KEY")

    api.app.state.gemini_factory = missing
    assert chat(api, "평가").json()["error"]["code"] == "gemini_not_configured"
    use(api, FakeGemini())
    assert chat(api, "   ").status_code == 422
    assert chat(api, "가" * 501).status_code == 422


def test_daily_limit(api, monkeypatch) -> None:
    monkeypatch.setenv("FINIY_GEMINI_DAILY_LIMIT", "1")
    use(api, FakeGemini({"steps": []}, {"steps": []}))
    assert chat(api, "하나").status_code == 200
    response = chat(api, "둘")
    assert response.status_code == 429 and response.json()["error"]["code"] == "daily_limit"
    status = api.get("/api/chat/status").json()
    assert status["used_today"] == 1 and status["daily_limit"] == 1


def test_status_never_shows_key(api, monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret")
    response = api.get("/api/chat/status")
    assert response.json()["configured"] is True and "super-secret" not in response.text


def test_chat_requires_local_origin(api) -> None:
    use(api, FakeGemini({"steps": []}))
    assert (
        api.post("/api/chat", json={"message": "x"}, origin="https://evil.example").status_code
        == 403
    )


def test_rule_request_needs_no_gemini_key_or_quota(api, monkeypatch) -> None:
    def missing():
        raise GeminiNotConfigured("Set GEMINI_API_KEY")

    monkeypatch.setenv("FINIY_GEMINI_DAILY_LIMIT", "0")
    api.app.state.gemini_factory = missing
    for message in api.get("/api/chat/status").json()["quick_requests"]:
        body = chat(api, message).json()
        assert body["error"] is None and len(body["results"]) == 1
        assert body["sent_text"] is None and body["model"] is None
    run = api.get("/api/chat/runs").json()["runs"][0]
    assert run["gemini_called"] == 0 and run["sent_text"] is None and run["status"] == "answered"
    assert api.get("/api/chat/status").json()["used_today"] == 0


def test_rule_request_is_kept_as_context_for_the_next_call(api) -> None:
    fake = use(api, FakeGemini({"steps": [call("get_news")]}))
    chat(api, "VOO 차트 보여줘")
    chat(api, "그 종목 소식도")
    assert "- VOO 차트 보여줘 -> get_chart_analysis" in asked(fake.sent[0])


@pytest.mark.parametrize("failure", [408, 429, 500, 503, GeminiUnavailable("No answer")])
def test_temporary_failure_uses_the_fallback_once(api, failure) -> None:
    fake = FakeGemini(failure, {"steps": [call("get_balance")]})
    api.app.state.gemini_factory = fake.factory_with_fallback
    body = chat(api, "현금 $1,500 말고 잔고 좀 볼 수 있을까").json()
    assert body["error"] is None and body["model"] == "spare"
    assert [r["tool"] for r in body["results"]] == ["get_balance"]
    assert [sent["model"] for sent in fake.sent] == ["main", "spare"]
    for sent in fake.sent:
        assert sent["store"] is False
        assert sent["generation_config"] == {"thinking_level": "low"}
        assert "1,500" not in json.dumps(sent, ensure_ascii=False)
    assert api.get("/api/chat/status").json()["used_today"] == 2


@pytest.mark.parametrize("status", [400, 401, 403])
def test_permanent_failure_does_not_use_the_fallback(api, status) -> None:
    fake = FakeGemini(status)
    api.app.state.gemini_factory = fake.factory_with_fallback
    assert "Gemini 호출 실패" in chat(api, "안녕").json()["error"]
    assert len(fake.sent) == 1


def test_both_models_failing_is_reported_once(api) -> None:
    fake = FakeGemini(503, 503)
    api.app.state.gemini_factory = fake.factory_with_fallback
    body = chat(api, "안녕").json()
    assert "응답하지 않습니다" in body["error"] and body["results"] == []
    assert [s["status"] for s in body["steps"]] == ["failed", "failed"]
    assert api.get("/api/chat/runs").json()["runs"][0]["gemini_called"] == 2


def test_fallback_respects_the_daily_limit(api, monkeypatch) -> None:
    monkeypatch.setenv("FINIY_GEMINI_DAILY_LIMIT", "1")
    fake = FakeGemini(503)
    api.app.state.gemini_factory = fake.factory_with_fallback
    assert "응답하지 않습니다" in chat(api, "안녕").json()["error"]
    assert len(fake.sent) == 1 and chat(api, "안녕").status_code == 429
