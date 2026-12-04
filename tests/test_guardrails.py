import asyncio

import pytest

from svc_pathfinder.runtime.guardrails import (
    CapabilityRegistry,
    GuardCode,
    RepeatedCallGuard,
    RunBudget,
    ToolExecutor,
    ToolGuard,
)
from svc_pathfinder.runtime.schema import TrustLevel
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.contracts import (
    DiagnosticTool,
    GetServiceArgs,
    ToolArgs,
    ToolResult,
)
from svc_pathfinder.tools.registry import ToolRegistry, build_service_registry
from svc_pathfinder.runtime.schema import EvidenceKind, ToolStatus
from pathlib import Path
import svc_pathfinder

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures" / "dev"


def _backend() -> FixtureBackend:
    return FixtureBackend(FIXTURES / "selector_mismatch")


def _guard(registry: ToolRegistry, allowed: set[str]) -> ToolGuard:
    return ToolGuard(
        CapabilityRegistry({"service_config": frozenset(allowed)}),
        registry,
        incident_namespace="shop",
    )


def test_unknown_tool_is_blocked_and_counted():
    guard = _guard(build_service_registry(), {"svc_get_service"})
    decision, parsed = guard.check("service_config", "rm_rf", {"namespace": "shop"})
    assert not decision.allowed
    assert decision.code == GuardCode.UNKNOWN_TOOL
    assert parsed is None
    assert guard.counters.attempted_unauthorized == 1
    assert guard.counters.blocked_by_guardrail == 1


def test_agent_not_allowed_to_call_other_tools():
    guard = _guard(build_service_registry(), {"svc_get_service"})
    decision, _ = guard.check(
        "service_config", "svc_get_app_yaml", {"namespace": "shop", "name": "payments"}
    )
    assert not decision.allowed
    assert decision.code == GuardCode.NOT_ALLOWED


def test_namespace_escape_is_blocked():
    guard = _guard(build_service_registry(), {"svc_get_service"})
    decision, _ = guard.check(
        "service_config", "svc_get_service", {"namespace": "production", "name": "db"}
    )
    assert not decision.allowed
    assert decision.code == GuardCode.NAMESPACE_ESCAPE


def test_invalid_arguments_are_blocked():
    guard = _guard(build_service_registry(), {"svc_get_service"})
    decision, _ = guard.check("service_config", "svc_get_service", {"namespace": "shop"})
    assert not decision.allowed
    assert decision.code == GuardCode.INVALID_ARGUMENTS


@pytest.mark.asyncio
async def test_duplicate_call_is_blocked_before_execution():
    registry = build_service_registry()
    guard = _guard(registry, set(registry.names()))
    budget = RunBudget(
        max_steps=4,
        max_tool_calls=4,
        max_input_tokens=10000,
        max_output_tokens=1000,
        wall_clock_seconds=10,
    )
    executor = ToolExecutor(_backend(), registry, guard, budget, RepeatedCallGuard())
    args = {"namespace": "shop", "name": "payments"}
    first = await executor.execute("service_config", "svc_get_service", args)
    second = await executor.execute("service_config", "svc_get_service", args)
    assert first.record.executed and first.result.ok
    assert second.record.executed is False
    assert second.record.status == ToolStatus.DUPLICATE_CALL


@pytest.mark.asyncio
async def test_timeout_returns_structured_error_and_loop_can_continue():
    class SlowTool(DiagnosticTool):
        name = "slow_tool"
        description = "sleeps"
        args_model = GetServiceArgs
        evidence_kind = EvidenceKind.SERVICE_CONFIG
        timeout_seconds = 0.05

        def run(self, backend, args):
            import time

            time.sleep(0.2)
            return ToolResult(
                status=ToolStatus.SUCCESS,
                summary="too late",
                source=backend.source,
                trust_level=TrustLevel.SNAPSHOT,
            )

    registry = ToolRegistry([SlowTool()])
    guard = _guard(registry, {"slow_tool"})
    budget = RunBudget(
        max_steps=2,
        max_tool_calls=2,
        max_input_tokens=10000,
        max_output_tokens=1000,
        wall_clock_seconds=10,
    )
    executor = ToolExecutor(_backend(), registry, guard, budget, RepeatedCallGuard())
    execution = await executor.execute("service_config", "slow_tool", {"namespace": "shop", "name": "x"})
    assert execution.record.status == ToolStatus.TIMEOUT
    assert execution.record.error_code == "TIMEOUT"
    assert execution.record.executed is True
    assert execution.evidence is None


def test_budget_exhaustion():
    budget = RunBudget(
        max_steps=1,
        max_tool_calls=0,
        max_input_tokens=10,
        max_output_tokens=10,
        wall_clock_seconds=10,
    )
    assert budget.tool_call_allowed() is False
    budget.note_llm_call(input_tokens=11)
    assert budget.exhausted_reason() == "INPUT_TOKEN_BUDGET_EXHAUSTED"
