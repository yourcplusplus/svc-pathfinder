"""The single agent loop shared by the coordinator and all specialists."""

from __future__ import annotations

import json
import re
import time
from typing import Any, Protocol

from pydantic import BaseModel, Field, ValidationError

from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.runtime.artifacts import ArtifactStore
from svc_pathfinder.runtime.context import ContextAssembler, estimate_tokens, truncate_tool_output
from svc_pathfinder.runtime.guardrails import (
    CapabilityRegistry,
    GuardCounters,
    RepeatedCallGuard,
    RunBudget,
    ToolExecutor,
    ToolGuard,
)
from svc_pathfinder.runtime.memory import (
    EvidenceStore,
    HandoffBuilder,
    SessionMemory,
    WorkingMemory,
    task_to_text,
)
from svc_pathfinder.runtime.profiles import Profile
from svc_pathfinder.runtime.schema import (
    AgentStatus,
    BudgetUsage,
    Contradiction,
    Finding,
    RootCauseCategory,
    SpecialistResult,
    SpecialistTask,
    ToolCallRecord,
    ToolObservation,
    ToolStatus,
)
from svc_pathfinder.tools.contracts import DiagnosticBackend
from svc_pathfinder.tools.registry import ToolRegistry


class LLMToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class LLMResponse(BaseModel):
    content: str = ""
    tool_calls: list[LLMToolCall] = Field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""  # model identifier reported by the provider, if any


class LLMClient(Protocol):
    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tool_choice: str,
    ) -> LLMResponse: ...


class ScriptedLLM:
    """Deterministic test double: returns pre-baked responses in order."""

    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tool_choice: str,
    ) -> LLMResponse:
        self.calls.append({"messages": messages, "tools": tools, "tool_choice": tool_choice})
        if not self._responses:
            raise RuntimeError("ScriptedLLM ran out of responses")
        return self._responses.pop(0)


class AgentSpec(Protocol):
    name: str
    system_prompt: str
    allowed_tools: frozenset[str]
    max_steps: int
    max_tool_calls: int


class FinalFinding(BaseModel):
    hypothesis: RootCauseCategory
    confidence: float = Field(ge=0.0, le=1.0)
    explanation: str
    evidence_ids: list[str] = Field(min_length=1)


class SpecialistFinal(BaseModel):
    status: AgentStatus = AgentStatus.SUCCESS
    findings: list[FinalFinding] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)


def _strip_fences(text: str) -> str:
    clean = text.strip()
    if clean.startswith("```"):
        clean = clean.split("```")[1]
        clean = clean.removeprefix("json")
    return clean.strip()


def parse_final(content: str) -> SpecialistFinal:
    return SpecialistFinal.model_validate(json.loads(_strip_fences(content)))


def _budget_delta(start: BudgetUsage, end: BudgetUsage) -> BudgetUsage:
    return BudgetUsage(
        steps=end.steps - start.steps,
        tool_calls=end.tool_calls - start.tool_calls,
        input_tokens=end.input_tokens - start.input_tokens,
        output_tokens=end.output_tokens - start.output_tokens,
        llm_calls=end.llm_calls - start.llm_calls,
        wall_clock_ms=end.wall_clock_ms - start.wall_clock_ms,
    )


_HTTP_STATUS_RE = re.compile(r"LLM HTTP (\d{3})")


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _error_kind(exception_name: str) -> str:
    """Fallback for LLM clients that raise plain exceptions (tests, v1.x)."""
    return "timeout" if "Timeout" in exception_name else "transport"


def _http_status(message: str) -> int | None:
    match = _HTTP_STATUS_RE.search(message)
    return int(match.group(1)) if match else None


