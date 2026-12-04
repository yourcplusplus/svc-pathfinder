import json
from pathlib import Path

import pytest

import svc_pathfinder
from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.orchestrator.coordinator import Coordinator
from svc_pathfinder.runtime.loop import LLMResponse, LLMToolCall, ScriptedLLM
from svc_pathfinder.runtime.memory import HandoffBuilder
from svc_pathfinder.runtime.schema import (
    AgentStatus,
    Finding,
    HandoffPacket,
    ResourceRef,
    RootCauseCategory,
    SpecialistResult,
)
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.registry import build_registry
from tests.test_orchestrator import provenance, task

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures" / "dev"


def test_handoff_builder_carries_facts_and_evidence():
    result = SpecialistResult(
        agent="service_config",
        status=AgentStatus.SUCCESS,
        findings=[
            Finding(
                agent="service_config",
                hypothesis=RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
                confidence=0.9,
                explanation="selector app=payments matches no pod",
                evidence_ids=["ev-1"],
                target=ResourceRef(kind="Service", namespace="shop", name="payments"),
            )
        ],
        evidence=[],
        handoff=HandoffPacket(objective="x", context_digest="x", token_estimate=1),
    )
    packet = HandoffBuilder.from_results(
        objective="checkout cannot reach payments", results=[result], target_port=8080
    )
    assert packet.confirmed_facts
    assert "SERVICE_SELECTOR_MISMATCH" in packet.context_digest
    assert "ev-1" in packet.evidence_ids
    assert "target_port: 8080" in packet.context_digest


@pytest.mark.asyncio
async def test_second_specialist_receives_first_handoff():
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
                        "findings": [
                            {
                                "hypothesis": "SERVICE_SELECTOR_MISMATCH",
                                "confidence": 0.93,
                                "explanation": "selector app=payments matches no pod",
                                "evidence_ids": ["ev-service_config-001"],
                            }
                        ],
                        "open_questions": [],
                        "contradictions": [],
                    }
                )
            ),
            LLMResponse(
                content=json.dumps(
                    {"status": "SUCCESS", "findings": [], "open_questions": [], "contradictions": []}
                )
            ),
        ]
    )
    coordinator = Coordinator(
        llm=llm,
        backend=FixtureBackend(FIXTURES / "selector_mismatch"),
        registry=build_registry(),
        config=RuntimeConfig(),
    )
    run = await coordinator.run(task(), provenance())

    assert any(e.type == "handoff" for e in run.session.events)
    handoff_event = next(e for e in run.session.events if e.type == "handoff")
    assert handoff_event.payload["confirmed_facts"] == 1
    assert "ev-service_config-001" in handoff_event.evidence_ids

    # The backend specialist's first LLM call must see the service handoff.
    backend_messages = llm.calls[2]["messages"]
    combined = "\n".join(str(m.get("content", "")) for m in backend_messages)
    assert "SERVICE_SELECTOR_MISMATCH" in combined
    assert "ev-service_config-001" in combined
