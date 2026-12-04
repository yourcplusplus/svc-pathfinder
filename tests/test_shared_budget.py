import json
from pathlib import Path

import pytest

import svc_pathfinder
from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.orchestrator.coordinator import Coordinator
from svc_pathfinder.runtime.guardrails import RunBudget
from svc_pathfinder.runtime.loop import AgentLoop, LLMResponse, LLMToolCall, ScriptedLLM
from svc_pathfinder.runtime.memory import SessionMemory
from svc_pathfinder.runtime.profiles import get_profile
from svc_pathfinder.runtime.schema import (
    AgentStatus,
    HandoffPacket,
    Provenance,
    ResourceRef,
    SpecialistTask,
    ToolStatus,
)
from svc_pathfinder.specialists.backend_workload import SPEC as BACKEND_SPEC
from svc_pathfinder.specialists.service_config import SPEC as SERVICE_SPEC
from svc_pathfinder.specialists.vanilla_agent import SYSTEM_PROMPT as VANILLA_PROMPT
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.registry import build_registry

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures"


def _task() -> SpecialistTask:
    return SpecialistTask(
        incident_id="shared-budget",
        namespace="shop",
        symptom="checkout cannot reach payments",
        target=ResourceRef(kind="Service", namespace="shop", name="payments"),
        handoff=HandoffPacket(
            objective="checkout cannot reach payments",
            context_digest="objective: checkout cannot reach payments",
            token_estimate=8,
        ),
    )


def _final() -> LLMResponse:
    return LLMResponse(
        content=json.dumps(
            {
                "status": "SUCCESS",
                "findings": [],
                "open_questions": [],
                "contradictions": [],
            }
        )
    )


@pytest.mark.asyncio
async def test_two_specialists_share_tool_budget_and_second_cannot_reset():
    shared = RunBudget(
        max_steps=10**9,
        max_tool_calls=1,
        max_input_tokens=200_000,
        max_output_tokens=40_000,
        wall_clock_seconds=90,
    )
    session = SessionMemory()
    backend = FixtureBackend(FIXTURES / "dev" / "selector_mismatch")
    registry = build_registry("professional")

    first = AgentLoop(
        llm=ScriptedLLM(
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
                _final(),
            ]
        ),
        backend=backend,
        registry=registry,
        config=RuntimeConfig(),
        session=session,
        shared_budget=shared,
    )
    first_result = await first.run(_task(), SERVICE_SPEC)

    second = AgentLoop(
        llm=ScriptedLLM(
            [
                LLMResponse(
                    tool_calls=[
                        LLMToolCall(
                            id="t2",
                            name="wl_list_pods",
                            arguments={"namespace": "shop", "label_selector": "app=payments"},
                        )
                    ]
                ),
                _final(),
            ]
        ),
        backend=backend,
        registry=registry,
        config=RuntimeConfig(),
        session=session,
        shared_budget=shared,
    )
    second_result = await second.run(_task(), BACKEND_SPEC)

    assert first_result.tool_calls[0].executed is True
    assert first_result.budget_used.tool_calls == 1
    assert second_result.tool_calls[0].executed is False
    assert second_result.tool_calls[0].status == ToolStatus.ERROR
    assert second_result.tool_calls[0].error_code == "BUDGET_EXHAUSTED"
    assert second_result.budget_used.tool_calls == 0
    assert shared.usage.tool_calls == 1


@pytest.mark.asyncio
async def test_shared_token_budget_accumulates_across_specialists():
    shared = RunBudget(
        max_steps=10**9,
        max_tool_calls=10,
        max_input_tokens=100,
        max_output_tokens=100,
        wall_clock_seconds=90,
    )
    session = SessionMemory()
    backend = FixtureBackend(FIXTURES / "dev" / "selector_mismatch")
    registry = build_registry("professional")

    first = AgentLoop(
        llm=ScriptedLLM(
            [
                LLMResponse(
                    content=json.dumps(
                        {
                            "status": "SUCCESS",
                            "findings": [],
                            "open_questions": [],
                            "contradictions": [],
                        }
                    ),
                    input_tokens=80,
                    output_tokens=10,
                )
            ]
        ),
        backend=backend,
        registry=registry,
        config=RuntimeConfig(),
        session=session,
        shared_budget=shared,
    )
    first_result = await first.run(_task(), SERVICE_SPEC)
    assert first_result.status == AgentStatus.SUCCESS

    second = AgentLoop(
        llm=ScriptedLLM(
            [
                LLMResponse(
                    tool_calls=[
                        LLMToolCall(
                            id="t2",
                            name="svc_get_service",
                            arguments={"namespace": "shop", "name": "payments"},
                        )
                    ],
                    input_tokens=30,
                    output_tokens=5,
                ),
                _final(),
            ]
        ),
        backend=backend,
        registry=registry,
        config=RuntimeConfig(),
        session=session,
        shared_budget=shared,
    )
    second_result = await second.run(_task(), SERVICE_SPEC)

    assert shared.usage.input_tokens == 110
    assert second_result.status == AgentStatus.PARTIAL
    assert "INPUT_TOKEN_BUDGET_EXHAUSTED" in (second_result.error or "")


def test_vanilla_prompt_requires_exact_hypothesis_enum():
    for value in (
        "SERVICE_SELECTOR_MISMATCH",
        "SERVICE_PORT_MISMATCH",
        "SERVICE_PROTOCOL_MISMATCH",
        "ENDPOINTS_NOT_READY",
        "DNS_RESOLUTION_FAILURE",
        "NETWORK_POLICY_DENY",
        "CLIENT_ADDRESS_MISCONFIG",
        "UNKNOWN",
    ):
        assert value in VANILLA_PROMPT
    assert "exactly one of these strings" in VANILLA_PROMPT


@pytest.mark.asyncio
async def test_coordinator_passes_one_budget_to_all_specialists():
    shared = RunBudget(
        max_steps=10**9,
        max_tool_calls=1,
        max_input_tokens=200_000,
        max_output_tokens=40_000,
        wall_clock_seconds=90,
    )
    llm = ScriptedLLM(
        [
            LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="s1",
                        name="svc_get_service",
                        arguments={"namespace": "shop", "name": "payments"},
                    )
                ]
            ),
            _final(),
            LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="b1",
                        name="wl_list_pods",
                        arguments={"namespace": "shop"},
                    )
                ]
            ),
            _final(),
            _final(),
        ]
    )
    coordinator = Coordinator(
        llm=llm,
        backend=FixtureBackend(FIXTURES / "dev" / "selector_mismatch"),
        registry=build_registry("professional"),
        config=RuntimeConfig(),
        profile=get_profile("full_multi"),
        task_budget=shared,
    )
    run = await coordinator.run(
        _task(),
        Provenance(case_id="shared", run_id="shared", tool_backend="fixture", model_id="scripted"),
    )
    assert run.task_budget_used is not None
    assert run.task_budget_used.tool_calls == 1
    assert run.results[0].tool_calls[0].executed is True
    assert run.results[1].tool_calls[0].executed is False
    assert run.results[1].tool_calls[0].error_code == "BUDGET_EXHAUSTED"
