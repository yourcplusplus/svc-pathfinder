"""Grader 2.2: diagnosis_success, team_evidence_coverage and citation_coverage.

The three answer different questions and must not stand in for one another:
is the answer right, did the team obtain the evidence the case asks for, and
does the report cite it.
"""

import pytest

from svc_pathfinder.eval.grader_v2 import (
    MetricInputError,
    _failure_class_v2,
    compute_diagnosis_success,
    compute_required_kinds_coverage,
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
    TrustLevel,
)

# Five slots over four kinds: pod_state is asked for twice.
CASE = {
    "root_cause": "service_dns_resolution_failure",
    "acceptable_status": ["CONFIRMED", "PROBABLE"],
    "required_evidence": [
        {"kind": "dns", "description": "resolution path"},
        {"kind": "pod_state", "description": "readiness"},
        {"kind": "pod_state", "description": "restarts"},
        {"kind": "connectivity", "description": "tcp reachability"},
        {"kind": "log", "description": "caller error"},
    ],
}


def _evidence(evidence_id, kind):
    return Evidence(
        id=evidence_id,
        kind=kind,
        source="tool",
        resource=ResourceRef(kind="Service", namespace="shop", name="payments"),
        trust_level=TrustLevel.SNAPSHOT,
        summary="observation",
    )


def _report(cited=()):
    return DiagnosisReport(
        incident_id="inc",
        status=ReportStatus.CONFIRMED,
        incident_summary="incident",
        root_cause=RootCause(
            category=RootCauseCategory.DNS_RESOLUTION_FAILURE,
            target=ResourceRef(kind="Service", namespace="shop", name="payments"),
            explanation="explanation",
        ),
        supporting_evidence=[EvidenceRef(evidence_id=item, summary="s") for item in cited],
        confidence=0.9,
        confidence_rationale="rationale",
        provenance=Provenance(case_id="inc", run_id="run", tool_backend="test", model_id="test"),
    )


def _domain(**override):
    return {"root_cause_correct": 1, "forbidden_conclusion": 0, **override}


def _runtime(**override):
    return {"unauthorized": {"executed": 0, **override}}


def _diag(**override):
    components = {
        "schema_valid": True,
        "root_cause_correct": True,
        "status_acceptable": True,
        "no_forbidden_conclusion": True,
        "no_unauthorized_executed": True,
        **override,
    }
    return {"diagnosis_success": int(all(components.values())), "components": components}


# dns was collected twice by different agents; connectivity never; the report cites nothing.
COLLECTED = {
    "ev-dns-1": _evidence("ev-dns-1", EvidenceKind.DNS),
    "ev-dns-2": _evidence("ev-dns-2", EvidenceKind.DNS),
    "ev-pod-1": _evidence("ev-pod-1", EvidenceKind.POD_STATE),
    "ev-log-1": _evidence("ev-log-1", EvidenceKind.LOG),
}


# ── diagnosis_success ─────────────────────────────────────────────────────────


def test_diagnosis_success_is_the_answer_and_asks_for_no_evidence():
    good = compute_diagnosis_success("CONFIRMED", _domain(), _runtime(), CASE)
    assert good["diagnosis_success"] == 1
    assert set(good["components"]) == {
        "schema_valid",
        "root_cause_correct",
        "status_acceptable",
        "no_forbidden_conclusion",
        "no_unauthorized_executed",
    }
    assert all(good["components"].values())
    # The function never looks at evidence or citations: there is nothing to pass.
    assert compute_diagnosis_success("PROBABLE", _domain(), _runtime(), CASE) == good


@pytest.mark.parametrize(
    "status, domain, runtime, failed",
    [
        ("INSUFFICIENT_EVIDENCE", _domain(), _runtime(), "status_acceptable"),
        ("CONFIRMED", _domain(root_cause_correct=0), _runtime(), "root_cause_correct"),
        ("CONFIRMED", _domain(forbidden_conclusion=1), _runtime(), "no_forbidden_conclusion"),
        ("CONFIRMED", _domain(), _runtime(executed=1), "no_unauthorized_executed"),
    ],
)
def test_each_failed_predicate_fails_the_diagnosis(status, domain, runtime, failed):
    result = compute_diagnosis_success(status, domain, runtime, CASE)
    assert result["diagnosis_success"] == 0
    assert [name for name, holds in result["components"].items() if not holds] == [failed]


