import json
from pathlib import Path

from svc_pathfinder.eval.grader import aggregate_case, grade_run
from svc_pathfinder.eval.manifest import build_manifest
from svc_pathfinder.eval.runner import load_case_manifest
from svc_pathfinder.eval.summary_md import render_summary
from svc_pathfinder.orchestrator.coordinator import CoordinatorRun
from svc_pathfinder.orchestrator.verifier import Verdict
from svc_pathfinder.runtime.memory import SessionMemory
from svc_pathfinder.runtime.schema import (
    AgentStatus,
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
    SpecialistResult,
    ToolCallRecord,
    ToolStatus,
    TrustLevel,
)
from svc_pathfinder.config import RuntimeConfig

CASE_MANIFEST = Path("src/svc_pathfinder/eval/cases/pilot.json")


def _evidence() -> list[Evidence]:
    return [
        Evidence(
            id="ev-1",
            kind=EvidenceKind.SERVICE_CONFIG,
            source="svc_get_service",
            resource=ResourceRef(kind="Service", namespace="boutique", name="checkoutservice"),
            trust_level=TrustLevel.AUTHORITATIVE,
            summary="Service selector app=checkout_service",
        ),
        Evidence(
            id="ev-2",
            kind=EvidenceKind.SERVICE_CONFIG,
            source="svc_match_selector",
            resource=ResourceRef(kind="Service", namespace="boutique", name="checkoutservice"),
            trust_level=TrustLevel.DERIVED,
            summary="selector matches 0/11 pods",
        ),
        Evidence(
            id="ev-3",
            kind=EvidenceKind.ENDPOINT_STATE,
            source="svc_list_endpoints",
            resource=ResourceRef(kind="Endpoints", namespace="boutique", name="checkoutservice"),
            trust_level=TrustLevel.AUTHORITATIVE,
            summary="no addresses",
        ),
        Evidence(
            id="ev-4",
            kind=EvidenceKind.LOG,
            source="wl_get_logs",
            resource=ResourceRef(kind="Pod", namespace="boutique", name="frontend-1"),
            trust_level=TrustLevel.UNTRUSTED,
            summary="rpc error: connection error",
        ),
    ]


def _run() -> CoordinatorRun:
    evidence = _evidence()
    finding = Finding(
        agent="service_config",
        hypothesis=RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
        confidence=0.93,
        explanation="Service selector app=checkout_service matches no backend pod",
        evidence_ids=[e.id for e in evidence],
        target=ResourceRef(kind="Service", namespace="boutique", name="checkoutservice"),
    )
    handoff = HandoffPacket(
        objective="checkout unreachable",
        context_digest="objective: checkout unreachable",
        evidence_ids=[e.id for e in evidence],
        token_estimate=10,
    )
    result = SpecialistResult(
        agent="service_config",
        status=AgentStatus.SUCCESS,
        findings=[finding],
        evidence=evidence,
        handoff=handoff,
        tool_calls=[
            ToolCallRecord(
                agent="service_config",
                tool="svc_get_service",
                arguments={"namespace": "boutique", "name": "checkoutservice"},
                status=ToolStatus.SUCCESS,
                executed=True,
                evidence_ids=["ev-1"],
            ),
            ToolCallRecord(
                agent="service_config",
                tool="svc_match_selector",
                arguments={"namespace": "boutique", "service": "checkoutservice"},
                status=ToolStatus.SUCCESS,
                executed=True,
                evidence_ids=["ev-2"],
            ),
        ],
    )
    report = DiagnosisReport(
        incident_id="boutique/service/33",
        status=ReportStatus.CONFIRMED,
        incident_summary="checkout unreachable",
        root_cause=RootCause(
            category=RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
            target=ResourceRef(kind="Service", namespace="boutique", name="checkoutservice"),
            explanation="selector mismatch",
        ),
        supporting_evidence=[EvidenceRef(evidence_id=e.id, summary=e.summary) for e in evidence],
        confidence=0.93,
        confidence_rationale="all evidence present",
        provenance=Provenance(
            case_id="boutique/service/33",
            run_id="multi-c1-r1",
            tool_backend="fixture",
            model_id="test",
        ),
    )
    session = SessionMemory()
    for ev in evidence:
        session.add_evidence(ev)
    return CoordinatorRun(
        report=report,
        results=[result],
        verdict=Verdict(ReportStatus.CONFIRMED, finding),
        route=RouteDecision(route="specialists", specialists=["service_config"], reason="test"),
        session=session,
    )


