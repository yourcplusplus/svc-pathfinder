"""Working / Session / Knowledge memory.

Working memory is what the agent is currently doing. Session memory is an
append-only event log with provenance. Knowledge memory is read-only and lives
behind a protocol so the runtime degrades when it is unavailable.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Protocol

from pydantic import BaseModel, Field

from svc_pathfinder.runtime.schema import (
    BudgetUsage,
    ConfirmedFact,
    Evidence,
    HandoffPacket,
    RootCauseCategory,
    SpecialistResult,
    SpecialistTask,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TraceEvent(BaseModel):
    seq: int
    ts: str = Field(default_factory=_now)
    type: str
    agent: str
    payload: dict[str, Any] = Field(default_factory=dict)
    evidence_ids: list[str] = Field(default_factory=list)


class EvidenceStore:
    def __init__(self) -> None:
        self._items: dict[str, Evidence] = {}
        self._order: list[str] = []

    def add(self, evidence: Evidence) -> None:
        if evidence.id not in self._items:
            self._order.append(evidence.id)
        self._items[evidence.id] = evidence

    def get(self, evidence_id: str) -> Evidence:
        if evidence_id not in self._items:
            raise KeyError(f"unknown evidence id {evidence_id!r}")
        return self._items[evidence_id]

    def maybe_get(self, evidence_id: str) -> Evidence | None:
        return self._items.get(evidence_id)

    def ids(self) -> list[str]:
        return list(self._order)

    def all(self) -> list[Evidence]:
        return [self._items[i] for i in self._order]

    def __len__(self) -> int:
        return len(self._items)


class SessionMemory:
    def __init__(self) -> None:
        self.events: list[TraceEvent] = []
        self.evidence = EvidenceStore()
        self._seq = 0

    def append(
        self,
        type: str,
        agent: str,
        payload: dict[str, Any] | None = None,
        evidence_ids: list[str] | None = None,
    ) -> TraceEvent:
        self._seq += 1
        event = TraceEvent(
            seq=self._seq,
            type=type,
            agent=agent,
            payload=payload or {},
            evidence_ids=evidence_ids or [],
        )
        self.events.append(event)
        return event

    def add_evidence(self, evidence: Evidence) -> None:
        self.evidence.add(evidence)
        self.append(
            "evidence",
            agent=evidence.source,
            payload={"kind": evidence.kind.value, "summary": evidence.summary},
            evidence_ids=[evidence.id],
        )

    def resume_digest(self) -> str:
        lines = ["[session resume]"]
        for ev in self.events:
            if ev.type in {"decision", "handoff", "report", "error"}:
                lines.append(f"- {ev.type} by {ev.agent}: {str(ev.payload)[:200]}")
        return "\n".join(lines)


class WorkingMemory(BaseModel):
    objective: str
    hypotheses: dict[str, str] = Field(default_factory=dict)
    evidence_ids: list[str] = Field(default_factory=list)
    todo: list[str] = Field(default_factory=list)
    budget: BudgetUsage = Field(default_factory=BudgetUsage)

    def add_evidence(self, evidence_id: str) -> None:
        if evidence_id not in self.evidence_ids:
            self.evidence_ids.append(evidence_id)

    def set_hypothesis(self, category: RootCauseCategory, status: str) -> None:
        self.hypotheses[category.value] = status

    def add_todo(self, item: str) -> None:
        if item not in self.todo:
            self.todo.append(item)

    def complete_todo(self, item: str) -> None:
        if item in self.todo:
            self.todo.remove(item)

    def digest(self, max_chars: int = 1500) -> str:
        lines = [f"objective: {self.objective}"]
        if self.hypotheses:
            lines.append("hypotheses: " + ", ".join(f"{k}={v}" for k, v in self.hypotheses.items()))
        if self.evidence_ids:
            lines.append("evidence: " + ", ".join(self.evidence_ids))
        if self.todo:
            lines.append("todo: " + "; ".join(self.todo))
        digest = "\n".join(lines)
        return digest[:max_chars]


class KnowledgeItem(BaseModel):
    text: str
    citation: str
    source: str


class KnowledgeMemory(Protocol):
    async def search(self, query: str, *, top_k: int = 5) -> list[KnowledgeItem]: ...


class NullKnowledge:
    """Default knowledge memory: always unavailable, never blocks the runtime."""

    degraded = True

    async def search(self, query: str, *, top_k: int = 5) -> list[KnowledgeItem]:
        return []


class HandoffBuilder:
    @staticmethod
    def build(
        *,
        objective: str,
        findings: list[tuple[RootCauseCategory, str, list[str]]],
        open_questions: list[str],
        contradictions: list[str],
        recommended_next_checks: list[str],
        evidence_ids: list[str],
    ) -> HandoffPacket:
        facts: list[ConfirmedFact] = []
        for category, statement, ids in findings:
            facts.append(ConfirmedFact(statement=f"{category.value}: {statement}", evidence_ids=ids))
        digest_lines = [f"objective: {objective}"]
        for f in facts:
            digest_lines.append(f"- {f.statement} [{', '.join(f.evidence_ids)}]")
        if open_questions:
            digest_lines.append("open: " + "; ".join(open_questions))
        if contradictions:
            digest_lines.append("contradictions: " + "; ".join(contradictions))
        digest = "\n".join(digest_lines)[:1500]
        return HandoffPacket(
            objective=objective,
            confirmed_facts=facts,
            open_questions=open_questions,
            contradictions=contradictions,
            recommended_next_checks=recommended_next_checks,
            evidence_ids=evidence_ids,
            context_digest=digest,
            token_estimate=max(1, len(digest) // 4),
        )


    @staticmethod
    def from_results(
        *,
        objective: str,
        results: list[SpecialistResult],
        target_port: int | None = None,
    ) -> HandoffPacket:
        facts: list[ConfirmedFact] = []
        open_questions: list[str] = []
        contradictions: list[str] = []
        evidence_ids: list[str] = []

        for result in results:
            for finding in result.findings:
                if finding.confidence >= 0.7:
                    facts.append(
                        ConfirmedFact(
                            statement=(
                                f"{finding.hypothesis.value}: "
                                f"{finding.explanation[:240]}"
                            ),
                            evidence_ids=finding.evidence_ids,
                        )
                    )
                for evidence_id in finding.evidence_ids:
                    if evidence_id not in evidence_ids:
                        evidence_ids.append(evidence_id)
            open_questions.extend(result.open_questions)
            contradictions.extend(c.summary for c in result.contradictions)
            for evidence in result.evidence:
                if evidence.id not in evidence_ids:
                    evidence_ids.append(evidence.id)

        digest_lines = [f"objective: {objective}"]
        if target_port is not None:
            digest_lines.append(f"target_port: {target_port}")
        for fact in facts:
            digest_lines.append(
                f"- {fact.statement} [{', '.join(fact.evidence_ids)}]"
            )
        if open_questions:
            digest_lines.append("open: " + "; ".join(open_questions[:5]))
        if contradictions:
            digest_lines.append("contradictions: " + "; ".join(contradictions[:5]))
        digest = "\n".join(digest_lines)[:1500]

        return HandoffPacket(
            objective=objective,
            confirmed_facts=facts,
            open_questions=open_questions,
            contradictions=contradictions,
            recommended_next_checks=[],
            evidence_ids=evidence_ids,
            context_digest=digest,
            token_estimate=max(1, len(digest) // 4),
        )


def task_to_text(task: SpecialistTask) -> str:
    parts = [
        f"incident: {task.incident_id}",
        f"namespace: {task.namespace}",
        f"symptom: {task.symptom}",
        f"target: {task.target.kind}/{task.target.namespace}/{task.target.name}",
    ]
    if task.target_port is not None:
        parts.append(f"target_port: {task.target_port}")
    if task.source:
        parts.append(f"source: {task.source.kind}/{task.source.namespace}/{task.source.name}")
    parts.append(f"time_window_seconds: {task.time_window_seconds}")
    parts.append("handoff:\n" + task.handoff.context_digest)
    return "\n".join(parts)
