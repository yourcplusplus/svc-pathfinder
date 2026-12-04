"""Deterministic evidence verifier.

It does not ask an LLM whether the diagnosis is good. It checks the evidence
graph and the specialists' statuses, then returns one of the three report states.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from svc_pathfinder.runtime.schema import (
    AgentStatus,
    EvidenceKind,
    Finding,
    ReportStatus,
    RootCauseCategory,
    SpecialistResult,
)

REQUIRED_EVIDENCE: dict[RootCauseCategory, frozenset[EvidenceKind]] = {    RootCauseCategory.SERVICE_SELECTOR_MISMATCH: frozenset(
        {EvidenceKind.SERVICE_CONFIG, EvidenceKind.ENDPOINT_STATE}
    ),
    RootCauseCategory.SERVICE_PORT_MISMATCH: frozenset(
        {EvidenceKind.SERVICE_CONFIG, EvidenceKind.ENDPOINT_STATE}
    ),
    RootCauseCategory.SERVICE_PROTOCOL_MISMATCH: frozenset({EvidenceKind.SERVICE_CONFIG}),
    RootCauseCategory.ENDPOINTS_NOT_READY: frozenset(
        {EvidenceKind.ENDPOINT_STATE, EvidenceKind.POD_STATE}
    ),
    RootCauseCategory.DNS_RESOLUTION_FAILURE: frozenset({EvidenceKind.DNS, EvidenceKind.POD_STATE}),
    RootCauseCategory.NETWORK_POLICY_DENY: frozenset(
        {EvidenceKind.NETWORK_POLICY, EvidenceKind.CONNECTIVITY}
    ),
    RootCauseCategory.CLIENT_ADDRESS_MISCONFIG: frozenset(
        {EvidenceKind.SERVICE_CONFIG, EvidenceKind.LOG}
    ),
}

# A concrete configuration cause outranks the generic "endpoints not ready"
# symptom: the symptom is often downstream of the configuration cause.
CAUSE_PRIORITY: dict[RootCauseCategory, int] = {
    RootCauseCategory.SERVICE_SELECTOR_MISMATCH: 6,
    RootCauseCategory.SERVICE_PORT_MISMATCH: 6,
    RootCauseCategory.SERVICE_PROTOCOL_MISMATCH: 6,
    RootCauseCategory.DNS_RESOLUTION_FAILURE: 6,
    RootCauseCategory.NETWORK_POLICY_DENY: 6,
    RootCauseCategory.CLIENT_ADDRESS_MISCONFIG: 5,
    RootCauseCategory.ENDPOINTS_NOT_READY: 4,
    RootCauseCategory.UNKNOWN: 0,
}


def rank_finding(finding: Finding) -> tuple[int, float]:
    return CAUSE_PRIORITY.get(finding.hypothesis, 0), finding.confidence


@dataclass
class Verdict:
    status: ReportStatus
    top_finding: Finding | None
    missing_kinds: list[EvidenceKind] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    partial: bool = False
    has_conflict: bool = False


def _available_kinds(results: list[SpecialistResult]) -> set[EvidenceKind]:
    return {e.kind for r in results for e in r.evidence}


def verify(results: list[SpecialistResult]) -> Verdict:
    findings = [f for r in results for f in r.findings]
    # Model-declared contradictions are analyst notes, not evidence. Only an
    # evidence object that explicitly contradicts a category downgrades the report.
    has_conflict = any(e.contradicts for r in results for e in r.evidence)

    if not findings:
        return Verdict(
            status=ReportStatus.INSUFFICIENT_EVIDENCE,
            top_finding=None,
            reasons=["no specialist produced a root-cause finding"],
            partial=any(r.status != AgentStatus.SUCCESS for r in results),
            has_conflict=has_conflict,
        )

    top = sorted(findings, key=rank_finding, reverse=True)[0]
    owner = next((r for r in results if any(f is top for f in r.findings)), None)
    owner_partial = owner is not None and owner.status != AgentStatus.SUCCESS
    other_partial = any(
        r.status != AgentStatus.SUCCESS for r in results if r is not owner
    )
    cited = _available_kinds(results)
    required = REQUIRED_EVIDENCE.get(top.hypothesis, frozenset())
    missing = sorted(required - cited, key=lambda k: k.value)

    reasons: list[str] = []
    if missing:
        reasons.append(
            "missing required evidence kinds: " + ", ".join(k.value for k in missing)
        )
    if has_conflict:
        reasons.append("conflicting evidence present")
    if owner_partial:
        reasons.append("the specialist that produced the top finding did not complete cleanly")
    if other_partial:
        reasons.append(
            "another specialist did not complete cleanly; required evidence is unaffected"
        )

    if not missing and not has_conflict and not owner_partial:
        status = ReportStatus.CONFIRMED
    elif cited:
        status = ReportStatus.PROBABLE
    else:
        status = ReportStatus.INSUFFICIENT_EVIDENCE

    if status == ReportStatus.INSUFFICIENT_EVIDENCE:
        top = None

    return Verdict(
        status=status,
        top_finding=top,
        missing_kinds=missing,
        reasons=reasons,
        partial=owner_partial or other_partial,
        has_conflict=has_conflict,
    )
