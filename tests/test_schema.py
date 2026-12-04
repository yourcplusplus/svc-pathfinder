"""Schema invariants that the verifier and grader rely on."""

import pytest
from pydantic import ValidationError

from svc_pathfinder.runtime.schema import (
    DiagnosisReport,
    Evidence,
    EvidenceKind,
    EvidenceRef,
    Finding,
    HandoffPacket,
    Provenance,
    ReportStatus,
    ResourceRef,
    RootCause,
    RootCauseCategory,
    RouteDecision,
    TrustLevel,
)


def _evidence() -> Evidence:
    return Evidence(
        id="ev-1",
        kind=EvidenceKind.SERVICE_CONFIG,
        source="svc_get_service",
        resource=ResourceRef(kind="Service", namespace="shop", name="payments"),
        trust_level=TrustLevel.SNAPSHOT,
        summary="selector app=payments does not match pod labels app=payment",
    )


def _provenance() -> Provenance:
    return Provenance(
        case_id="dev/selector",
        run_id="run-1",
        tool_backend="fixture",
        model_id="test-model",
    )


def test_evidence_requires_source_and_resource():
    ev = _evidence()
    assert ev.source == "svc_get_service"
    assert ev.resource.key() == "Service/shop/payments"


def test_finding_requires_at_least_one_evidence_id():
    with pytest.raises(ValidationError):
        Finding(
            agent="service_config",
            hypothesis=RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
            confidence=0.9,
            explanation="selector mismatch",
            evidence_ids=[],
        )


def test_confirmed_report_allows_non_blocking_followups():
    report = DiagnosisReport(
        incident_id="inc-1",
        status=ReportStatus.CONFIRMED,
        incident_summary="pod cannot reach payments",
        root_cause=RootCause(
            category=RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
            explanation="selector mismatch",
        ),
        confidence=0.9,
        confidence_rationale="all required evidence present",
        unresolved_questions=["when did the selector change?"],
        provenance=_provenance(),
    )
    assert report.status == ReportStatus.CONFIRMED


def test_confirmed_report_rejects_conflicting_evidence():
    with pytest.raises(ValidationError):
        DiagnosisReport(
            incident_id="inc-1",
            status=ReportStatus.CONFIRMED,
            incident_summary="pod cannot reach payments",
            root_cause=RootCause(
                category=RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
                explanation="selector mismatch",
            ),
            conflicting_evidence=[EvidenceRef(evidence_id="ev-1", summary="endpoint ready")],
            confidence=0.9,
            confidence_rationale="all required evidence present",
            provenance=_provenance(),
        )


def test_probable_report_requires_something_unresolved():
    with pytest.raises(ValidationError):
        DiagnosisReport(
            incident_id="inc-1",
            status=ReportStatus.PROBABLE,
            incident_summary="pod cannot reach payments",
            root_cause=RootCause(
                category=RootCauseCategory.SERVICE_PORT_MISMATCH,
                explanation="targetPort points at the wrong port",
            ),
            confidence=0.6,
            confidence_rationale="strong but incomplete",
            provenance=_provenance(),
        )


def test_insufficient_evidence_cannot_assert_known_root_cause():
    with pytest.raises(ValidationError):
        DiagnosisReport(
            incident_id="inc-1",
            status=ReportStatus.INSUFFICIENT_EVIDENCE,
            incident_summary="unknown",
            root_cause=RootCause(
                category=RootCauseCategory.DNS_RESOLUTION_FAILURE,
                explanation="guess",
            ),
            confidence=0.2,
            confidence_rationale="no evidence",
            provenance=_provenance(),
        )


def test_insufficient_evidence_with_unknown_is_valid():
    report = DiagnosisReport(
        incident_id="inc-1",
        status=ReportStatus.INSUFFICIENT_EVIDENCE,
        incident_summary="dns check timed out",
        root_cause=RootCause(category=RootCauseCategory.UNKNOWN, explanation="not determined"),
        confidence=0.1,
        confidence_rationale="dns tool timed out",
        unresolved_questions=["DNS resolution could not be verified"],
        provenance=_provenance(),
    )
    assert report.status == ReportStatus.INSUFFICIENT_EVIDENCE


def test_route_decision_consistency():
    with pytest.raises(ValidationError):
        RouteDecision(route="specialists", specialists=[], reason="empty")
    with pytest.raises(ValidationError):
        RouteDecision(route="direct", specialists=["dns_network"], reason="contradiction")
    ok = RouteDecision(
        route="specialists",
        specialists=["service_config", "backend_workload"],
        reason="selector and readiness are the two cheapest checks",
    )
    assert len(ok.specialists) == 2


def test_handoff_digest_is_bounded():
    with pytest.raises(ValidationError):
        HandoffPacket(objective="x", context_digest="y" * 4001, token_estimate=10)