class AgentLoop:
    def __init__(
        self,
        *,
        llm: LLMClient,
        backend: DiagnosticBackend,
        registry: ToolRegistry,
        config: RuntimeConfig | None = None,
        session: SessionMemory | None = None,
        profile: Profile | None = None,
        artifact_store: ArtifactStore | None = None,
        shared_budget: RunBudget | None = None,
    ) -> None:
        self.llm = llm
        self.backend = backend
        self.registry = registry
        self.config = config or RuntimeConfig()
        self.session = session or SessionMemory()
        self.profile = profile
        self.artifact_store = artifact_store or ArtifactStore(self.config.artifacts_dir)
        self.shared_budget = shared_budget

    async def run(self, task: SpecialistTask, spec: AgentSpec) -> SpecialistResult:
        if self.profile is not None and self.profile.is_single:
            max_steps = self.profile.max_steps
        else:
            max_steps = spec.max_steps
        if self.shared_budget is not None:
            budget = self.shared_budget
            start_usage = budget.snapshot()
        else:
            if self.profile is not None and self.profile.is_single:
                max_tool_calls = self.profile.max_tool_calls
                max_input_tokens = self.profile.max_total_input_tokens
                max_output_tokens = self.profile.max_total_output_tokens
            else:
                max_tool_calls = spec.max_tool_calls
                max_input_tokens = self.config.max_total_input_tokens
                max_output_tokens = self.config.max_total_output_tokens
            budget = RunBudget(
                max_steps=max_steps,
                max_tool_calls=max_tool_calls,
                max_input_tokens=max_input_tokens,
                max_output_tokens=max_output_tokens,
                wall_clock_seconds=self.config.wall_clock_seconds,
            )
            start_usage = None
        counters = GuardCounters()
        guard = ToolGuard(
            CapabilityRegistry({spec.name: spec.allowed_tools}),
            self.registry,
            incident_namespace=task.namespace,
            counters=counters,
        )
        executor = ToolExecutor(
            self.backend,
            self.registry,
            guard,
            budget,
            RepeatedCallGuard(),
            retry_transient=self.config.retry_transient,
            artifacts=self.artifact_store,
            run_id=task.incident_id,
        )
        assembler = ContextAssembler(
            context_window=(
                self.profile.context_window if self.profile else self.config.context_window
            ),
            compaction_threshold_pct=self.config.compaction_threshold_pct,
        )

        store = EvidenceStore()
        working = WorkingMemory(objective=task.symptom)
        history: list[dict[str, Any]] = []
        tool_records: list[ToolCallRecord] = []
        observations: list[ToolObservation] = []
        final: SpecialistFinal | None = None
        error: str | None = None
        snapshots = 0
        response_models: set[str] = set()
        force_final = False
        repair_attempts = 0

        self.session.append(
            "run_start",
            spec.name,
            {
                "incident_id": task.incident_id,
                "target": task.target.model_dump(),
                "profile": self.profile.flags() if self.profile else None,
            },
        )

        steps_taken = 0
        for step in range(max_steps):
            if budget.exhausted_reason():
                error = budget.exhausted_reason()
                self.session.append(
                    "error", spec.name, {"error": error, "error_kind": "budget"}
                )
                break
            budget.note_step()
            steps_taken += 1
            bundle = assembler.build(
                system_prompt=spec.system_prompt,
                task_text=task_to_text(task),
                history=history,
                evidence=store.all(),
                working_memory=(
                    working
                    if self.profile is not None and self.profile.memory_mode == "digest"
                    else None
                ),
            )
            snapshots += 1
            snapshot = bundle.snapshot
            self.session.append(
                "context_snapshot",
                spec.name,
                {
                    "step": step,
                    "layers": snapshot.layers,
                    "total_tokens": snapshot.total_tokens,
                    "kept_evidence_ids": snapshot.kept_evidence_ids,
                    "dropped_messages": snapshot.dropped_messages,
                    "compacted": snapshot.compacted,
                    "digest_hash": snapshot.digest_hash,
                    "working_memory_evidence_ids": (
                        list(working.evidence_ids)
                        if self.profile is not None
                        and self.profile.memory_mode == "digest"
                        else []
                    ),
                    "history_tail_len": len(history),
                },
                evidence_ids=snapshot.kept_evidence_ids,
            )
            tool_choice = "none" if force_final or step == max_steps - 1 else "auto"
            tools = self.registry.schemas(spec.allowed_tools) if tool_choice == "auto" else []
            call_started = time.perf_counter()
            try:
                response = await self.llm.complete(bundle.messages, tools, tool_choice)
            except Exception as exc:  # noqa: BLE001 - LLM failures become run errors
                error = f"LLM_ERROR: {type(exc).__name__}: {exc}"
                # Structured copy of the error string: the runner tells provider
                # failures (timeout/connection/http status) from anything else.
                self.session.append(
                    "error",
                    spec.name,
                    {
                        "error": error,
                        "error_kind": getattr(exc, "kind", None)
                        or _error_kind(type(exc).__name__),
                        "http_status": getattr(exc, "http_status", None)
                        or _http_status(str(exc)),
                        "latency_ms": _elapsed_ms(call_started),
                    },
                )
                break
            call_latency_ms = _elapsed_ms(call_started)
            if response.model:
                response_models.add(response.model)

            budget.note_llm_call(
                response.input_tokens
                or sum(estimate_tokens(str(m.get("content", ""))) for m in bundle.messages),
                response.output_tokens or estimate_tokens(response.content),
            )
            self.session.append(
                "llm_call",
                spec.name,
                {
                    "step": step,
                    "tool_calls": [c.name for c in response.tool_calls],
                    "latency_ms": call_latency_ms,
                },
            )

            if not response.tool_calls:
                try:
                    final = parse_final(response.content)
                    break
                except (json.JSONDecodeError, ValidationError, IndexError) as exc:
                    if repair_attempts < 1 and step + 1 < max_steps:
                        repair_attempts += 1
                        self.session.append(
                            "repair", spec.name, {"reason": str(exc)[:200]}
                        )
                        history.append({"role": "assistant", "content": response.content})
                        history.append(
                            {
                                "role": "user",
                                "content": (
                                    "Your previous response was not valid JSON for the required "
                                    "schema. Return ONLY one JSON object with keys status, findings, "
                                    "open_questions, contradictions. No prose, no markdown fences. "
                                    "Every finding MUST include hypothesis, confidence, explanation, "
                                    "and a non-empty evidence_ids array using ids returned by tools."
                                ),
                            }
                        )
                        continue
                    error = f"MODEL_OUTPUT_INVALID: {exc}"
                    self.session.append(
                        "error",
                        spec.name,
                        {"error": error, "error_kind": "model_output"},
                    )
                    break

            history.append(
                {
                    "role": "assistant",
                    "content": response.content,
                    "tool_calls": [
                        {"id": c.id, "name": c.name, "arguments": c.arguments}
                        for c in response.tool_calls
                    ],
                }
            )

            for call in response.tool_calls:
                execution = await executor.execute(spec.name, call.name, call.arguments)
                tool_records.append(execution.record)
                if execution.evidence is not None:
                    store.add(execution.evidence)
                    working.add_evidence(execution.evidence.id)
                    self.session.add_evidence(execution.evidence)
                output_text = ""
                if execution.result is not None and execution.result.status in {
                    ToolStatus.SUCCESS,
                    ToolStatus.NO_DATA,
                }:
                    output_text = json.dumps(
                        {
                            "summary": execution.result.summary,
                            "data": execution.result.data,
                        },
                        ensure_ascii=False,
                        default=str,
                        sort_keys=True,
                    )[:200_000]
                observations.append(
                    ToolObservation(
                        call_index=len(observations) + 1,
                        agent=spec.name,
                        tool=call.name,
                        arguments=call.arguments,
                        status=execution.record.status,
                        executed=execution.record.executed,
                        evidence_ids=list(execution.record.evidence_ids),
                        output_text=output_text,
                        output_available=bool(output_text),
                        evidence_resources=(
                            [execution.evidence.resource.name]
                            if execution.evidence is not None
                            else []
                        ),
                    )
                )
                history.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "name": call.name,
                        "content": self._tool_content(execution.result, execution.record),
                    }
                )
                if not execution.record.executed and execution.record.error_code == "BUDGET_EXHAUSTED":
                    # Do not break: every tool_call_id needs a tool message, otherwise
                    # the next OpenAI-compatible request is rejected with HTTP 400.
                    force_final = True

        if final is None and error is None:
            error = (
                "STEP_BUDGET_EXHAUSTED"
                if steps_taken >= max_steps
                else "NO_FINAL_ANSWER"
            )
            self.session.append(
                "error",
                spec.name,
                {"error": error, "error_kind": "budget" if steps_taken else "no_final"},
            )

        findings: list[Finding] = []
        open_questions: list[str] = []
        contradiction_strings: list[str] = []
        contradiction_objects: list[Contradiction] = []
        status = AgentStatus.PARTIAL
        if final is not None:
            status = final.status
            open_questions = list(final.open_questions)
            contradiction_strings = list(final.contradictions)
            allowed_categories = getattr(spec, "allowed_categories", None)
            for raw in final.findings:
                if allowed_categories is not None and raw.hypothesis not in allowed_categories:
                    # Outside this agent's authority: keep the observation as an
                    # open question so it cannot outrank the owning specialist.
                    open_questions.append(
                        f"out-of-scope hypothesis {raw.hypothesis.value} "
                        f"(confidence {raw.confidence}), noted but not claimed: "
                        f"{raw.explanation[:200]} [{', '.join(raw.evidence_ids)}]"
                    )
                    self.session.append(
                        "demoted_finding",
                        spec.name,
                        {
                            "hypothesis": raw.hypothesis.value,
                            "confidence": raw.confidence,
                        },
                        evidence_ids=list(raw.evidence_ids),
                    )
                    continue
                known_ids = [i for i in raw.evidence_ids if store.maybe_get(i) is not None]
                if not known_ids:
                    open_questions.append(
                        f"finding {raw.hypothesis.value} cited unknown evidence ids"
                    )
                    status = AgentStatus.PARTIAL
                    continue
                findings.append(
                    Finding(
                        agent=spec.name,
                        hypothesis=raw.hypothesis,
                        confidence=raw.confidence,
                        explanation=raw.explanation,
                        evidence_ids=known_ids,
                        target=task.target,
                    )
                )
        contradiction_objects = [
            Contradiction(summary=c, evidence_ids=[]) for c in contradiction_strings
        ]
        if error and status == AgentStatus.SUCCESS:
            status = AgentStatus.PARTIAL

        handoff = HandoffBuilder.build(
            objective=task.symptom,
            findings=[
                (f.hypothesis, f.explanation, f.evidence_ids)
                for f in findings
                if f.confidence >= 0.7
            ],
            open_questions=open_questions,
            contradictions=contradiction_strings,
            recommended_next_checks=[],
            evidence_ids=store.ids(),
        )

        end_usage = budget.snapshot()
        result_budget = (
            _budget_delta(start_usage, end_usage)
            if start_usage is not None
            else end_usage
        )
        result = SpecialistResult(
            agent=spec.name,
            status=status,
            findings=findings,
            evidence=store.all(),
            contradictions=contradiction_objects,
            open_questions=open_questions,
            tool_calls=tool_records,
            observations=observations,
            handoff=handoff,
            budget_used=result_budget,
            error=error,
        )
        cited_evidence_ids = sorted(
            {evidence_id for finding in findings for evidence_id in finding.evidence_ids}
        )
        handoff_evidence_used = sorted(
            set(cited_evidence_ids) & set(task.handoff.evidence_ids)
        )
        self.session.append(
            "run_end",
            spec.name,
            {
                "status": status.value,
                "findings": [f.hypothesis.value for f in findings],
                "tool_calls": len(tool_records),
                "error": error,
                "context_snapshots": snapshots,
                "cited_evidence_ids": cited_evidence_ids,
                "handoff_evidence_used": handoff_evidence_used,
                "response_models": sorted(response_models),
                "budget_used": result_budget.model_dump(),
            },
            evidence_ids=store.ids(),
        )
        return result

    @staticmethod
    def _tool_content(result, record: ToolCallRecord) -> str:
        if result is None:
            return json.dumps(
                {"status": record.status.value, "error": record.error_message},
                ensure_ascii=False,
            )
        payload = {
            "status": result.status.value,
            "summary": result.summary,
            "data": result.data,
            "error": result.error_message,
        }
        text = json.dumps(payload, ensure_ascii=False, default=str)
        trimmed, _ = truncate_tool_output(text)
        return trimmed
