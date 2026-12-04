import json
from pathlib import Path

import pytest
import svc_pathfinder

from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.runtime.loop import AgentLoop, LLMResponse, LLMToolCall, ScriptedLLM
from svc_pathfinder.runtime.schema import HandoffPacket, ResourceRef, SpecialistTask
from svc_pathfinder.specialists.service_config import ServiceConfigAgent
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.registry import build_service_registry

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures" / "dev"


def _task() -> SpecialistTask:
    return SpecialistTask(
        incident_id="inc-selector",
        namespace="shop",
        symptom="checkout gets 'no endpoints available' for payments",
        source=ResourceRef(kind="Pod", namespace="shop", name="checkout-1"),
        target=ResourceRef(kind="Service", namespace="shop", name="payments"),
        handoff=HandoffPacket(
            objective="explain why payments has no endpoints",
            context_digest="objective: explain why payments has no endpoints",
            token_estimate=8,
        ),
    )


@pytest.mark.asyncio
async def test_service_agent_produces_selector_finding_with_evidence():
    llm = ScriptedLLM(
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
                        name="svc_match_selector",
                        arguments={"namespace": "shop", "service": "payments"},
                    ),
                ]
            ),
            LLMResponse(
                content=json.dumps(
                    {
                        "status": "SUCCESS",
                        "findings": [
                            {
                                "hypothesis": "SERVICE_SELECTOR_MISMATCH",
                                "confidence": 0.95,
                                "explanation": (
                                    "Service selector app=payments matches 0 of 2 pods; the backend "
                                    "pod carries app=payment."
                                ),
                                "evidence_ids": ["ev-service_config-001", "ev-service_config-002"],
                            }
                        ],
                        "open_questions": [],
                        "contradictions": [],
                    }
                )
            ),
        ]
    )
    loop = AgentLoop(
        llm=llm,
        backend=FixtureBackend(FIXTURES / "selector_mismatch"),
        registry=build_service_registry(),
        config=RuntimeConfig(),
    )
    result = await ServiceConfigAgent(loop).run(_task())
    assert result.agent == "service_config"
    assert result.findings[0].hypothesis.value == "SERVICE_SELECTOR_MISMATCH"
    assert result.findings[0].confidence == 0.95
    assert len(result.evidence) == 2
    assert result.handoff.evidence_ids == ["ev-service_config-001", "ev-service_config-002"]
    assert result.handoff.confirmed_facts
    assert "app=payments" in result.handoff.confirmed_facts[0].statement
