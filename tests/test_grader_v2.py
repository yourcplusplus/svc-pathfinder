import json

from svc_pathfinder.eval.grader_v2 import (
    ToolObservation,
    compute_closure,
    compute_context_retention,
    compute_evidence_efficiency,
    compute_handoff_metrics,
    compute_joint_rca,
    compute_memory_recall,
    compute_required_evidence_closure,
    compute_unsupported_claims,
    evaluate_formula,
    normalize_target,
    target_matches,
)
from svc_pathfinder.runtime.schema import (
    DiagnosisReport,
    Evidence,
    EvidenceKind,
    EvidenceRef,
    Provenance,
    ReportStatus,
    ResourceRef,
    RootCause,
    RootCauseCategory,
    ToolStatus,
    TrustLevel,
)

LABEL = {
    "milestones": [
        {
            "id": "M1",
            "admissible_tool_uses": [
                {
                    "tool_name": "GetResources",
                    "arguments": {
                        "namespace": "shop",
                        "resource_type": ["endpoints", "endpoint", "ep"],
                    },
                    "evidence_patterns": [{"kind": "literal", "value": "<none>"}],
                }
            ],
        },
        {
            "id": "M2a",
            "admissible_tool_uses": [
                {
                    "tool_name": "GetAppYAML",
                    "arguments": {"app_name": "payments"},
                    "evidence_patterns": [],
                }
            ],
        },
        {
            "id": "M2b",
            "admissible_tool_uses": [
                {
                    "tool_name": "GetResources",
                    "arguments": {
                        "namespace": "shop",
                        "resource_type": ["services", "service", "svc"],
                        "name": "payments",
                    },
                    "evidence_patterns": [],
                }
            ],
        },
        {
            "id": "M2c",
            "admissible_tool_uses": [
                {
                    "tool_name": "GetResources",
                    "arguments": {
                        "namespace": "shop",
                        "resource_type": ["deployments", "deployment", "deploy"],
                        "name": "payments",
                    },
                    "evidence_patterns": [],
                }
            ],
        },
    ],
    "completion_formula": {
        "all": ["M1", {"any": ["M2a", {"all": ["M2b", "M2c"]}]}]
    },
}


def _evidence(evidence_id, kind, name="payments"):
    return Evidence(
        id=evidence_id,
        kind=kind,
        source="tool",
        resource=ResourceRef(kind="Service", namespace="shop", name=name),
        trust_level=TrustLevel.SNAPSHOT,
        summary="observation",
    )


def _report(*, category=RootCauseCategory.SERVICE_SELECTOR_MISMATCH, target="payments", cited=None):
    cited = cited or ["ev-1"]
    return DiagnosisReport(
        incident_id="inc",
        status=ReportStatus.CONFIRMED,
        incident_summary="incident",
        root_cause=RootCause(
            category=category,
            target=ResourceRef(kind="Service", namespace="shop", name=target),
            explanation="explanation",
        ),
        supporting_evidence=[EvidenceRef(evidence_id=item, summary="s") for item in cited],
        confidence=0.9,
        confidence_rationale="rationale",
        provenance=Provenance(
            case_id="inc", run_id="run", tool_backend="test", model_id="test"
        ),
    )


def test_formula_all_any_and_unknown_milestone():
    assert evaluate_formula({"all": ["M1", {"any": ["M2a"]}]}, {"M1", "M2a"})
    assert not evaluate_formula({"all": ["M1", "M2c"]}, {"M1"})
    assert evaluate_formula({"all": []}, set())
    assert not evaluate_formula({"any": []}, set())


def test_closure_counts_witness_and_allows_one_call_for_multiple_milestones():
    observations = [
        ToolObservation(
            call_index=1,
            agent="single",
            tool="svc_list_endpoints",
            arguments={"namespace": "shop", "service": "payments"},
            status=ToolStatus.NO_DATA,
            executed=True,
            evidence_ids=["ev-1"],
            output_text="Endpoints shop/payments: no addresses (<none>)",
            evidence_resources=["payments"],
        ),
        ToolObservation(
            call_index=2,
            agent="single",
            tool="svc_get_app_yaml",
            arguments={"namespace": "shop", "name": "payments"},
            status=ToolStatus.SUCCESS,
            executed=True,
            evidence_ids=["ev-2"],
            output_text="Service payments selector app=payments",
            evidence_resources=["payments"],
        ),
        ToolObservation(
            call_index=3,
            agent="single",
            tool="svc_get_service",
            arguments={"namespace": "shop", "name": "payments"},
            status=ToolStatus.SUCCESS,
            executed=True,
            evidence_ids=["ev-3"],
            output_text="Service payments selector app=payments",
            evidence_resources=["payments"],
        ),
    ]
    closure = compute_closure(LABEL, observations)
    assert closure["evidence_closure"] == 1
    assert closure["milestone_coverage"] == 1.0
    assert set(closure["satisfied_milestones"]) == {"M1", "M2a", "M2b", "M2c"}
    # One call witnesses both M2a and M2c; Efficiency dedups it separately.
    assert closure["witness"]["M2c"]["call_index"] == 2


