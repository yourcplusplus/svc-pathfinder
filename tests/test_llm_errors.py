"""LLM failures are typed and every LLM call is timed in the trace.

The runner has to tell a provider outage (retried, never a model result) from a
model that answered badly (a result), and a wall-clock stop caused by one slow
call from one caused by many normal calls.
"""

import json
from pathlib import Path

import httpx
import pytest

import svc_pathfinder
from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.llm import (
    LLMConnectionError,
    LLMHTTPError,
    LLMTimeoutError,
    OpenAICompatibleClient,
)
from svc_pathfinder.runtime.loop import AgentLoop, LLMResponse, LLMToolCall, ScriptedLLM
from svc_pathfinder.runtime.memory import SessionMemory
from svc_pathfinder.runtime.profiles import get_profile
from svc_pathfinder.specialists.single_agent import SingleAgent
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.registry import build_registry
from tests.test_orchestrator import task

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures"
MESSAGES = [{"role": "user", "content": "x"}]
FINAL = json.dumps({"status": "SUCCESS", "findings": [], "open_questions": [], "contradictions": []})


def _client(handler) -> OpenAICompatibleClient:
    return OpenAICompatibleClient(
        base_url="http://llm",
        api_key="k",
        model="alias",
        transport=httpx.MockTransport(handler),
    )


def _body(model: str) -> str:
    return json.dumps(
        {
            "model": model,
            "choices": [{"message": {"content": FINAL}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 3},
        }
    )


def _loop(llm, session: SessionMemory) -> AgentLoop:
    return AgentLoop(
        llm=llm,
        backend=FixtureBackend(FIXTURES / "dev" / "selector_mismatch"),
        registry=build_registry("professional"),
        config=RuntimeConfig(),
        session=session,
        profile=get_profile("enhanced_single"),
    )


class _Failing:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    async def complete(self, messages, tools, tool_choice):
        raise self.exc


def _errors(session: SessionMemory) -> list[dict]:
    return [event.payload for event in session.events if event.type == "error"]


@pytest.mark.asyncio
async def test_http_errors_carry_their_status_and_stay_runtime_errors():
    def handler(request):
        return httpx.Response(429, text="rate limited")

    with pytest.raises(LLMHTTPError) as info:
        await _client(handler).complete(MESSAGES, [], "none")
    assert info.value.http_status == 429
    assert info.value.kind == "http"
    assert isinstance(info.value, RuntimeError)
    assert str(info.value) == "LLM HTTP 429: rate limited"


@pytest.mark.asyncio
async def test_timeouts_and_connection_failures_are_distinct_kinds():
    def slow(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(LLMTimeoutError) as timeout:
        await _client(slow).complete(MESSAGES, [], "none")
    assert (timeout.value.kind, timeout.value.http_status) == ("timeout", None)

    def refused(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(LLMConnectionError) as connection:
        await _client(refused).complete(MESSAGES, [], "none")
    assert (connection.value.kind, connection.value.http_status) == ("connection", None)


@pytest.mark.asyncio
async def test_the_served_model_is_recorded_next_to_the_requested_alias():
    client = _client(lambda request: httpx.Response(200, text=_body("deepseek-v3-1")))
    response = await client.complete(MESSAGES, [], "none")
    assert client.model == "alias"
    assert response.model == "deepseek-v3-1"
    assert client.models_seen == {"deepseek-v3-1"}


@pytest.mark.asyncio
async def test_trace_records_typed_llm_errors_and_their_latency():
    session = SessionMemory()
    result = await SingleAgent(
        _loop(_Failing(LLMHTTPError(503, "upstream")), session)
    ).run(task())

    assert result.error == "LLM_ERROR: LLMHTTPError: LLM HTTP 503: upstream"
    [(kind, status, latency)] = [
        (error["error_kind"], error["http_status"], error["latency_ms"]) for error in _errors(session)
    ]
    assert (kind, status) == ("http", 503)
    assert isinstance(latency, int)

    # Clients that raise plain exceptions (tests, v1.x) are classified by text.
    session = SessionMemory()
    await SingleAgent(
        _loop(_Failing(RuntimeError("LLM HTTP 429: rate limited")), session)
    ).run(task())
    [(kind, status)] = [
        (error["error_kind"], error["http_status"]) for error in _errors(session)
    ]
    assert (kind, status) == ("transport", 429)


@pytest.mark.asyncio
async def test_every_llm_call_is_timed_and_served_models_are_collected():
    llm = ScriptedLLM(
        [
            LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="t1",
                        name="svc_get_service",
                        arguments={"namespace": "shop", "name": "payments"},
                    )
                ],
                model="served-a",
            ),
            LLMResponse(content=FINAL, model="served-b"),
        ]
    )
    session = SessionMemory()
    await SingleAgent(_loop(llm, session)).run(task())

    calls = [event.payload for event in session.events if event.type == "llm_call"]
    assert len(calls) == 2
    assert all(isinstance(call["latency_ms"], int) for call in calls)
    end = [event for event in session.events if event.type == "run_end"][-1]
    assert end.payload["response_models"] == ["served-a", "served-b"]


@pytest.mark.asyncio
async def test_model_output_and_budget_stops_are_tagged():
    session = SessionMemory()
    result = await SingleAgent(
        _loop(ScriptedLLM([LLMResponse(content="not json")] * 2), session)
    ).run(task())
    assert [error["error_kind"] for error in _errors(session)] == ["model_output"]
    assert result.error.startswith("MODEL_OUTPUT_INVALID")

    # Token budget: one huge answer exhausts the input budget before step two.
    session = SessionMemory()
    result = await SingleAgent(
        _loop(
            ScriptedLLM(
                [
                    LLMResponse(
                        tool_calls=[
                            LLMToolCall(
                                id="t1",
                                name="svc_get_service",
                                arguments={"namespace": "shop", "name": "payments"},
                            )
                        ],
                        input_tokens=300_000,
                    ),
                    LLMResponse(content=FINAL),
                ]
            ),
            session,
        )
    ).run(task())
    assert [error["error_kind"] for error in _errors(session)] == ["budget"]
    assert result.error == "INPUT_TOKEN_BUDGET_EXHAUSTED"

    # Step budget: tool calls until the last step, never a final answer.
    call = LLMResponse(
        tool_calls=[
            LLMToolCall(id="t1", name="svc_get_service", arguments={"namespace": "shop", "name": "payments"})
        ]
    )
    session = SessionMemory()
    result = await SingleAgent(_loop(ScriptedLLM([call] * 16), session)).run(task())
    assert [error["error_kind"] for error in _errors(session)] == ["budget"]
    assert result.error == "STEP_BUDGET_EXHAUSTED"
