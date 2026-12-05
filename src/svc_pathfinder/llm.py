"""OpenAI-compatible chat client with tool calling.

No vendor SDK: one POST per LLM turn, explicit token usage, explicit tool schema.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from svc_pathfinder.runtime.loop import LLMResponse, LLMToolCall

# Statuses that describe a transient provider condition, never the request.
RETRYABLE_HTTP_STATUSES = frozenset({408, 429})


class LLMError(RuntimeError):
    """An LLM call failed before the model produced an answer.

    ``kind`` tells infrastructure failures that say nothing about the model
    (``timeout``, ``connection``, ``http``) apart from anything else. It stays a
    ``RuntimeError`` so existing handlers keep working.
    """

    kind = "transport"
    http_status: int | None = None


class LLMHTTPError(LLMError):
    """The provider answered with an error status code."""

    kind = "http"

    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"LLM HTTP {status}: {body[:500]}")
        self.http_status = status


class LLMTimeoutError(LLMError):
    """No answer within the client timeout."""

    kind = "timeout"


class LLMConnectionError(LLMError):
    """The request never reached the provider (DNS, connect, reset, TLS)."""

    kind = "connection"


def _to_openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool["description"],
                "parameters": tool["parameters"],
            },
        }
        for tool in tools
    ]


def _to_openai_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for msg in messages:
        role = msg.get("role")
        if role == "assistant" and msg.get("tool_calls"):
            out.append(
                {
                    "role": "assistant",
                    "content": msg.get("content") or "",
                    "tool_calls": [
                        {
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": json.dumps(call["arguments"], ensure_ascii=False),
                            },
                        }
                        for call in msg["tool_calls"]
                    ],
                }
            )
        elif role == "tool":
            out.append(
                {
                    "role": "tool",
                    "tool_call_id": msg.get("tool_call_id"),
                    "content": msg.get("content", ""),
                }
            )
        else:
            out.append({"role": role, "content": msg.get("content", "")})
    return out


class OpenAICompatibleClient:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 2000,
        timeout_seconds: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout_seconds = timeout_seconds
        self.transport = transport  # tests inject a mock transport
        # Model identifiers the provider reports in its responses; ``model`` is
        # only the requested alias (e.g. an alias that moves between versions).
        self.models_seen: set[str] = set()

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tool_choice: str,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": _to_openai_messages(messages),
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        if tools:
            payload["tools"] = _to_openai_tools(tools)
            payload["tool_choice"] = tool_choice

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, transport=self.transport
            ) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(
                f"LLM_TIMEOUT: {type(exc).__name__} after {self.timeout_seconds}s"
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMConnectionError(
                f"LLM_CONNECTION_ERROR: {type(exc).__name__}: {exc}"
            ) from exc
        if response.status_code >= 400:
            raise LLMHTTPError(response.status_code, response.text)
        data = response.json()
        served_model = str(data.get("model") or "")
        if served_model:
            self.models_seen.add(served_model)
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}

        tool_calls: list[LLMToolCall] = []
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            try:
                arguments = json.loads(function.get("arguments") or "{}")
            except json.JSONDecodeError:
                arguments = {}
            tool_calls.append(
                LLMToolCall(
                    id=call.get("id") or f"call-{len(tool_calls)}",
                    name=function.get("name") or "unknown",
                    arguments=arguments,
                )
            )

        usage = data.get("usage") or {}
        return LLMResponse(
            content=message.get("content") or "",
            tool_calls=tool_calls,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            model=served_model,
        )