def test_empty_patterns_reject_no_data():
    label = {
        "milestones": [
            {
                "id": "M1",
                "admissible_tool_uses": [
                    {
                        "tool_name": "GetResources",
                        "arguments": {
                            "namespace": "shop",
                            "resource_type": "endpoints",
                        },
                        "evidence_patterns": [],
                    }
                ],
            }
        ],
        "completion_formula": "M1",
    }
    observation = ToolObservation(
        call_index=1,
        agent="single",
        tool="svc_list_endpoints",
        arguments={"namespace": "shop", "service": "payments"},
        status=ToolStatus.NO_DATA,
        executed=True,
        evidence_ids=["ev-1"],
        output_text="no addresses",
    )
    assert compute_closure(label, [observation])["evidence_closure"] == 0


def test_evidence_efficiency_counts_cited_no_data_once():
    report = _report(cited=["ev-1", "ev-2"])
    observations = [
        ToolObservation(
            call_index=1,
            agent="single",
            tool="svc_list_endpoints",
            arguments={},
            status=ToolStatus.NO_DATA,
            executed=True,
            evidence_ids=["ev-1"],
        ),
        ToolObservation(
            call_index=2,
            agent="single",
            tool="svc_get_app_yaml",
            arguments={},
            status=ToolStatus.SUCCESS,
            executed=True,
            evidence_ids=["ev-1", "ev-2"],
        ),
        ToolObservation(
            call_index=3,
            agent="single",
            tool="wl_get_logs",
            arguments={},
            status=ToolStatus.TIMEOUT,
            executed=True,
            evidence_ids=[],
        ),
    ]
    result = compute_evidence_efficiency(report, observations, {})
    assert result["executed_calls"] == 3
    assert result["effective_calls"] == 2
    assert result["evidence_efficiency"] == 0.667


def test_joint_rca_normalizes_category_and_target():
    case = {"root_cause": "service_selector_mismatch", "target_service": "payments"}
    report = _report()
    result = compute_joint_rca(report, case)
    assert result["joint_rca_correct"] == 1
    assert normalize_target("app/payments") == "payments"
    assert target_matches("payments-abc-123", "payments")


def test_unsupported_claims_are_structural_only():
    evidence = {
        "ev-1": _evidence("ev-1", EvidenceKind.SERVICE_CONFIG),
        "ev-2": _evidence("ev-2", EvidenceKind.ENDPOINT_STATE),
    }
    report = _report(cited=["ev-1", "ev-2", "ev-missing"])
    case = {"root_cause": "service_selector_mismatch", "target_service": "payments"}
    result = compute_unsupported_claims(report, evidence, case)
    assert result["claim_count"] == 5
    assert result["unsupported_claim_count"] == 1
    assert result["unsupported_claim_rate"] == 0.2
    assert result["semantic_scope"] == "structured_only"


def test_handoff_and_context_metrics_from_trace():
    events = [
        {"type": "evidence", "evidence_ids": ["ev-1"]},
        {
            "type": "handoff",
            "evidence_ids": ["ev-1", "ev-2"],
            "payload": {
                "objective_present": True,
                "context_digest_present": True,
            },
        },
        {
            "type": "run_end",
            "payload": {"handoff_evidence_used": ["ev-1"]},
        },
        {"type": "evidence", "evidence_ids": ["ev-2"]},
        {
            "type": "context_snapshot",
            "payload": {
                "compacted": True,
                "kept_evidence_ids": ["ev-1"],
            },
        },
    ]
    handoff = compute_handoff_metrics(events)
    assert handoff["handoff_completeness"] == 1.0
    assert handoff["handoff_relevance"] == 0.5
    retention = compute_context_retention(events, {"ev-1", "ev-2"})
    assert retention["context_retention"] == 0.5
    recall = compute_memory_recall(
        {"ev-1", "ev-2"}, {"ev-1": _evidence("ev-1", EvidenceKind.LOG)}
    )
    assert recall["memory_recall_correctness"] == 0.5


