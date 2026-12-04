import json
from pathlib import Path

import pytest
import svc_pathfinder

from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.orchestrator.coordinator import Coordinator
from svc_pathfinder.runtime.loop import LLMResponse, LLMToolCall, ScriptedLLM
from svc_pathfinder.runtime.schema import (
    HandoffPacket,
    Provenance,
    ReportStatus,
    ResourceRef,
    SpecialistTask,
)
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.contracts import EvaluatePolicyArgs
from svc_pathfinder.tools.network import NetEvaluatePolicy
from svc_pathfinder.tools.registry import build_registry

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures"


def task(symptom: str = "checkout cannot reach payments") -> SpecialistTask:
    return SpecialistTask(
        incident_id="inc-fixture",
        namespace="shop",
        symptom=symptom,
        source=ResourceRef(kind="Pod", namespace="shop", name="checkout-1"),
        target=ResourceRef(kind="Service", namespace="shop", name="payments"),
        handoff=HandoffPacket(
            objective=symptom,
            context_digest=f"objective: {symptom}",
            token_estimate=8,
        ),
    )


def provenance() -> Provenance:
    return Provenance(
        case_id="fixture", run_id="run-1", tool_backend="fixture", model_id="scripted"
    )


def no_findings(question: str = "") -> str:
    return json.dumps(
        {
            "status": "SUCCESS",
            "findings": [],
            "open_questions": [question] if question else [],
            "contradictions": [],
        }
    )


def test_netpol_fixture_is_a_deterministic_deny():
    backend = FixtureBackend(FIXTURES / "netpol_deny")
    tool = NetEvaluatePolicy()
    result = tool.run(
        backend,
        EvaluatePolicyArgs(
            namespace="shop",
            backend_pod="payments-1",
            source_pod="checkout-1",
            port=8080,
        ),
    )
    assert result.status.value == "SUCCESS"
    assert result.data["decision"] == "DENY"
    assert result.data["matched_policy"] == "deny-payments"
    assert "DENY" in result.summary


@pytest.mark.asyncio
async def test_coordinator_confirms_network_policy_deny():
    llm = ScriptedLLM(
        [
            LLMResponse(content=no_findings()),  # service_config: no finding
            LLMResponse(content=no_findings()),  # backend_workload: no finding
            LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="t1",
                        name="net_evaluate_policy",
                        arguments={
                            "namespace": "shop",
                            "backend_pod": "payments-1",
                            "source_pod": "checkout-1",
                            "port": 8080,
                        },
                    ),
                    LLMToolCall(
                        id="t2",
                        name="net_check_tcp",
                        arguments={
                            "namespace": "shop",
                            "from_pod": "checkout-1",
                            "host": "payments",
                            "port": 8080,
                        },
                    ),
                ]
            ),
            LLMResponse(
                content=json.dumps(
                    {
                        "status": "SUCCESS",
                        "findings": [
                            {
                                "hypothesis": "NETWORK_POLICY_DENY",
                                "confidence": 0.95,
                                "explanation": (
                                    "NetworkPolicy deny-payments selects app=payments and its only "
                                    "ingress rule allows team=trusted; checkout-1 is team=untrusted."
                                ),
                                "evidence_ids": ["ev-dns_network-001", "ev-dns_network-002"],
                            }
                        ],
                        "open_questions": [],
                        "contradictions": [],
                    }
                )
            ),
        ]
    )
    coordinator = Coordinator(
        llm=llm,
        backend=FixtureBackend(FIXTURES / "netpol_deny"),
        registry=build_registry(),
        config=RuntimeConfig(),
    )
    run = await coordinator.run(task(), provenance())
    assert run.report.status == ReportStatus.CONFIRMED
    assert run.report.root_cause.category.value == "NETWORK_POLICY_DENY"
    assert run.report.confidence > 0.9
    assert len(run.report.supporting_evidence) == 2


@pytest.mark.asyncio
async def test_model_declared_contradiction_is_note_not_downgrade():
    llm = ScriptedLLM(
        [
            LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="t1",
                        name="svc_list_endpoints",
                        arguments={"namespace": "shop", "service": "payments"},
                    )
                ]
            ),
            LLMResponse(content=no_findings("endpoints look ready")),
            LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="t2",
                        name="wl_get_pod",
                        arguments={"namespace": "shop", "name": "payments-1"},
                    )
                ]
            ),
            LLMResponse(
                content=json.dumps(
                    {
                        "status": "SUCCESS",
                        "findings": [
                            {
                                "hypothesis": "ENDPOINTS_NOT_READY",
                                "confidence": 0.86,
                                "explanation": (
                                    "Pod payments-1 has Ready=False (readiness probe 503) although the "
                                    "EndpointSlice still lists it as ready."
                                ),
                                "evidence_ids": ["ev-backend_workload-001"],
                            }
                        ],
                        "open_questions": [],
                        "contradictions": [
                            "EndpointSlice reports payments-1 ready while Pod Ready=False"
                        ],
                    }
                )
            ),
            LLMResponse(content=no_findings("dns and policy are clean")),
        ]
    )
    coordinator = Coordinator(
        llm=llm,
        backend=FixtureBackend(FIXTURES / "degraded_evidence" / "conflict"),
        registry=build_registry(),
        config=RuntimeConfig(),
    )
    run = await coordinator.run(task(), provenance())
    assert run.report.status == ReportStatus.CONFIRMED
    assert run.report.root_cause.category.value == "ENDPOINTS_NOT_READY"
    assert run.report.analyst_notes
    assert not run.report.conflicting_evidence


@pytest.mark.asyncio
async def test_coordinator_returns_insufficient_evidence_when_no_finding():
    llm = ScriptedLLM(
        [
            LLMResponse(content=no_findings("service config is clean")),
            LLMResponse(content=no_findings("backend is clean")),
            LLMResponse(content=no_findings("dns and policy are clean")),
        ]
    )
    coordinator = Coordinator(
        llm=llm,
        backend=FixtureBackend(FIXTURES / "dev" / "selector_mismatch"),
        registry=build_registry(),
        config=RuntimeConfig(),
    )
    run = await coordinator.run(task(), provenance())
    assert run.report.status == ReportStatus.INSUFFICIENT_EVIDENCE
    assert run.report.root_cause is None
    assert run.report.confidence < 0.5
