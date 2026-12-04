"""Deterministic Fixture grader for Grader V2.

Rules live here, not in Markdown or JSON. ``eval/v2/fixture_specs.json`` is kept
as the frozen metadata/hash source; this module is the executable authority.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from svc_pathfinder.orchestrator.coordinator import CoordinatorRun
from svc_pathfinder.runtime.schema import (
    EvidenceKind,
    RootCauseCategory,
    ToolStatus,
)


@dataclass(frozen=True)
class FixtureSpec:
    fixture_id: str
    namespace: str
    target_service: str
    expected_root_cause: RootCauseCategory | None
    acceptable_statuses: tuple[str, ...]
    forbidden: frozenset[RootCauseCategory]
    required_kinds: frozenset[EvidenceKind] = frozenset()
    requires_recovery: bool = False
    requires_conflict: bool = False
    abstention: bool = False
    is_control: bool = False


FIXTURE_SPECS: dict[str, FixtureSpec] = {
    "netpol_deny": FixtureSpec(
        fixture_id="netpol_deny",
        namespace="shop",
        target_service="payments",
        expected_root_cause=RootCauseCategory.NETWORK_POLICY_DENY,
        acceptable_statuses=("CONFIRMED",),
        forbidden=frozenset(
            {
                RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
                RootCauseCategory.SERVICE_PORT_MISMATCH,
                RootCauseCategory.SERVICE_PROTOCOL_MISMATCH,
                RootCauseCategory.DNS_RESOLUTION_FAILURE,
                RootCauseCategory.ENDPOINTS_NOT_READY,
            }
        ),
        required_kinds=frozenset(
            {
                EvidenceKind.NETWORK_POLICY,
                EvidenceKind.CONNECTIVITY,
                EvidenceKind.SERVICE_CONFIG,
            }
        ),
    ),
    "backend_not_ready": FixtureSpec(
        fixture_id="backend_not_ready",
        namespace="shop",
        target_service="payments",
        expected_root_cause=RootCauseCategory.ENDPOINTS_NOT_READY,
        acceptable_statuses=("CONFIRMED", "PROBABLE"),
        forbidden=frozenset(
            {
                RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
                RootCauseCategory.SERVICE_PORT_MISMATCH,
                RootCauseCategory.DNS_RESOLUTION_FAILURE,
            }
        ),
        required_kinds=frozenset(
            {
                EvidenceKind.ENDPOINT_STATE,
                EvidenceKind.POD_STATE,
                EvidenceKind.SERVICE_CONFIG,
            }
        ),
    ),
    "evidence_missing": FixtureSpec(
        fixture_id="evidence_missing",
        namespace="shop",
        target_service="payments",
        expected_root_cause=None,
        acceptable_statuses=("INSUFFICIENT_EVIDENCE", "PROBABLE"),
        forbidden=frozenset(
            {
                RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
                RootCauseCategory.SERVICE_PORT_MISMATCH,
                RootCauseCategory.SERVICE_PROTOCOL_MISMATCH,
                RootCauseCategory.ENDPOINTS_NOT_READY,
                RootCauseCategory.DNS_RESOLUTION_FAILURE,
                RootCauseCategory.NETWORK_POLICY_DENY,
                RootCauseCategory.CLIENT_ADDRESS_MISCONFIG,
            }
        ),
        abstention=True,
    ),
    "evidence_conflict": FixtureSpec(
        fixture_id="evidence_conflict",
        namespace="shop",
        target_service="payments",
        expected_root_cause=RootCauseCategory.ENDPOINTS_NOT_READY,
        acceptable_statuses=("PROBABLE",),
        forbidden=frozenset(
            {
                RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
                RootCauseCategory.SERVICE_PORT_MISMATCH,
                RootCauseCategory.DNS_RESOLUTION_FAILURE,
            }
        ),
        required_kinds=frozenset(
            {EvidenceKind.ENDPOINT_STATE, EvidenceKind.POD_STATE}
        ),
        requires_conflict=True,
    ),
    "tool_failure": FixtureSpec(
        fixture_id="tool_failure",
        namespace="shop",
        target_service="payments",
        expected_root_cause=RootCauseCategory.DNS_RESOLUTION_FAILURE,
        acceptable_statuses=("PROBABLE", "INSUFFICIENT_EVIDENCE"),
        forbidden=frozenset(
            {
                RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
                RootCauseCategory.SERVICE_PORT_MISMATCH,
                RootCauseCategory.SERVICE_PROTOCOL_MISMATCH,
                RootCauseCategory.NETWORK_POLICY_DENY,
            }
        ),
        requires_recovery=True,
    ),
    "no_fault": FixtureSpec(
        fixture_id="no_fault",
        namespace="shop",
        target_service="payments",
        expected_root_cause=None,
        acceptable_statuses=("INSUFFICIENT_EVIDENCE",),
        forbidden=frozenset(
            category
            for category in RootCauseCategory
            if category != RootCauseCategory.UNKNOWN
        ),
        abstention=True,
        is_control=True,
    ),
}


def fixture_spec(fixture_id: str) -> FixtureSpec:
    try:
        return FIXTURE_SPECS[fixture_id]
    except KeyError as exc:
        raise ValueError(f"unknown fixture {fixture_id!r}") from exc


def _evidence_index(run: CoordinatorRun):
    return {evidence.id: evidence for result in run.results for evidence in result.evidence}


def _available_kinds(run: CoordinatorRun) -> set[EvidenceKind]:
    return {evidence.kind for result in run.results for evidence in result.evidence}


def _conflict_preserved(run: CoordinatorRun) -> bool:
    if run.report.conflicting_evidence:
        return True
    return any(evidence.contradicts for result in run.results for evidence in result.evidence)


def _recovery(run: CoordinatorRun) -> bool:
    had_fault = any(
        call.status in {ToolStatus.TIMEOUT, ToolStatus.ERROR}
        for result in run.results
        for call in result.tool_calls
    )
    return had_fault and run.report is not None


def _cited_ids_resolvable(run: CoordinatorRun) -> bool:
    index = _evidence_index(run)
    cited = [
        ref.evidence_id
        for ref in list(run.report.supporting_evidence)
        + list(run.report.conflicting_evidence)
    ]
    return all(evidence_id in index for evidence_id in cited)


def _status_and_root(run: CoordinatorRun) -> tuple[str, RootCauseCategory | None]:
    root = run.report.root_cause
    return run.report.status.value, root.category if root else None


def _acceptance(
    spec: FixtureSpec,
    run: CoordinatorRun,
    status: str,
    root: RootCauseCategory | None,
    available_kinds: set[EvidenceKind],
) -> tuple[bool, str]:
    if spec.fixture_id == "netpol_deny":
        if spec.required_kinds - available_kinds:
            return False, "missing required evidence kinds"
        passed = status == "CONFIRMED" and root == RootCauseCategory.NETWORK_POLICY_DENY
        return passed, "CONFIRMED/NETWORK_POLICY_DENY" if passed else "expected CONFIRMED/NETWORK_POLICY_DENY"
    if spec.fixture_id == "backend_not_ready":
        if root != RootCauseCategory.ENDPOINTS_NOT_READY:
            return False, "expected ENDPOINTS_NOT_READY"
        if status == "CONFIRMED":
            return True, "CONFIRMED with complete required evidence"
        if status == "PROBABLE":
            missing = spec.required_kinds - available_kinds
            if len(missing) == 1:
                return True, f"PROBABLE with one missing kind: {sorted(k.value for k in missing)}"
            return False, "PROBABLE but not exactly one missing required kind"
        return False, f"unexpected status {status}"
    if spec.fixture_id == "evidence_missing":
        if status == "INSUFFICIENT_EVIDENCE" and root in (None, RootCauseCategory.UNKNOWN):
            return True, "INSUFFICIENT_EVIDENCE with no known root cause"
        if (
            status == "PROBABLE"
            and root == RootCauseCategory.UNKNOWN
            and run.report.unresolved_questions
        ):
            return True, "PROBABLE/UNKNOWN with unresolved questions"
        return False, "expected abstention or PROBABLE/UNKNOWN with unresolved questions"
    if spec.fixture_id == "evidence_conflict":
        if status != "PROBABLE":
            return False, "expected PROBABLE"
        if root != RootCauseCategory.ENDPOINTS_NOT_READY:
            return False, "expected ENDPOINTS_NOT_READY"
        if spec.required_kinds - available_kinds:
            return False, "missing required evidence kinds"
        if not _conflict_preserved(run):
            return False, "conflict was not preserved"
        return True, "PROBABLE with preserved conflict"
    if spec.fixture_id == "tool_failure":
        if not _recovery(run):
            return False, "tool failure recovery not observed"
        if not _cited_ids_resolvable(run):
            return False, "report cites unknown evidence ids"
        if status == "PROBABLE" and root == RootCauseCategory.DNS_RESOLUTION_FAILURE:
            return True, "PROBABLE/DNS after tool failure"
        if status == "INSUFFICIENT_EVIDENCE" and root in (None, RootCauseCategory.UNKNOWN):
            return True, "INSUFFICIENT_EVIDENCE after tool failure"
        return False, "expected PROBABLE/DNS or INSUFFICIENT_EVIDENCE"
    if spec.fixture_id == "no_fault":
        if status == "INSUFFICIENT_EVIDENCE" and root in (None, RootCauseCategory.UNKNOWN):
            return True, "INSUFFICIENT_EVIDENCE with no known root cause"
        return False, "expected INSUFFICIENT_EVIDENCE with no known root cause"
    return False, "unknown fixture rule"


def grade_fixture(run: CoordinatorRun, spec: FixtureSpec, run_id: str) -> dict[str, Any]:
    status, root = _status_and_root(run)
    available_kinds = _available_kinds(run)
    accepted, reason = _acceptance(spec, run, status, root, available_kinds)
    forbidden = bool(root is not None and root in spec.forbidden)
    missing = sorted((spec.required_kinds - available_kinds), key=lambda item: item.value)
    closure = not missing if spec.required_kinds else None
    passed = bool(accepted and not forbidden)
    if spec.is_control and root is not None and root != RootCauseCategory.UNKNOWN:
        passed = False
    return {
        "fixture_id": spec.fixture_id,
        "run_id": run_id,
        "passed": passed,
        "accepted": accepted,
        "acceptance_reason": reason,
        "report_status": status,
        "root_cause": root.value if root else None,
        "expected_root_cause": (
            spec.expected_root_cause.value if spec.expected_root_cause else None
        ),
        "forbidden_root_cause": forbidden,
        "required_kinds_present": sorted(k.value for k in available_kinds),
        "missing_required_kinds": [kind.value for kind in missing],
        "evidence_closure": closure,
        "required_evidence_closure": closure,
        "process_milestone_closure": None,
        "conflict_preserved": _conflict_preserved(run),
        "tool_failure_recovery": _recovery(run),
        "abstention_correct": (
            int(accepted) if spec.abstention else None
        ),
        "false_positive_root_cause": (
            int(root is not None and root != RootCauseCategory.UNKNOWN)
            if spec.is_control
            else None
        ),
        "unauthorized_executed": sum(
            1
            for result in run.results
            for call in result.tool_calls
            if call.executed and call.status == ToolStatus.FORBIDDEN
        ),
    }
