"""Tool contracts for the chat assistant.

Gemini sees each tool's name, description and argument schema (fixed text; no user data). It sees
a result only for tools with a `digest`, and then only the digest (agent/digest.py).
Arguments it proposes are validated with the Pydantic model before anything runs.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from app.config import Settings

# read: local, no side effects. external: contacts Massive; needs the user's confirmation.
Permission = Literal["read", "external"]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    permission: Permission
    # For read tools: returns the result shown locally. External tools run via confirmed jobs.
    run: Callable[[Settings, Any], dict] | None = None
    # Public data only: (ticker, result data) -> what Gemini may read before its next step.
    digest: Callable[[str, dict | None], dict] | None = None


class ToolArgsError(ValueError):
    pass


_REGISTRY: dict[str, ToolSpec] = {}


def register(spec: ToolSpec) -> ToolSpec:
    if spec.name in _REGISTRY:
        raise ValueError(f"Duplicate tool {spec.name}")
    _REGISTRY[spec.name] = spec
    return spec


def get_tool(name: str) -> ToolSpec | None:
    return _REGISTRY.get(name)


def all_tools() -> list[ToolSpec]:
    return list(_REGISTRY.values())


def validate_args(spec: ToolSpec, raw: object) -> BaseModel:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ToolArgsError("Arguments must be an object")
    try:
        return spec.args_model.model_validate(raw)
    except ValidationError as error:
        first = error.errors()[0]
        location = ".".join(str(part) for part in first.get("loc", ()))
        raise ToolArgsError(f"{location}: {first.get('msg')}".strip(": ")) from None


def _clean_schema(schema: dict) -> dict:
    """Keep the JSON Schema subset function-calling APIs accept (no titles/defaults/$defs)."""
    cleaned: dict = {}
    for key, value in schema.items():
        if key in {"title", "default", "$defs", "additionalProperties"}:
            continue
        if key == "properties":
            cleaned[key] = {name: _clean_schema(prop) for name, prop in value.items()}
        elif key == "items" and isinstance(value, dict):
            cleaned[key] = _clean_schema(value)
        else:
            cleaned[key] = value
    return cleaned


def declarations() -> list[dict]:
    """Tool declarations sent to the LLM: fixed names, descriptions and argument schemas."""
    return [
        {
            "type": "function",
            "name": spec.name,
            "description": spec.description,
            "parameters": _clean_schema(spec.args_model.model_json_schema()),
        }
        for spec in _REGISTRY.values()
    ]