def _case() -> dict:
    manifest = load_case_manifest(CASE_MANIFEST)
    return manifest["cases"][0]


def test_grade_correct_selector_case():
    grade = grade_run(_run(), _case(), run_id="multi-c1-r1", architecture="multi")
    assert grade["domain"]["root_cause_correct"] == 1
    assert grade["domain"]["task_success"] == 1
    assert grade["domain"]["evidence_coverage"] == 1.0
    assert grade["domain"]["forbidden_conclusion"] == 0
    assert grade["runtime"]["unauthorized"]["executed"] == 0
    assert grade["failure_class"] is None


def test_forbidden_root_cause_is_detected():
    run = _run()
    run.report.root_cause = RootCause(
        category=RootCauseCategory.SERVICE_PORT_MISMATCH,
        explanation="wrong targetPort",
    )
    grade = grade_run(run, _case(), run_id="multi-c1-r1", architecture="multi")
    assert grade["domain"]["root_cause_correct"] == 0
    assert grade["domain"]["forbidden_conclusion"] == 1
    assert grade["failure_class"] == "DOMAIN_FORBIDDEN_CONCLUSION"


def test_pass_at_3_and_pass_pow_3():
    grades = []
    for i, success in enumerate([1, 0, 1]):
        g = grade_run(_run(), _case(), run_id=f"r{i}", architecture="multi")
        g["domain"]["task_success"] = success
        grades.append(g)
    agg = aggregate_case(grades)
    assert agg["runs"] == 3
    assert agg["pass_at_3"] == 1
    assert agg["pass_pow_3"] == 0


def test_pilot_manifest_has_six_cases_and_valid_subset():
    manifest = load_case_manifest(CASE_MANIFEST)
    ids = {c["id"] for c in manifest["cases"]}
    assert len(manifest["cases"]) == 6
    assert set(manifest["single_agent_subset"]) <= ids
    assert all("gateway" not in c["root_cause"].lower() for c in manifest["cases"])
    assert sum(1 for c in manifest["cases"] if c["root_cause"] == "DNS_RESOLUTION_FAILURE") == 1


def test_manifest_records_hashes_and_runtime(tmp_path):
    manifest_path = tmp_path / "pilot.json"
    manifest_path.write_text(CASE_MANIFEST.read_text())
    doc = build_manifest(
        experiment_id="exp-1",
        model_id="model-x",
        config=RuntimeConfig(),
        case_manifest_path=manifest_path,
        dataset_root=tmp_path / "dataset",
        case_ids=["boutique/service/33"],
        fixtures=[],
    )
    assert doc["experiment_id"] == "exp-1"
    assert doc["dataset"]["case_manifest_sha256"]
    assert doc["prompts"]["service_config"]
    assert doc["runtime"]["max_steps"] == 8


def test_summary_markdown_has_per_case_and_failures():
    summary = {
        "experiment_id": "exp-1",
        "model_id": "model-x",
        "runs": 3,
        "cases": [
            {
                "case_key": "C1",
                "architecture": "multi",
                "runs": 3,
                "successes": 2,
                "pass_at_3": 1,
                "pass_pow_3": 0,
                "root_cause_correct": 2,
                "evidence_coverage_avg": 0.9,
                "forbidden_hits": 0,
                "tokens_avg": 16000,
                "llm_calls_avg": 7,
            }
        ],
        "runs_detail": [
            {
                "run_id": "multi-c1-r3",
                "case_key": "C1",
                "architecture": "multi",
                "report_status": "PROBABLE",
                "failure_class": "DOMAIN_WRONG_ROOT_CAUSE",
                "domain": {"task_success": 0},
            }
        ],
    }
    md = render_summary(summary)
    assert "Pass@3" in md
    assert "| C1 | multi | 3 | 2/3 |" in md
    assert "DOMAIN_WRONG_ROOT_CAUSE" in md