def test_v14_like_label_file_is_json_serializable():
    # Keep the fixture label honest: it must survive a JSON round-trip.
    assert json.loads(json.dumps(LABEL))["completion_formula"]["all"][0] == "M1"


def test_required_evidence_closure_uses_full_case_manifest():
    evidence = {
        "ev-1": _evidence("ev-1", EvidenceKind.SERVICE_CONFIG),
        "ev-2": _evidence("ev-2", EvidenceKind.SERVICE_CONFIG),
        "ev-3": _evidence("ev-3", EvidenceKind.ENDPOINT_STATE),
    }
    report = _report(cited=["ev-1", "ev-2", "ev-3"])
    case = {
        "root_cause": "service_selector_mismatch",
        "required_evidence": [
            {"kind": "service_config", "description": "selector"},
            {"kind": "service_config", "description": "labels"},
            {"kind": "endpoint_state", "description": "endpoints"},
            {"kind": "log", "description": "caller error"},
        ],
    }
    result = compute_required_evidence_closure(report, case, evidence)
    assert result["required_evidence_source"] == "case_manifest"
    assert result["required_evidence_closure"] == 0
    assert result["required_evidence_coverage"] == 0.75
    # Minimal verifier closure does not require the log slot.
    assert result["minimal_evidence_closure"] == 1


def test_required_evidence_closure_falls_back_without_manifest():
    evidence = {
        "ev-1": _evidence("ev-1", EvidenceKind.SERVICE_CONFIG),
        "ev-2": _evidence("ev-2", EvidenceKind.ENDPOINT_STATE),
    }
    report = _report(cited=["ev-1", "ev-2"])
    case = {"root_cause": "service_selector_mismatch"}
    result = compute_required_evidence_closure(report, case, evidence)
    assert result["required_evidence_source"] == "verifier_required"
    assert result["required_evidence_closure"] == 1
    assert result["minimal_evidence_closure"] == 1


def test_closure_maps_pods_to_wl_get_pod():
    label = {
        "milestones": [
            {
                "id": "M0",
                "admissible_tool_uses": [
                    {
                        "tool_name": "GetResources",
                        "arguments": {"namespace": "train-ticket", "resource_type": ["pods", "pod"]},
                        "evidence_patterns": [],
                    }
                ],
            }
        ],
        "completion_formula": "M0",
    }
    observation = ToolObservation(
        call_index=1,
        agent="single",
        tool="wl_get_pod",
        arguments={"namespace": "train-ticket", "name": "ts-basic-service-abc"},
        status=ToolStatus.SUCCESS,
        executed=True,
        evidence_ids=["ev-1"],
        output_text="Pod ready=True",
        evidence_resources=["ts-basic-service-abc"],
    )
    assert compute_closure(label, [observation])["evidence_closure"] == 1


def test_closure_matches_service_name_to_pod_prefix():
    label = {
        "milestones": [
            {
                "id": "M2",
                "admissible_tool_uses": [
                    {
                        "tool_name": "GetErrorLogs",
                        "arguments": {"namespace": "train-ticket", "service_name": "ts-basic-service"},
                        "evidence_patterns": [],
                    }
                ],
            }
        ],
        "completion_formula": "M2",
    }
    observation = ToolObservation(
        call_index=1,
        agent="single",
        tool="wl_get_logs",
        arguments={"namespace": "train-ticket", "pod": "ts-basic-service-abc"},
        status=ToolStatus.SUCCESS,
        executed=True,
        evidence_ids=["ev-1"],
        output_text="ERROR could not resolve",
        evidence_resources=["ts-basic-service-abc"],
    )
    assert compute_closure(label, [observation])["evidence_closure"] == 1
    wrong_service = ToolObservation(
        call_index=1,
        agent="single",
        tool="wl_get_logs",
        arguments={"namespace": "train-ticket", "pod": "frontend-abc"},
        status=ToolStatus.SUCCESS,
        executed=True,
        evidence_ids=["ev-1"],
        output_text="ERROR could not resolve",
        evidence_resources=["frontend-abc"],
    )
    assert compute_closure(label, [wrong_service])["evidence_closure"] == 0
