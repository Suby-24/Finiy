"""Gemini API (free tier) REST client for tool selection only.

Request/response shapes follow the official Interactions docs read on 2026-11-27
(aistudio.google.com/docs/function-calling, /docs/api-key). They have NOT been verified with a
live call yet; `build_request` and `parse_response` are the only places to adjust after the first
approved call. Standard library only; the key goes in the x-goog-api-key header.
"""

import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field, replace

API_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
API_KEY_ENV = "GEMINI_API_KEY"
MODEL_ENV = "GEMINI_MODEL"
FALLBACK_MODEL_ENV = "GEMINI_FALLBACK_MODEL"
DEFAULT_MODEL = "gemini-3.6-flash"
DEFAULT_FALLBACK_MODEL = "gemini-3.5-flash-lite"
# Picking a tool needs little reasoning; the 3.6 Flash default is "medium".
THINKING_LEVEL = "minimal"


class GeminiError(RuntimeError):
    """Messages never include the API key."""


class GeminiNotConfigured(GeminiError):
    pass


class GeminiRateLimited(GeminiError):
    pass


class GeminiUnavailable(GeminiError):
    """Temporary failure (408, 5xx or timeout); another model may answer."""


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: object


@dataclass(frozen=True)
class Choice:
    calls: list[ToolCall]
    text: str | None


# (url, headers, body bytes, timeout) -> (HTTP status, body bytes)
HttpPost = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]]


def urllib_post(url: str, headers: dict[str, str], body: bytes, timeout: float):
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(2_000_000)
    except urllib.error.HTTPError as error:
        return error.code, error.read(10_000)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        if isinstance(error, TimeoutError) or isinstance(
            getattr(error, "reason", None), TimeoutError
        ):
            raise GeminiUnavailable(f"No answer within {timeout:g} seconds") from None
        raise GeminiError(f"Network error: {type(error).__name__}") from None


def build_request(model: str, system: str, text: str, tools: list[dict]) -> dict:
    # The API stores requests by default (1 day on the free tier); store=False opts out.
    return {
        "model": model,
        "system_instruction": system,
        "input": text,
        "tools": tools,
        "generation_config": {"thinking_level": THINKING_LEVEL},
        "store": False,
    }


def parse_response(payload: dict) -> Choice:
    """Collect function_call steps and plain text; tolerate unknown step types."""
    steps = payload.get("steps") or payload.get("outputs") or []
    if not isinstance(steps, list):
        raise GeminiError("Unexpected Gemini response")
    calls: list[ToolCall] = []
    texts: list[str] = []
    for step in steps:
        if not isinstance(step, dict):
            continue
        kind = step.get("type")
        if kind == "function_call" and isinstance(step.get("name"), str):
            arguments = step.get("arguments", {})
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments) if arguments.strip() else {}
                except ValueError:
                    pass  # left as a string; tool validation rejects it
            calls.append(ToolCall(step["name"], arguments))
        elif kind in {"text", "model_output"}:
            value = step.get("text")
            if isinstance(value, str) and value.strip():
                texts.append(value.strip())
            for part in step.get("content") or []:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    texts.append(part["text"].strip())
    text = "\n".join(t for t in texts if t) or None
    return Choice(calls=calls, text=text)


@dataclass
class GeminiClient:
    api_key: str = field(repr=False)
    model: str = DEFAULT_MODEL
    http_post: HttpPost = urllib_post
    timeout: float = 15.0
    fallback_model: str | None = None

    @classmethod
    def from_env(cls, **kwargs) -> "GeminiClient":
        key = os.environ.get(API_KEY_ENV, "").strip()
        if not key:
            raise GeminiNotConfigured(f"Set {API_KEY_ENV} to use chat (free Gemini API key)")
        model = os.environ.get(MODEL_ENV, "").strip() or DEFAULT_MODEL
        fallback = os.environ.get(FALLBACK_MODEL_ENV, DEFAULT_FALLBACK_MODEL).strip()
        if fallback == model:
            fallback = ""
        return cls(api_key=key, model=model, fallback_model=fallback or None, **kwargs)

    def fallback(self) -> "GeminiClient | None":
        """The same client on the fallback model, or None when there is none."""
        if self.fallback_model is None:
            return None
        return replace(self, model=self.fallback_model, fallback_model=None)

    def choose(self, system: str, text: str, tools: list[dict]) -> Choice:
        body = json.dumps(build_request(self.model, system, text, tools)).encode()
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}
        status, raw = self.http_post(API_URL, headers, body, self.timeout)
        if status == 429:
            raise GeminiRateLimited("Gemini free-tier limit reached (HTTP 429)")
        if status in (401, 403):
            raise GeminiError(f"Gemini rejected the request (HTTP {status}); check the key")
        if status == 408 or status >= 500:
            raise GeminiUnavailable(f"Gemini returned HTTP {status}")
        if status != 200:
            raise GeminiError(f"Gemini returned HTTP {status}")
        try:
            payload = json.loads(raw)
        except ValueError:
            raise GeminiError("Gemini returned invalid JSON") from None
        if not isinstance(payload, dict):
            raise GeminiError("Unexpected Gemini response")
        return parse_response(payload)
