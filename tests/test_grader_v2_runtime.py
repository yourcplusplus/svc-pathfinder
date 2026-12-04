import json
from pathlib import Path

import pytest

import svc_pathfinder
from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.runtime.loop import AgentLoop, LLMResponse, LLMToolCall, ScriptedLLM
from svc_pathfinder.runtime.memory import SessionMemory
from svc_pathfinder.runtime.profiles import get_profile
from svc_pathfinder.runtime.schema import HandoffPacket, ResourceRef, SpecialistTask
from svc_pathfinder.specialists.single_agent import SingleAgent
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.registry import build_registry

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures"


def _task() -> SpecialistTask:
    return SpecialistTask(
        incident_id="trace-test",
        namespace="shop",
        symptom="checkout cannot reach payments",
        source=ResourceRef(kind="Pod", namespace="shop", name="checkout-1"),
        target=ResourceRef(kind="Service", namespace="shop", name="payments"),
        target_port=8080,
        handoff=HandoffPacket(
            objective="checkout cannot reach payments",
            context_digest="objective: checkout cannot reach payments",
            token_estimate=8,
        ),
    )


@pytest.mark.asyncio
async def test_agent_loop_emits_observations_and_context_snapshots():
    llm = ScriptedLLM(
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
                content=json.dumps(
                    {
                        "status": "SUCCESS",
                        "findings": [],
                        "open_questions": ["need more evidence"],
                        "contradictions": [],
                    }
                )
            ),
        ]
    )
    session = SessionMemory()
    loop = AgentLoop(
        llm=llm,
        backend=FixtureBackend(FIXTURES / "dev" / "selector_mismatch"),
        registry=build_registry("professional"),
        config=RuntimeConfig(),
        session=session,
        profile=get_profile("enhanced_single"),
    )
    result = await SingleAgent(loop).run(_task())

    assert result.observations
    assert result.observations[0].tool == "svc_get_service"
    assert "Service" in result.observations[0].output_text
    assert result.observations[0].evidence_ids
    event_types = [event.type for event in session.events]
    assert "context_snapshot" in event_types
    run_end = [event for event in session.events if event.type == "run_end"][-1]
    assert "cited_evidence_ids" in run_end.payload
    assert "handoff_evidence_used" in run_end.payload
