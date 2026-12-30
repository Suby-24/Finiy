import json
import urllib.error
import urllib.request

import pytest

from app.providers.gemini import (
    API_URL,
    GeminiClient,
    GeminiError,
    GeminiNotConfigured,
    GeminiRateLimited,
    GeminiUnavailable,
    parse_response,
    urllib_post,
)


def fake(status=200, payload=None, calls=None):
    def post(url, headers, body, timeout):
        if calls is not None:
            calls.append((url, headers, json.loads(body)))
        raw = payload if isinstance(payload, bytes) else json.dumps(payload or {}).encode()
        return status, raw

    return post


def test_request_shape_and_key_in_header_only() -> None:
    calls = []
    client = GeminiClient(
        api_key="k-secret", model="m1", http_post=fake(payload={"steps": []}, calls=calls)
    )
    client.choose("SYS", "현재 요청: 내 포트폴리오", [{"type": "function", "name": "t"}])
    url, headers, body = calls[0]
    assert url == API_URL and "k-secret" not in url
    assert headers["x-goog-api-key"] == "k-secret"
    assert body == {
        "model": "m1",
        "system_instruction": "SYS",
        "input": "현재 요청: 내 포트폴리오",
        "tools": [{"type": "function", "name": "t"}],
        "generation_config": {"thinking_level": "minimal"},
        "store": False,
    }
    assert "k-secret" not in repr(client)


def test_parse_function_calls_and_text() -> None:
    choice = parse_response(
        {
            "steps": [
                {"type": "thought", "text": "ignored"},
                {"type": "function_call", "id": "1", "name": "get_news", "arguments": {"days": 7}},
                {
                    "type": "function_call",
                    "id": "2",
                    "name": "get_prices",
                    "arguments": '{"tickers": ["VOO"]}',
                },
                {"type": "model_output", "content": [{"type": "text", "text": "확인할게요"}]},
            ]
        }
    )
    assert [(c.name, c.arguments) for c in choice.calls] == [
        ("get_news", {"days": 7}),
        ("get_prices", {"tickers": ["VOO"]}),
    ]
    assert choice.text == "확인할게요"


def test_parse_text_only_and_empty() -> None:
    assert parse_response({"steps": [{"type": "text", "text": "안녕하세요"}]}).text == "안녕하세요"
    empty = parse_response({})
    assert empty.calls == [] and empty.text is None


@pytest.mark.parametrize(
    "status, payload, error",
    [
        (429, {}, GeminiRateLimited),
        (403, {}, GeminiError),
        (500, {}, GeminiUnavailable),
        (200, b"nope", GeminiError),
        (200, {"steps": "x"}, GeminiError),
    ],
)
def test_errors(status, payload, error) -> None:
    client = GeminiClient(api_key="k-secret", http_post=fake(status, payload))
    with pytest.raises(error) as info:
        client.choose("s", "t", [])
    assert "k-secret" not in str(info.value)


def test_from_env(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(GeminiNotConfigured):
        GeminiClient.from_env()
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    client = GeminiClient.from_env()
    assert client.model == "gemini-3.5-flash-lite"


def test_fallback_model_from_env(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_FALLBACK_MODEL", raising=False)
    client = GeminiClient.from_env()
    assert (client.model, client.fallback().model) == ("gemini-3.6-flash", "gemini-3.5-flash-lite")
    assert client.fallback().fallback() is None
    for off in ("", "gemini-3.6-flash"):  # turned off, or the same model
        monkeypatch.setenv("GEMINI_FALLBACK_MODEL", off)
        assert GeminiClient.from_env().fallback() is None


@pytest.mark.parametrize(
    ("raised", "temporary"),
    [
        (TimeoutError(), True),
        (urllib.error.URLError(TimeoutError()), True),
        (urllib.error.URLError(OSError("no route")), False),
    ],
)
def test_only_timeouts_count_as_temporary(monkeypatch, raised, temporary) -> None:
    def fail(*_, **__):
        raise raised

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    with pytest.raises(GeminiError) as info:
        urllib_post("https://example.invalid", {}, b"", 1)
    assert isinstance(info.value, GeminiUnavailable) is temporary
