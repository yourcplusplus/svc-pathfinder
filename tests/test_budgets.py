import json
from pathlib import Path

import pytest

import svc_pathfinder
from svc_pathfinder.runtime.loop import AgentLoop, LLMResponse, LLMToolCall, ScriptedLLM
from svc_pathfinder.runtime.profiles import get_profile
from svc_pathfinder.runtime.schema import HandoffPacket, ResourceRef, SpecialistTask
from svc_pathfinder.specialists.service_config import SPEC
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.registry import build_service_registry

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures" / "dev"


def _task() -> SpecialistTask:
    return SpecialistTask(
        incident_id="budget-test",
        namespace="shop",
        symptom="checkout cannot reach payments",
        target=ResourceRef(kind="Service", namespace="shop", name="payments"),
        handoff=HandoffPacket(objective="x", context_digest="x", token_estimate=1),
    )


def _final() -> LLMResponse:
    return LLMResponse(
        content=json.dumps(
            {"status": "SUCCESS", "findings": [], "open_questions": [], "contradictions": []}
        )
    )


@pytest.mark.asyncio
async def test_single_profile_allows_more_than_six_tool_calls():
    responses = [
        LLMResponse(
            tool_calls=[
                LLMToolCall(
                    id=f"t{i}",
                    name="svc_get_service",
                    arguments={"namespace": "shop", "name": f"svc-{i}"},
                )
            ]
        )
        for i in range(8)
    ]
    responses.append(_final())
    loop = AgentLoop(
        llm=ScriptedLLM(responses),
        backend=FixtureBackend(FIXTURES / "selector_mismatch"),
        registry=build_service_registry(),
        profile=get_profile("enhanced_single"),
    )
    result = await loop.run(_task(), SPEC)
    assert len(result.tool_calls) == 8
    assert all(call.executed for call in result.tool_calls)
    assert result.status.value == "SUCCESS"


@pytest.mark.asyncio
async def test_cumulative_output_budget_is_not_the_per_call_limit():
    responses = [
        LLMResponse(
            output_tokens=1000,
            tool_calls=[
                LLMToolCall(
                    id=f"t{i}",
                    name="svc_get_service",
                    arguments={"namespace": "shop", "name": f"svc-{i}"},
                )
            ],
        )
        for i in range(6)
    ]
    responses.append(LLMResponse(output_tokens=1000, content=_final().content))
    loop = AgentLoop(
        llm=ScriptedLLM(responses),
        backend=FixtureBackend(FIXTURES / "selector_mismatch"),
        registry=build_service_registry(),
        profile=get_profile("enhanced_single"),
    )
    result = await loop.run(_task(), SPEC)
    assert result.status.value == "SUCCESS"
    assert result.error is None
    assert result.budget_used.output_tokens == 7000