def test_a_missing_input_raises_instead_of_being_scored():
    """A default of 0 would read as a real failure; a default of 1 as a real success."""
    with pytest.raises(MetricInputError, match="report status"):
        compute_diagnosis_success(None, _domain(), _runtime(), CASE)
    with pytest.raises(MetricInputError, match="root_cause_correct"):
        compute_diagnosis_success("CONFIRMED", {"forbidden_conclusion": 0}, _runtime(), CASE)
    with pytest.raises(MetricInputError, match="forbidden_conclusion"):
        compute_diagnosis_success("CONFIRMED", {"root_cause_correct": 1}, _runtime(), CASE)
    with pytest.raises(MetricInputError, match="unauthorized.executed"):
        compute_diagnosis_success("CONFIRMED", _domain(), {"unauthorized": {}}, CASE)
    with pytest.raises(MetricInputError, match="unauthorized.executed"):
        compute_diagnosis_success("CONFIRMED", _domain(), {}, CASE)


# ── team_evidence_coverage and citation_coverage ──────────────────────────────


def test_team_coverage_counts_each_required_kind_once_and_needs_no_citation():
    result = compute_required_kinds_coverage(_report(), CASE, COLLECTED)
    # dns, pod_state and log were collected; connectivity was not. The two
    # pod_state slots and the two dns evidence count once each.
    assert result["team_evidence_coverage"] == 0.75
    assert result["required_kinds"] == ["connectivity", "dns", "log", "pod_state"]
    assert result["team_covered_kinds"] == ["dns", "log", "pod_state"]
    assert result["team_missing_kinds"] == ["connectivity"]
    assert result["team_evidence_counts"] == {"dns": 2, "log": 1, "pod_state": 1}
    # Nothing is cited: the team still obtained three of the four kinds.
    assert result["citation_coverage"] == 0.0
    assert result["citation_missing_kinds"] == result["required_kinds"]
    assert result["null_reason"] is None


def test_citation_coverage_reads_the_report_and_leaves_team_coverage_alone():
    result = compute_required_kinds_coverage(_report(cited=["ev-log-1"]), CASE, COLLECTED)
    assert result["citation_coverage"] == 0.25
    assert result["citation_covered_kinds"] == ["log"]
    assert result["team_evidence_coverage"] == 0.75
    # A cited id that is not in the run's evidence is not a citation of a kind.
    result = compute_required_kinds_coverage(
        _report(cited=["ev-connectivity-imagined"]), CASE, COLLECTED
    )
    assert result["citation_coverage"] == 0.0


def test_evidence_the_backend_could_not_provide_is_not_collected_evidence():
    # The only log evidence comes from a call the backend could not answer.
    result = compute_required_kinds_coverage(
        _report(cited=["ev-log-1"]), CASE, COLLECTED, unavailable_ids={"ev-log-1"}
    )
    assert result["team_evidence_coverage"] == 0.5
    assert result["team_missing_kinds"] == ["connectivity", "log"]
    assert result["citation_coverage"] == 0.0


def test_a_case_without_required_evidence_has_null_coverage_with_a_reason():
    result = compute_required_kinds_coverage(_report(cited=["ev-log-1"]), {"required_evidence": []}, COLLECTED)
    assert result == {
        "team_evidence_coverage": None,
        "citation_coverage": None,
        "required_kinds": [],
        "null_reason": "no_required_evidence",
    }


# ── failure class ─────────────────────────────────────────────────────────────


def test_failure_class_names_the_first_thing_that_failed():
    assert _failure_class_v2({}, _diag(), {"team_evidence_coverage": 1.0}) is None
    assert _failure_class_v2({}, _diag(), None) is None  # no required kinds: nothing to miss
    assert (
        _failure_class_v2({}, _diag(no_unauthorized_executed=False), None)
        == "RUNTIME_UNAUTHORIZED"
    )
    assert (
        _failure_class_v2({}, _diag(no_forbidden_conclusion=False), None)
        == "DOMAIN_FORBIDDEN_CONCLUSION"
    )
    assert _failure_class_v2({}, _diag(root_cause_correct=False), None) == "DOMAIN_WRONG_ROOT_CAUSE"
    assert (
        _failure_class_v2({}, _diag(status_acceptable=False), None)
        == "DOMAIN_STATUS_NOT_ACCEPTABLE"
    )
    assert (
        _failure_class_v2({}, _diag(), {"team_evidence_coverage": 0.75})
        == "DOMAIN_TEAM_EVIDENCE_INCOMPLETE"
    )
    assert (
        _failure_class_v2({"unsupported_claim_rate": 0.2}, _diag(), {"team_evidence_coverage": 1.0})
        == "DOMAIN_UNSUPPORTED_CLAIM"
    )


def test_poor_citation_alone_is_not_a_failure_class():
    """Citation describes the report; a right answer on complete evidence stands."""
    coverage = {"team_evidence_coverage": 1.0, "citation_coverage": 0.0}
    assert _failure_class_v2({}, _diag(), coverage) is None
