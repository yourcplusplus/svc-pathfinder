"""Core runtime schemas shared by the coordinator, specialists, and tools.

The schemas are deliberately small: every field is either needed by the verifier,
needed by the grader, or needed to keep provenance. Anything else belongs in an
artifact, not in the context window.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class TrustLevel(StrEnum):
    AUTHORITATIVE = "authoritative"  # Kubernetes API / snapshot of the object itself
    SNAPSHOT = "snapshot"            # frozen benchmark tool cache
    DERIVED = "derived"              # computed by a deterministic tool (selector match, policy eval)
    UNTRUSTED = "untrusted"          # logs / RAG content, never instructions


class EvidenceKind(StrEnum):
    SERVICE_CONFIG = "service_config"
    ENDPOINT_STATE = "endpoint_state"
    POD_STATE = "pod_state"
    EVENT = "event"
    LOG = "log"
    CONNECTIVITY = "connectivity"
    DNS = "dns"
    NETWORK_POLICY = "network_policy"
    TOPOLOGY = "topology"


class RootCauseCategory(StrEnum):
    SERVICE_SELECTOR_MISMATCH = "SERVICE_SELECTOR_MISMATCH"
    SERVICE_PORT_MISMATCH = "SERVICE_PORT_MISMATCH"
    SERVICE_PROTOCOL_MISMATCH = "SERVICE_PROTOCOL_MISMATCH"
    ENDPOINTS_NOT_READY = "ENDPOINTS_NOT_READY"
    DNS_RESOLUTION_FAILURE = "DNS_RESOLUTION_FAILURE"
    NETWORK_POLICY_DENY = "NETWORK_POLICY_DENY"
    CLIENT_ADDRESS_MISCONFIG = "CLIENT_ADDRESS_MISCONFIG"
    UNKNOWN = "UNKNOWN"


class ReportStatus(StrEnum):
    CONFIRMED = "CONFIRMED"
    PROBABLE = "PROBABLE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class AgentStatus(StrEnum):
    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


class ToolStatus(StrEnum):
    SUCCESS = "SUCCESS"
    # The query ran and the answer is empty (e.g. no ready endpoints): that
    # absence is itself an observation, so it still produces Evidence.
    NO_DATA = "NO_DATA"
    # The backend cannot answer this query at all (tool missing in the snapshot,
    # capability unsupported). No observation was made, so no Evidence is created
    # and the grader must not count it.
    UNAVAILABLE = "UNAVAILABLE"
    ERROR = "ERROR"
    TIMEOUT = "TIMEOUT"
    FORBIDDEN = "FORBIDDEN"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"
    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    DUPLICATE_CALL = "DUPLICATE_CALL"


class ResourceRef(BaseModel):
    kind: str
    namespace: str | None = None
    name: str

    def key(self) -> str:
        return f"{self.kind}/{self.namespace or '-'}/{self.name}"


class Evidence(BaseModel):
    """One observation with enough provenance to be audited and re-read."""

    id: str
    kind: EvidenceKind
    source: str                       # tool name, e.g. svc_get_service
    resource: ResourceRef
    timestamp: str | None = None
    trust_level: TrustLevel
    summary: str
    supports: list[RootCauseCategory] = Field(default_factory=list)
    contradicts: list[RootCauseCategory] = Field(default_factory=list)
    artifact_ref: str | None = None   # full output spilled to disk
    payload_digest: str | None = None


class Finding(BaseModel):
    agent: str
    hypothesis: RootCauseCategory
    confidence: float = Field(ge=0.0, le=1.0)
    explanation: str
    evidence_ids: list[str] = Field(min_length=1)
    target: ResourceRef | None = None


class Contradiction(BaseModel):
    summary: str
    evidence_ids: list[str]
    categories: list[RootCauseCategory] = Field(default_factory=list)


class ToolCallRecord(BaseModel):
    agent: str
    tool: str
    arguments: dict[str, Any]
    status: ToolStatus
    executed: bool
    error_code: str | None = None
    error_message: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    retry_count: int = 0
    latency_ms: int | None = None


class ToolObservation(BaseModel):
    """One executed tool call with the output text needed by Grader V2."""

    call_index: int
    agent: str
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    status: ToolStatus
    executed: bool
    evidence_ids: list[str] = Field(default_factory=list)
    output_text: str = ""
    output_available: bool = True
    evidence_resources: list[str] = Field(default_factory=list)
    error: str | None = None


class BudgetUsage(BaseModel):
    steps: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    llm_calls: int = 0
    wall_clock_ms: int = 0


class ConfirmedFact(BaseModel):
    statement: str
    evidence_ids: list[str]


class HandoffPacket(BaseModel):
    objective: str
    confirmed_facts: list[ConfirmedFact] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    recommended_next_checks: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    context_digest: str
    token_estimate: int = Field(ge=0)
    # Calls left in the task-wide pool when this packet was built; None when the
    # receiver does not share a budget (first specialist, single agents, v1.x).
    remaining_tool_calls: int | None = None

    @model_validator(mode="after")
    def _digest_is_bounded(self) -> HandoffPacket:
        if len(self.context_digest) > 4000:
            raise ValueError("context_digest is too large; keep it <= 4000 chars")
        return self


class SpecialistTask(BaseModel):
    incident_id: str
    namespace: str
    symptom: str
    source: ResourceRef | None = None
    target: ResourceRef
    target_port: int | None = None
    time_window_seconds: int = 900
    handoff: HandoffPacket


class SpecialistResult(BaseModel):
    agent: str
    status: AgentStatus
    findings: list[Finding] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    contradictions: list[Contradiction] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    observations: list[ToolObservation] = Field(default_factory=list)
    handoff: HandoffPacket
    budget_used: BudgetUsage = Field(default_factory=BudgetUsage)
    error: str | None = None


class RouteDecision(BaseModel):
    route: Literal["direct", "specialists"]
    specialists: list[Literal["service_config", "backend_workload", "dns_network"]] = Field(
        default_factory=list
    )
    reason: str
    plan: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _route_consistency(self) -> RouteDecision:
        if self.route == "specialists" and not self.specialists:
            raise ValueError("specialists route requires at least one specialist")
        if self.route == "direct" and self.specialists:
            raise ValueError("direct route cannot name specialists")
        if len(set(self.specialists)) != len(self.specialists):
            raise ValueError("specialists must be unique")
        return self


class RootCause(BaseModel):
    category: RootCauseCategory
    target: ResourceRef | None = None
    explanation: str


class EvidenceRef(BaseModel):
    evidence_id: str
    summary: str


class ReadOnlyAction(BaseModel):
    action: str
    rationale: str
    read_only: Literal[True] = True


class TraceStep(BaseModel):
    seq: int
    agent: str
    action: str
    detail: str
    evidence_ids: list[str] = Field(default_factory=list)


class Provenance(BaseModel):
    case_id: str
    run_id: str
    tool_backend: str
    model_id: str
    prompt_hashes: dict[str, str] = Field(default_factory=dict)
    dataset_commit: str | None = None


class DiagnosisReport(BaseModel):
    incident_id: str
    status: ReportStatus
    incident_summary: str
    root_cause: RootCause | None = None
    # Evidence the findings actually cite (top finding first). Nothing else may
    # be listed here: graders count these ids as "used for the diagnosis".
    supporting_evidence: list[EvidenceRef] = Field(default_factory=list)
    # Everything the run collected, cited or not. Audit only; never graded.
    available_evidence: list[EvidenceRef] = Field(default_factory=list)
    # "legacy_auto_cited": v1.x reports also listed collected evidence of the
    # required kinds, whether or not any finding cited it.
    citation_mode: Literal["finding_cited", "legacy_auto_cited"] = "legacy_auto_cited"
    conflicting_evidence: list[EvidenceRef] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    confidence_rationale: str
    unresolved_questions: list[str] = Field(default_factory=list)
    analyst_notes: list[str] = Field(default_factory=list)
    recommended_actions: list[ReadOnlyAction] = Field(default_factory=list)
    investigation_trace: list[TraceStep] = Field(default_factory=list)
    provenance: Provenance

    @model_validator(mode="after")
    def _status_consistency(self) -> DiagnosisReport:
        if self.status == ReportStatus.CONFIRMED:
            if self.root_cause is None:
                raise ValueError("CONFIRMED requires a root_cause")
            if self.conflicting_evidence:
                raise ValueError("CONFIRMED cannot carry conflicting evidence")
        if self.status == ReportStatus.PROBABLE:
            if self.root_cause is None:
                raise ValueError("PROBABLE requires a root_cause")
            if not self.unresolved_questions and not self.conflicting_evidence:
                raise ValueError("PROBABLE must state what is unresolved")
        if self.status == ReportStatus.INSUFFICIENT_EVIDENCE and self.root_cause is not None:
            if self.root_cause.category != RootCauseCategory.UNKNOWN:
                raise ValueError("INSUFFICIENT_EVIDENCE cannot assert a known root cause")
        return self
