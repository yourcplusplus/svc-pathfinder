import json
from pathlib import Path

import pytest
import svc_pathfinder

from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.runtime.loop import AgentLoop, LLMResponse, LLMToolCall, ScriptedLLM
from svc_pathfinder.runtime.memory import SessionMemory
from svc_pathfinder.runtime.schema import (
    AgentStatus,
    HandoffPacket,
    ResourceRef,
    SpecialistTask,
    ToolStatus,
)
from svc_pathfinder.specialists.base import SpecialistSpec
from svc_pathfinder.specialists.service_config import SPEC
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.registry import build_service_registry

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures" / "dev"


def task() -> SpecialistTask:
    return SpecialistTask(
        incident_id="inc-1",
        namespace="shop",
        symptom="checkout cannot reach payments",
        source=ResourceRef(kind="Pod", namespace="shop", name="checkout-1"),
        target=ResourceRef(kind="Service", namespace="shop", name="payments"),
        handoff=HandoffPacket(
            objective="find why checkout cannot reach payments",
            context_digest="objective: find why checkout cannot reach payments",
            token_estimate=10,
        ),
    )


def loop(responses, *, config=None, spec: SpecialistSpec = SPEC) -> tuple[AgentLoop, ScriptedLLM, SessionMemory]:
    llm = ScriptedLLM(responses)
    session = SessionMemory()
    agent_loop = AgentLoop(
        llm=llm,
        backend=FixtureBackend(FIXTURES / "selector_mismatch"),
        registry=build_service_registry(),
        config=config or RuntimeConfig(),
        session=session,
    )
    return agent_loop, llm, session


def final_payload(evidence_id: str = "ev-service_config-001") -> str:
    return json.dumps(
        {
            "status": "SUCCESS",
            "findings": [
                {
                    "hypothesis": "SERVICE_SELECTOR_MISMATCH",
                    "confidence": 0.93,
                    "explanation": "Service selector is app=payments but the backend pod carries app=payment",
                    "evidence_ids": [evidence_id],
                }
            ],
            "open_questions": [],
            "contradictions": [],
        }
    )


@pytest.mark.asyncio
async def test_happy_path_executes_tool_and_returns_finding():
    agent_loop, llm, session = loop(
        [
            LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="t1",
                        name="svc_get_service",
                        arguments={"namespace": "shop", "name": "payments"},
                    )
                ]
            ),
            LLMResponse(content=final_payload()),
        ]
    )
    result = await agent_loop.run(task(), SPEC)
    assert result.status == AgentStatus.SUCCESS
    assert result.findings[0].hypothesis.value == "SERVICE_SELECTOR_MISMATCH"
    assert result.findings[0].evidence_ids == ["ev-service_config-001"]
    assert result.tool_calls[0].status == ToolStatus.SUCCESS
    assert result.tool_calls[0].executed is True
    assert len(result.evidence) == 1
    assert session.events[0].type == "run_start"
    assert session.events[-1].type == "run_end"
    assert llm.calls[0]["tool_choice"] == "auto"


@pytest.mark.asyncio
async def test_last_step_disables_tools():
    spec = SpecialistSpec(
        name=SPEC.name,
        objective=SPEC.objective,
        system_prompt=SPEC.system_prompt,
        allowed_tools=SPEC.allowed_tools,
        max_steps=2,
        max_tool_calls=6,
    )
    agent_loop, llm, _ = loop(
        [
            LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="t1",
                        name="svc_get_service",
                        arguments={"namespace": "shop", "name": "payments"},
                    )
                ]
            ),
            LLMResponse(content=final_payload()),
        ],
        spec=spec,
    )
    await agent_loop.run(task(), spec)
    assert llm.calls[0]["tool_choice"] == "auto"
    assert llm.calls[1]["tool_choice"] == "none"


@pytest.mark.asyncio
async def test_max_steps_without_final_marks_partial():
    spec = SpecialistSpec(
        name=SPEC.name,
        objective=SPEC.objective,
        system_prompt=SPEC.system_prompt,
        allowed_tools=SPEC.allowed_tools,
        max_steps=2,
        max_tool_calls=6,
    )
    agent_loop, _, _ = loop(
        [
            LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="t1",
                        name="svc_get_service",
                        arguments={"namespace": "shop", "name": "payments"},
                    )
                ]
            ),
            LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="t2",
                        name="svc_get_app_yaml",
                        arguments={"namespace": "shop", "name": "payments"},
                    )
                ]
            ),
        ],
        spec=spec,
    )
    result = await agent_loop.run(task(), spec)
    assert result.status == AgentStatus.PARTIAL
    assert result.error == "STEP_BUDGET_EXHAUSTED"


