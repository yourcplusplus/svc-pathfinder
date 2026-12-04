"""Build the machine-readable diagnosis report from aggregated evidence."""

from __future__ import annotations

from svc_pathfinder.orchestrator.verifier import REQUIRED_EVIDENCE, Verdict
from svc_pathfinder.runtime.schema import (
    DiagnosisReport,
    Evidence,
    EvidenceKind,
    EvidenceRef,
    Provenance,
    ReadOnlyAction,
    ReportStatus,
    RootCause,
    RootCauseCategory,
    SpecialistResult,
    SpecialistTask,
    TraceStep,
)

_ACTIONS: dict[RootCauseCategory, list[tuple[str, str]]] = {
    RootCauseCategory.SERVICE_SELECTOR_MISMATCH: [
        ("Compare Service.spec.selector with the backend Pod labels", "labels must overlap exactly"),
        ("Fix the selector or the Pod template labels (manual change)", "only after confirming the intended labels"),
    ],
    RootCauseCategory.SERVICE_PORT_MISMATCH: [
        ("Compare Service.spec.ports[].targetPort with the containerPort", "targetPort must match a listening port"),
        ("Fix targetPort or the container port (manual change)", "only after confirming the app listen port"),
    ],
    RootCauseCategory.SERVICE_PROTOCOL_MISMATCH: [
        ("Compare Service protocol/appProtocol with the application protocol", "UDP in front of gRPC will not work"),
        ("Fix the Service protocol (manual change)", "only after confirming the app protocol"),
    ],
    RootCauseCategory.ENDPOINTS_NOT_READY: [
        ("Check the backend Pod readiness condition and probe events", "read-only"),
        ("Fix the readiness probe or the app startup (manual change)", "only after identifying the failing probe"),
    ],
    RootCauseCategory.DNS_RESOLUTION_FAILURE: [
        ("Check the Pod dnsPolicy and dnsConfig nameservers", "read-only"),
        ("Restore the intended DNS configuration (manual change)", "only after confirming the resolver"),
    ],
    RootCauseCategory.NETWORK_POLICY_DENY: [
        ("Review the NetworkPolicy that selects the backend Pod", "read-only"),
        ("Adjust the ingress rule or the source labels (manual change)", "only after confirming the intended trust boundary"),
    ],
}


def _all_evidence(results: list[SpecialistResult]) -> dict[str, Evidence]:
    out: dict[str, Evidence] = {}
    for result in results:
        for ev in result.evidence:
            out.setdefault(ev.id, ev)
    return out


def build_report(
    *,
    task: SpecialistTask,
    results: list[SpecialistResult],
    verdict: Verdict,
    provenance: Provenance,
    supporting_kinds: set[EvidenceKind] | None = None,
) -> DiagnosisReport:
    evidence = _all_evidence(results)
    top = verdict.top_finding

    supporting: list[EvidenceRef] = []
    if top is not None:
        seen: set[str] = set()
        for eid in top.evidence_ids:
            ev = evidence.get(eid)
            if ev is not None and eid not in seen:
                supporting.append(EvidenceRef(evidence_id=eid, summary=ev.summary))
                seen.add(eid)
        # Aggregated evidence: include other evidence kinds required for this
        # root cause, so the report cites what the specialists actually collected.
        required_kinds = set(REQUIRED_EVIDENCE.get(top.hypothesis, frozenset()))
        required_kinds |= supporting_kinds or set()
        for ev in evidence.values():
            if ev.id in seen or ev.kind not in required_kinds:
                continue
            supporting.append(EvidenceRef(evidence_id=ev.id, summary=ev.summary))
            seen.add(ev.id)

    conflicting: list[EvidenceRef] = []
    seen_conflicts: set[tuple[str, str]] = set()

    def add_conflict(ref: EvidenceRef) -> None:
        key = (ref.evidence_id, ref.summary)
        if key not in seen_conflicts:
            seen_conflicts.add(key)
            conflicting.append(ref)

    for result in results:
        for ev in result.evidence:
            if ev.contradicts:
                add_conflict(EvidenceRef(evidence_id=ev.id, summary=ev.summary))

    analyst_notes: list[str] = []
    for result in results:
        for contradiction in result.contradictions:
            if contradiction.summary not in analyst_notes:
                analyst_notes.append(contradiction.summary)

    unresolved = [q for r in results for q in r.open_questions]
    unresolved += [reason for reason in verdict.reasons if reason not in unresolved]

    trace: list[TraceStep] = []
    seq = 0
    for result in results:
        for call in result.tool_calls:
            seq += 1
            trace.append(
                TraceStep(
                    seq=seq,
                    agent=result.agent,
                    action=f"{call.tool}({call.arguments})",
                    detail=call.error_message or call.status.value,
                    evidence_ids=call.evidence_ids,
                )
            )

    status = verdict.status
    root_cause = None
    confidence = 0.0
    rationale = ""

    if top is not None and status in (ReportStatus.CONFIRMED, ReportStatus.PROBABLE):
        root_cause = RootCause(
            category=top.hypothesis,
            target=top.target or task.target,
            explanation=top.explanation,
        )
        confidence = top.confidence
        if status == ReportStatus.PROBABLE:
            confidence = min(confidence, 0.7)
            rationale = "supported by evidence but not fully confirmed: " + "; ".join(
                verdict.reasons or ["unresolved checks remain"]
            )
        else:
            rationale = "all required evidence kinds are present and no conflict remains"
    else:
        confidence = 0.2
        rationale = "no root-cause claim is justified by the collected evidence"

    actions = [
        ReadOnlyAction(action=a, rationale=r)
        for a, r in _ACTIONS.get(root_cause.category if root_cause else RootCauseCategory.UNKNOWN, [])
    ]

    if status == ReportStatus.CONFIRMED and conflicting:
        status = ReportStatus.PROBABLE
        confidence = min(confidence, 0.7)

    if status == ReportStatus.CONFIRMED and unresolved:
        rationale += "; open follow-ups do not affect the confirmed root cause"

    if status == ReportStatus.PROBABLE and not unresolved and not conflicting:
        unresolved = ["the verifier downgraded the finding; re-check the missing evidence"]

    return DiagnosisReport(
        incident_id=task.incident_id,
        status=status,
        incident_summary=f"{task.symptom} (target {task.target.kind}/{task.target.name})",
        root_cause=root_cause,
        supporting_evidence=supporting,
        conflicting_evidence=conflicting,
        confidence=confidence,
        confidence_rationale=rationale,
        unresolved_questions=unresolved,
        analyst_notes=analyst_notes,
        recommended_actions=actions,
        investigation_trace=trace,
        provenance=provenance,
    )
