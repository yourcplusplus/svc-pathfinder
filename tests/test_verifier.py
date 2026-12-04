from svc_pathfinder.orchestrator.verifier import verify
from svc_pathfinder.runtime.schema import (
    AgentStatus,
    Evidence,
    EvidenceKind,
    Finding,
    HandoffPacket,
    ResourceRef,
    RootCauseCategory,
    SpecialistResult,
    TrustLevel,
)

TARGET = ResourceRef(kind="Service", namespace="shop", name="payments")


def _handoff() -> HandoffPacket:
    return HandoffPacket(objective="x", context_digest="x", token_estimate=1)


def _result(finding: Finding | None, evidence: list[Evidence], status=AgentStatus.SUCCESS):
    return SpecialistResult(
        agent="backend_workload",
        status=status,
        findings=[finding] if finding else [],
        evidence=evidence,
        handoff=_handoff(),
    )


def _finding(ids: list[str]) -> Finding:
    return Finding(
        agent="backend_workload",
        hypothesis=RootCauseCategory.ENDPOINTS_NOT_READY,
        confidence=0.8,
        explanation="pod not ready",
        evidence_ids=ids,
        target=TARGET,
    )


def test_missing_required_evidence_downgrades_to_probable():
    evidence = [
        Evidence(
            id="ev-1",
            kind=EvidenceKind.POD_STATE,
            source="wl_get_pod",
            resource=ResourceRef(kind="Pod", namespace="shop", name="payments-1"),
            trust_level=TrustLevel.AUTHORITATIVE,
            summary="ready=False",
        )
    ]
    verdict = verify([_result(_finding(["ev-1"]), evidence)])
    assert verdict.status.value == "PROBABLE"
    assert EvidenceKind.ENDPOINT_STATE in verdict.missing_kinds


def test_evidence_level_conflict_downgrades_to_probable():
    evidence = [
        Evidence(
            id="ev-1",
            kind=EvidenceKind.ENDPOINT_STATE,
            source="svc_list_endpoints",
            resource=ResourceRef(kind="Endpoints", namespace="shop", name="payments"),
            trust_level=TrustLevel.AUTHORITATIVE,
            summary="1 ready address",
        ),
        Evidence(
            id="ev-2",
            kind=EvidenceKind.POD_STATE,
            source="wl_get_pod",
            resource=ResourceRef(kind="Pod", namespace="shop", name="payments-1"),
            trust_level=TrustLevel.AUTHORITATIVE,
            summary="ready=False",
            contradicts=[RootCauseCategory.ENDPOINTS_NOT_READY],
        ),
    ]
    finding = _finding(["ev-1", "ev-2"])
    verdict = verify([_result(finding, evidence)])
    assert verdict.status.value == "PROBABLE"
    assert verdict.has_conflict is True


def test_no_findings_is_insufficient_evidence():
    verdict = verify([_result(None, [])])
    assert verdict.status.value == "INSUFFICIENT_EVIDENCE"
    assert verdict.top_finding is None


def test_partial_specialist_caps_at_probable():
    evidence = [
        Evidence(
            id="ev-1",
            kind=EvidenceKind.ENDPOINT_STATE,
            source="svc_list_endpoints",
            resource=ResourceRef(kind="Endpoints", namespace="shop", name="payments"),
            trust_level=TrustLevel.AUTHORITATIVE,
            summary="1 ready address",
        ),
        Evidence(
            id="ev-2",
            kind=EvidenceKind.POD_STATE,
            source="wl_get_pod",
            resource=ResourceRef(kind="Pod", namespace="shop", name="payments-1"),
            trust_level=TrustLevel.AUTHORITATIVE,
            summary="ready=False",
        ),
    ]
    finding = _finding(["ev-1", "ev-2"])
    verdict = verify([_result(finding, evidence, status=AgentStatus.PARTIAL)])
    assert verdict.status.value == "PROBABLE"
    assert verdict.partial is True


def test_non_owner_partial_does_not_downgrade():
    evidence = [
        Evidence(
            id="ev-1",
            kind=EvidenceKind.ENDPOINT_STATE,
            source="svc_list_endpoints",
            resource=ResourceRef(kind="Endpoints", namespace="shop", name="payments"),
            trust_level=TrustLevel.AUTHORITATIVE,
            summary="1 ready address",
        ),
        Evidence(
            id="ev-2",
            kind=EvidenceKind.POD_STATE,
            source="wl_get_pod",
            resource=ResourceRef(kind="Pod", namespace="shop", name="payments-1"),
            trust_level=TrustLevel.AUTHORITATIVE,
            summary="ready=False",
        ),
    ]
    finding = _finding(["ev-1", "ev-2"])
    owner = _result(finding, evidence)
    other = SpecialistResult(
        agent="dns_network",
        status=AgentStatus.PARTIAL,
        findings=[],
        evidence=[],
        handoff=_handoff(),
        error="MODEL_OUTPUT_INVALID",
    )
    verdict = verify([owner, other])
    assert verdict.status.value == "CONFIRMED"
    assert verdict.partial is True