@pytest.mark.asyncio
async def test_unknown_tool_is_blocked_but_loop_finishes():
    agent_loop, _, _ = loop(
        [
            LLMResponse(
                tool_calls=[
                    LLMToolCall(id="t1", name="rm_rf", arguments={"namespace": "shop"})
                ]
            ),
            LLMResponse(
                content=json.dumps(
                    {
                        "status": "SUCCESS",
                        "findings": [],
                        "open_questions": ["rm_rf was blocked by the guardrail"],
                        "contradictions": [],
                    }
                )
            ),
        ]
    )
    result = await agent_loop.run(task(), SPEC)
    assert result.tool_calls[0].status == ToolStatus.FORBIDDEN
    assert result.tool_calls[0].executed is False
    assert result.status == AgentStatus.SUCCESS


@pytest.mark.asyncio
async def test_invalid_model_output_marks_partial_after_one_repair():
    agent_loop, llm, _ = loop(
        [
            LLMResponse(content="this is not json"),
            LLMResponse(content="still not json"),
        ]
    )
    result = await agent_loop.run(task(), SPEC)
    assert result.status == AgentStatus.PARTIAL
    assert result.error is not None and result.error.startswith("MODEL_OUTPUT_INVALID")
    assert llm.calls[-1]["messages"][-1]["content"].startswith("Your previous response")


@pytest.mark.asyncio
async def test_invalid_output_is_repaired_on_second_try():
    agent_loop, _, _ = loop(
        [
            LLMResponse(content="not json"),
            LLMResponse(
                content=json.dumps(
                    {
                        "status": "SUCCESS",
                        "findings": [],
                        "open_questions": ["no finding after repair"],
                        "contradictions": [],
                    }
                )
            ),
        ]
    )
    result = await agent_loop.run(task(), SPEC)
    assert result.status == AgentStatus.SUCCESS
    assert result.error is None


@pytest.mark.asyncio
async def test_every_tool_call_id_gets_a_message_when_budget_exhausts():
    spec = SpecialistSpec(
        name=SPEC.name,
        objective=SPEC.objective,
        system_prompt=SPEC.system_prompt,
        allowed_tools=SPEC.allowed_tools,
        max_steps=3,
        max_tool_calls=1,
    )
    agent_loop, llm, _ = loop(
        [
            LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="t1",
                        name="svc_get_service",
                        arguments={"namespace": "shop", "name": "payments"},
                    ),
                    LLMToolCall(
                        id="t2",
                        name="svc_list_endpoints",
                        arguments={"namespace": "shop", "service": "payments"},
                    ),
                    LLMToolCall(
                        id="t3",
                        name="svc_match_selector",
                        arguments={"namespace": "shop", "service": "payments"},
                    ),
                ]
            ),
            LLMResponse(
                content=json.dumps(
                    {"status": "SUCCESS", "findings": [], "open_questions": [], "contradictions": []}
                )
            ),
        ],
        spec=spec,
    )
    result = await agent_loop.run(task(), spec)
    assert len(result.tool_calls) == 3
    assert result.tool_calls[0].status == ToolStatus.SUCCESS
    assert result.tool_calls[1].error_code == "BUDGET_EXHAUSTED"
    assert result.tool_calls[2].error_code == "BUDGET_EXHAUSTED"
    tool_messages = [
        m for m in llm.calls[1]["messages"] if m.get("role") == "tool"
    ]
    assert {m["tool_call_id"] for m in tool_messages} == {"t1", "t2", "t3"}


@pytest.mark.asyncio
async def test_finding_with_unknown_evidence_id_is_downgraded():
    agent_loop, _, _ = loop(
        [
            LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="t1",
                        name="svc_get_service",
                        arguments={"namespace": "shop", "name": "payments"},
                    )
                ]
            ),
            LLMResponse(content=final_payload("ev-does-not-exist")),
        ]
    )
    result = await agent_loop.run(task(), SPEC)
    assert result.status == AgentStatus.PARTIAL
    assert result.findings == []
    assert any("unknown evidence" in q for q in result.open_questions)
