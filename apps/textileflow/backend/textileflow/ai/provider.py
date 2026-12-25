"""A small client for any OpenAI-compatible chat endpoint: the local model server by default.

There is no fallback. If the mode is not FULL_AI, or the endpoint fails, callers get an error that says so;
nothing here invents an answer.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx
from garmentos_integration import hardening

from ..config import LOCAL_LLM_NAME, LOCAL_LLM_URL, get_settings
from ..errors import DomainError


class AiUnavailable(DomainError):
    status = 503


@dataclass
class Reply:
    content: str
    tool_calls: list[dict] = field(default_factory=list)
    finish_reason: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0


def describe() -> dict:
    s = get_settings()
    local = s.llm_url.rstrip("/") == LOCAL_LLM_URL
    name = s.llm_name or (LOCAL_LLM_NAME if local else s.llm_model)
    return {"mode": s.mode, "provider": urlsplit(s.llm_url).netloc, "model": name}


def require_ai() -> None:
    if get_settings().mode != "FULL_AI":
        raise AiUnavailable(
            "ai_off",
            "AI answers are off in this mode. Set TEXTILEFLOW_MODE=FULL_AI and start a model (`make llm`).",
        )


def chat(
    messages: list[dict],
    *,
    tools: list[dict] | None = None,
    max_tokens: int = 400,
    transport: httpx.BaseTransport | None = None,
) -> Reply:
    """One chat completion at temperature 0. `transport` exists for unit tests of the code around the model."""
    require_ai()
    s = get_settings()
    refused = hardening.remote_model_refused(s.llm_url, s.allow_remote_llm)
    if refused:
        raise AiUnavailable("remote_model_refused", refused)
    body: dict = {"model": s.llm_model, "messages": messages, "max_tokens": max_tokens, "temperature": 0}
    if tools:
        body["tools"] = tools
    headers = {"Authorization": f"Bearer {s.llm_api_key.get_secret_value()}"} if s.llm_api_key else {}
    started = time.perf_counter()
    try:
        with httpx.Client(timeout=s.llm_timeout_seconds, transport=transport) as client:
            response = client.post(f"{s.llm_url.rstrip('/')}/chat/completions", json=body, headers=headers)
    except httpx.TimeoutException as e:
        raise AiUnavailable(
            "ai_timeout", f"The model did not answer within {s.llm_timeout_seconds:.0f} s"
        ) from e
    except httpx.HTTPError as e:
        raise AiUnavailable(
            "ai_unreachable", "The model server cannot be reached. Is `make llm` running?"
        ) from e
    if response.status_code != 200:
        raise AiUnavailable("ai_error", f"The model server answered {response.status_code}")
    try:
        data = response.json()
        choice = data["choices"][0]
        message = choice["message"]
    except (ValueError, KeyError, IndexError) as e:
        raise AiUnavailable("ai_bad_reply", "The model server sent a reply in an unknown format") from e
    usage = data.get("usage") or {}
    return Reply(
        content=(message.get("content") or "").strip(),
        tool_calls=message.get("tool_calls") or [],
        finish_reason=choice.get("finish_reason", ""),
        prompt_tokens=int(usage.get("prompt_tokens", 0)),
        completion_tokens=int(usage.get("completion_tokens", 0)),
        latency_ms=round((time.perf_counter() - started) * 1000),
    )
