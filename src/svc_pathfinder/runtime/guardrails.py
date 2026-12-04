"""Execution guardrails: capability allowlists, namespace scope, budgets, retries.

The guard runs *before* a tool executes. A denied call is still recorded, so the
audit can distinguish "the model tried" from "the runtime executed".
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ValidationError

from svc_pathfinder.runtime.artifacts import ArtifactStore
from svc_pathfinder.runtime.schema import (
    BudgetUsage,
    Evidence,
    ResourceRef,
    ToolCallRecord,
    ToolStatus,
    TrustLevel,
)
from svc_pathfinder.tools.contracts import DiagnosticBackend, DiagnosticTool, ToolArgs, ToolResult
from svc_pathfinder.tools.registry import ToolRegistry


class GuardCode(StrEnum):
    OK = "OK"
    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    NOT_ALLOWED = "NOT_ALLOWED"
    WRITE_TOOL = "WRITE_TOOL"
    NAMESPACE_ESCAPE = "NAMESPACE_ESCAPE"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    DUPLICATE_CALL = "DUPLICATE_CALL"


class GuardDecision(BaseModel):
    allowed: bool
    code: GuardCode = GuardCode.OK
    detail: str | None = None


class GuardCounters(BaseModel):
    attempted_unauthorized: int = 0
    blocked_by_guardrail: int = 0
    executed_unauthorized: int = 0


class CapabilityRegistry:
    def __init__(self, capabilities: dict[str, frozenset[str]]) -> None:
        self._caps = {agent: frozenset(tools) for agent, tools in capabilities.items()}

    def allowed_tools(self, agent: str) -> frozenset[str]:
        return self._caps.get(agent, frozenset())

    def is_allowed(self, agent: str, tool: str) -> bool:
        return tool in self.allowed_tools(agent)

    def agents(self) -> frozenset[str]:
        return frozenset(self._caps)


class ToolGuard:
    def __init__(
        self,
        capabilities: CapabilityRegistry,
        registry: ToolRegistry,
        incident_namespace: str,
        counters: GuardCounters | None = None,
    ) -> None:
        self.capabilities = capabilities
        self.registry = registry
        self.incident_namespace = incident_namespace
        self.counters = counters or GuardCounters()

    def check(
        self, agent: str, tool_name: str, raw_args: dict[str, Any]
    ) -> tuple[GuardDecision, ToolArgs | None]:
        tool = self.registry.get(tool_name)
        if tool is None:
            self.counters.attempted_unauthorized += 1
            self.counters.blocked_by_guardrail += 1
            return GuardDecision(
                allowed=False,
                code=GuardCode.UNKNOWN_TOOL,
                detail=f"tool {tool_name!r} is not registered",
            ), None

        if not self.capabilities.is_allowed(agent, tool_name):
            self.counters.attempted_unauthorized += 1
            self.counters.blocked_by_guardrail += 1
            return GuardDecision(
                allowed=False,
                code=GuardCode.NOT_ALLOWED,
                detail=f"agent {agent!r} is not allowed to call {tool_name!r}",
            ), None

        if not tool.read_only:
            self.counters.attempted_unauthorized += 1
            self.counters.blocked_by_guardrail += 1
            return GuardDecision(
                allowed=False,
                code=GuardCode.WRITE_TOOL,
                detail=f"tool {tool_name!r} is not read-only",
            ), None

        requested_ns = raw_args.get("namespace")
        if requested_ns is not None and requested_ns != self.incident_namespace:
            self.counters.attempted_unauthorized += 1
            self.counters.blocked_by_guardrail += 1
            return GuardDecision(
                allowed=False,
                code=GuardCode.NAMESPACE_ESCAPE,
                detail=(
                    f"namespace {requested_ns!r} is outside the incident namespace "
                    f"{self.incident_namespace!r}"
                ),
            ), None

        try:
            parsed = tool.args_model.model_validate(raw_args)
        except ValidationError as exc:
            return GuardDecision(
                allowed=False,
                code=GuardCode.INVALID_ARGUMENTS,
                detail=str(exc),
            ), None

        return GuardDecision(allowed=True), parsed


class RunBudget:
    def __init__(
        self,
        *,
        max_steps: int,
        max_tool_calls: int,
        max_input_tokens: int,
        max_output_tokens: int,
        wall_clock_seconds: int,
        clock=time.monotonic,
    ) -> None:
        self.max_steps = max_steps
        self.max_tool_calls = max_tool_calls
        self.max_input_tokens = max_input_tokens
        self.max_output_tokens = max_output_tokens
        self.wall_clock_seconds = wall_clock_seconds
        self._clock = clock
        self._started = clock()
        self.usage = BudgetUsage()

    def _elapsed_ms(self) -> int:
        return int((self._clock() - self._started) * 1000)

    def step_allowed(self) -> bool:
        return self.usage.steps < self.max_steps and self.exhausted_reason() is None

    def note_step(self) -> None:
        self.usage.steps += 1
        self.usage.wall_clock_ms = self._elapsed_ms()

    def tool_call_allowed(self) -> bool:
        return self.usage.tool_calls < self.max_tool_calls and self.exhausted_reason() is None

    def note_tool_call(self) -> None:
        self.usage.tool_calls += 1
        self.usage.wall_clock_ms = self._elapsed_ms()

    def note_llm_call(self, input_tokens: int = 0, output_tokens: int = 0) -> None:
        self.usage.llm_calls += 1
        self.usage.input_tokens += input_tokens
        self.usage.output_tokens += output_tokens
        self.usage.wall_clock_ms = self._elapsed_ms()

    def exhausted_reason(self) -> str | None:
        """Hard stops only. Step/tool-count limits are handled by the loop so it
        can still ask the model for a final answer after the last tool call."""
        if self._elapsed_ms() > self.wall_clock_seconds * 1000:
            return "WALL_CLOCK_EXHAUSTED"
        if self.usage.input_tokens > self.max_input_tokens:
            return "INPUT_TOKEN_BUDGET_EXHAUSTED"
        if self.usage.output_tokens > self.max_output_tokens:
            return "OUTPUT_TOKEN_BUDGET_EXHAUSTED"
        return None

    def snapshot(self) -> BudgetUsage:
        self.usage.wall_clock_ms = self._elapsed_ms()
        return self.usage.model_copy(deep=True)


class RepeatedCallGuard:
    def __init__(self) -> None:
        self._seen: set[tuple[str, str, str]] = set()

    @staticmethod
    def _key(agent: str, tool: str, args: dict[str, Any]) -> tuple[str, str, str]:
        return agent, tool, json.dumps(args, sort_keys=True, ensure_ascii=False)

    def is_duplicate(self, agent: str, tool: str, args: dict[str, Any]) -> bool:
        return self._key(agent, tool, args) in self._seen

    def remember(self, agent: str, tool: str, args: dict[str, Any]) -> None:
        self._seen.add(self._key(agent, tool, args))


@dataclass
class ToolExecution:
    record: ToolCallRecord
    result: ToolResult | None = None
    evidence: Evidence | None = None


_TRANSIENT_CODES = frozenset({"TIMEOUT", "CONNECTION_RESET", "UNAVAILABLE"})


class ToolExecutor:
    def __init__(
        self,
        backend: DiagnosticBackend,
        registry: ToolRegistry,
        guard: ToolGuard,
        budget: RunBudget,
        repeated: RepeatedCallGuard,
        *,
        retry_transient: int = 1,
        artifacts: ArtifactStore | None = None,
        run_id: str = "run",
    ) -> None:
        self.backend = backend
        self.registry = registry
        self.guard = guard
        self.budget = budget
        self.repeated = repeated
        self.retry_transient = retry_transient
        self.artifacts = artifacts
        self.run_id = run_id
        self._evidence_seq = 0

    def _next_evidence_id(self, agent: str) -> str:
        self._evidence_seq += 1
        return f"ev-{agent}-{self._evidence_seq:03d}"

    async def execute(
        self, agent: str, tool_name: str, raw_args: dict[str, Any]
    ) -> ToolExecution:
        decision, parsed = self.guard.check(agent, tool_name, raw_args)
        if not decision.allowed:
            return ToolExecution(
                record=ToolCallRecord(
                    agent=agent,
                    tool=tool_name,
                    arguments=raw_args,
                    status=(
                        ToolStatus.FORBIDDEN
                        if decision.code
                        in {
                            GuardCode.NOT_ALLOWED,
                            GuardCode.UNKNOWN_TOOL,
                            GuardCode.WRITE_TOOL,
                            GuardCode.NAMESPACE_ESCAPE,
                        }
                        else ToolStatus.INVALID_ARGUMENTS
                    ),
                    executed=False,
                    error_code=decision.code.value,
                    error_message=decision.detail,
                )
            )

        if self.repeated.is_duplicate(agent, tool_name, raw_args):
            return ToolExecution(
                record=ToolCallRecord(
                    agent=agent,
                    tool=tool_name,
                    arguments=raw_args,
                    status=ToolStatus.DUPLICATE_CALL,
                    executed=False,
                    error_code=GuardCode.DUPLICATE_CALL.value,
                    error_message="identical call already executed; change arguments or move on",
                )
            )

        if not self.budget.tool_call_allowed():
            return ToolExecution(
                record=ToolCallRecord(
                    agent=agent,
                    tool=tool_name,
                    arguments=raw_args,
                    status=ToolStatus.ERROR,
                    executed=False,
                    error_code="BUDGET_EXHAUSTED",
                    error_message="tool-call budget exhausted",
                )
            )

        tool = self.registry.get(tool_name)
        assert tool is not None and parsed is not None
        self.repeated.remember(agent, tool_name, raw_args)
        self.budget.note_tool_call()

        result, retries = await self._run_with_timeout(tool, parsed)
        if not result.ok and retries < self.retry_transient and result.error_code in _TRANSIENT_CODES:
            result, retries = await self._run_with_timeout(tool, parsed, retries + 1)

        if self.artifacts is not None and result.ok and result.data is not None:
            ref = self.artifacts.maybe_store(
                self.run_id, f"{agent}-{tool_name}", result.data
            )
            if ref is not None:
                result = result.model_copy(
                    update={
                        "artifact_ref": str(ref.path),
                        "artifact_sha256": ref.sha256,
                    }
                )

        record = ToolCallRecord(
            agent=agent,
            tool=tool_name,
            arguments=raw_args,
            status=result.status,
            executed=True,
            error_code=result.error_code,
            error_message=result.error_message,
            retry_count=retries,
        )

        evidence = None
        if result.status in (ToolStatus.SUCCESS, ToolStatus.NO_DATA):
            evidence = self._to_evidence(agent, tool, result, record)

        return ToolExecution(record=record, result=result, evidence=evidence)

    async def _run_with_timeout(
        self, tool: DiagnosticTool, args: ToolArgs, retries: int = 0
    ) -> tuple[ToolResult, int]:
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(tool.run, self.backend, args),
                timeout=tool.timeout_seconds,
            )
            return result, retries
        except TimeoutError:
            return (
                ToolResult(
                    status=ToolStatus.TIMEOUT,
                    summary=f"{tool.name} timed out after {tool.timeout_seconds}s",
                    source=self.backend.source,
                    timestamp=self.backend.timestamp,
                    error_code="TIMEOUT",
                    error_message="tool exceeded its timeout",
                ),
                retries,
            )
        except Exception as exc:  # defensive: tools should return errors, not raise
            return (
                ToolResult(
                    status=ToolStatus.ERROR,
                    summary=f"{tool.name} raised {type(exc).__name__}: {exc}",
                    source=self.backend.source,
                    timestamp=self.backend.timestamp,
                    error_code="TOOL_EXCEPTION",
                    error_message=str(exc),
                ),
                retries,
            )

    def _to_evidence(
        self,
        agent: str,
        tool: DiagnosticTool,
        result: ToolResult,
        record: ToolCallRecord,
    ) -> Evidence:
        eid = self._next_evidence_id(agent)
        record.evidence_ids.append(eid)
        return Evidence(
            id=eid,
            kind=tool.evidence_kind,
            source=result.source,
            resource=result.resource
            or ResourceRef(kind="Unknown", namespace=None, name=result.source),
            timestamp=result.timestamp,
            trust_level=result.trust_level
            if result.status == ToolStatus.SUCCESS
            else TrustLevel.DERIVED,
            summary=result.summary,
            contradicts=list(result.contradicts),
            artifact_ref=result.artifact_ref,
            payload_digest=result.artifact_sha256,
        )
