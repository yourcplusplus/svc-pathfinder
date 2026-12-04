"""The report cites exactly the evidence that findings cite.

Nothing is added by evidence kind. The v1.x behaviour (collect-and-cite by the
case manifest's kinds) is reachable only through the explicit legacy argument.
"""

import inspect

from svc_pathfinder.eval.grader import grade_run
from svc_pathfinder.eval.grader_v2 import compute_required_evidence_closure
from svc_pathfinder.eval.runner import load_case_manifest, run_profile
from svc_pathfinder.orchestrator.coordinator import CoordinatorRun
from svc_pathfinder.orchestrator.report import build_report
from svc_pathfinder.orchestrator.verifier import verify
from svc_pathfinder.runtime.memory import SessionMemory
from svc_pathfinder.runtime.schema import (
    AgentStatus,
    Evidence,
    EvidenceKind,
    Finding,
    HandoffPacket,
    ResourceRef,
    RootCauseCategory,
    RouteDecision,
    SpecialistResult,
    ToolCallRecord,
    ToolStatus,
    TrustLevel,
)
from tests.test_orchestrator import provenance, task

CASE = next(
    case
    for case in load_case_manifest("src/svc_pathfinder/eval/cases/pilot.json")["cases"]
    if case["id"] == "C1"
)
TARGET = ResourceRef(kind="Service", namespace="boutique", name="checkoutservice")


def _evidence(evidence_id: str, kind: EvidenceKind) -> Evidence:
    return Evidence(
        id=evidence_id,
        kind=kind,
        source="tool",
        resource=TARGET,
        trust_level=TrustLevel.AUTHORITATIVE,
        summary=f"summary of {evidence_id}",
    )


def _finding(agent: str, hypothesis, ids: list[str], confidence: float) -> Finding:
    return Finding(
        agent=agent,
        hypothesis=hypothesis,
        confidence=confidence,
        explanation="supported by the cited evidence",
        evidence_ids=ids,
        target=TARGET,
    )


def _result(agent: str, evidence: list[Evidence], findings: list[Finding]) -> SpecialistResult:
    return SpecialistResult(
        agent=agent,
        status=AgentStatus.SUCCESS,
        findings=findings,
        evidence=evidence,
        handoff=HandoffPacket(objective="o", context_digest="o", token_estimate=1),
    )


def _results() -> list[SpecialistResult]:
    """Service cites what it used; backend collects a log it never cites."""
    return [
        _result(
            "service_config",
            [
                _evidence("ev-service_config-001", EvidenceKind.SERVICE_CONFIG),
                _evidence("ev-service_config-002", EvidenceKind.SERVICE_CONFIG),
                _evidence("ev-service_config-003", EvidenceKind.ENDPOINT_STATE),
            ],
            [
                _finding(
                    "service_config",
                    RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
                    ["ev-service_config-001", "ev-service_config-002", "ev-service_config-003"],
                    0.93,
                )
            ],
        ),
        _result(
            "backend_workload",
            [
                _evidence("ev-backend_workload-001", EvidenceKind.POD_STATE),
                _evidence("ev-backend_workload-002", EvidenceKind.LOG),
            ],
            [
                _finding(
                    "backend_workload",
                    RootCauseCategory.UNKNOWN,
                    ["ev-backend_workload-001"],
                    0.3,
                )
            ],
        ),
    ]


def _cited(report) -> list[str]:
    return [ref.evidence_id for ref in report.supporting_evidence]


def _available(report) -> list[str]:
    return [ref.evidence_id for ref in report.available_evidence]


def test_supporting_evidence_is_exactly_what_the_findings_cite():
    results = _results()
    report = build_report(task=task(), results=results, verdict=verify(results), provenance=provenance())

    # Top finding first, then the other finding; the uncited log stays out.
    assert _cited(report) == [
        "ev-service_config-001",
        "ev-service_config-002",
        "ev-service_config-003",
        "ev-backend_workload-001",
    ]
    assert report.citation_mode == "finding_cited"
    assert _available(report) == [ev.id for result in results for ev in result.evidence]


def test_report_without_a_finding_cites_nothing():
    results = [
        _result("service_config", [_evidence("ev-service_config-001", EvidenceKind.SERVICE_CONFIG)], [])
    ]
    report = build_report(task=task(), results=results, verdict=verify(results), provenance=provenance())
    assert report.supporting_evidence == []
    assert _available(report) == ["ev-service_config-001"]


def test_legacy_auto_citation_requires_the_explicit_argument():
    results = _results()
    verdict = verify(results)
    legacy = build_report(
        task=task(),
        results=results,
        verdict=verdict,
        provenance=provenance(),
        supporting_kinds={EvidenceKind.LOG},
    )
    assert legacy.citation_mode == "legacy_auto_cited"
    assert "ev-backend_workload-002" in _cited(legacy)  # added because of its kind
    assert "ev-backend_workload-002" not in _cited(
        build_report(task=task(), results=results, verdict=verdict, provenance=provenance())
    )


def _run(report, results: list[SpecialistResult]) -> CoordinatorRun:
    session = SessionMemory()
    for result in results:
        for evidence in result.evidence:
            session.add_evidence(evidence)
    return CoordinatorRun(
        report=report,
        results=results,
        verdict=verify(results),
        route=RouteDecision(route="specialists", specialists=["service_config"], reason="test"),
        session=session,
    )


def test_strict_citation_lowers_closure_but_not_the_v1_threshold():
    results = _results()
    results[0].tool_calls = [
        ToolCallRecord(
            agent="service_config",
            tool="svc_get_service",
            arguments={},
            status=ToolStatus.SUCCESS,
            executed=True,
        )
    ]
    strict = build_report(task=task(), results=results, verdict=verify(results), provenance=provenance())
    run = _run(strict, results)

    # C1 needs service_config x2, endpoint_state and a caller log. The finding
    # never cites the log: V1 Task Success still passes at exactly 0.75 coverage,
    # the V2 closure does not.
    grade = grade_run(run, CASE, run_id="strict", architecture="multi")
    assert grade["domain"]["evidence_coverage"] == 0.75
    assert grade["domain"]["task_success"] == 1
    closure = compute_required_evidence_closure(
        strict, CASE, {ev.id: ev for result in results for ev in result.evidence}
    )
    assert closure["required_evidence_closure"] == 0
    assert closure["required_evidence_missing"][0]["kind"] == "log"


def test_v2_entry_point_cannot_forward_label_derived_kinds():
    assert "supporting_kinds" not in inspect.signature(run_profile).parameters
