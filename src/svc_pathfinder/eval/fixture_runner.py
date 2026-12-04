"""Run the six deterministic Fixture V2 cases through the normal AgentLoop.

Fixtures use ``ScriptedLLM`` through ``LLMClient.complete()``; they never build a
report directly. Faults are injected at the tool/backend seam so the runtime
actually sees TIMEOUT/ERROR or ``Evidence.contradicts``.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import svc_pathfinder
from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.eval.fixture_grader import FIXTURE_SPECS, grade_fixture
from svc_pathfinder.orchestrator.coordinator import CoordinatorRun
from svc_pathfinder.orchestrator.report import build_report
from svc_pathfinder.orchestrator.verifier import verify
from svc_pathfinder.runtime.loop import AgentLoop, LLMResponse, LLMToolCall, ScriptedLLM
from svc_pathfinder.runtime.memory import SessionMemory
from svc_pathfinder.runtime.profiles import get_profile
from svc_pathfinder.runtime.schema import (
    HandoffPacket,
    Provenance,
    ResourceRef,
    RootCauseCategory,
    RouteDecision,
    SpecialistTask,
    ToolStatus,
)
from svc_pathfinder.specialists.single_agent import SingleAgent
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.contracts import ToolResult
from svc_pathfinder.tools.registry import ToolRegistry, build_registry

FIXTURES_ROOT = Path(svc_pathfinder.__file__).parent / "fixtures"

FIXTURE_DIRS: dict[str, Path] = {
    "netpol_deny": FIXTURES_ROOT / "netpol_deny",
    "backend_not_ready": FIXTURES_ROOT / "v2" / "backend_not_ready",
    "evidence_missing": FIXTURES_ROOT / "v2" / "healthy",
    "evidence_conflict": FIXTURES_ROOT / "degraded_evidence" / "conflict",
    "tool_failure": FIXTURES_ROOT / "v2" / "dns_failure",
    "no_fault": FIXTURES_ROOT / "v2" / "healthy",
}


class _WrapperTool:
    """Fixture-only tool wrapper; the production registry is unchanged."""

    def __init__(
        self,
        inner,
        *,
        fail: bool = False,
        contradicts: tuple[RootCauseCategory, ...] = (),
    ) -> None:
        self.inner = inner
        self.name = inner.name
        self.description = inner.description
        self.args_model = inner.args_model
        self.evidence_kind = inner.evidence_kind
        self.timeout_seconds = inner.timeout_seconds
        self.read_only = inner.read_only
        self.fail = fail
        self.contradicts = contradicts

    def run(self, backend, args):
        if self.fail:
            return ToolResult(
                status=ToolStatus.TIMEOUT,
                summary=f"{self.name} timed out (fixture-injected)",
                source=backend.source,
                timestamp=backend.timestamp,
                error_code="TIMEOUT",
                error_message="fixture-injected timeout",
            )
        result = self.inner.run(backend, args)
        if self.contradicts:
            result = result.model_copy(update={"contradicts": list(self.contradicts)})
        return result


def build_fixture_registry(fixture_id: str) -> ToolRegistry:
    tools = build_registry("professional").tools()
    fail_names: set[str] = set()
    contradict_names: set[str] = set()
    if fixture_id in {"evidence_missing", "tool_failure"}:
        fail_names = {"net_get_dns_config", "wl_get_logs", "net_get_dns_logs"}
    if fixture_id == "evidence_conflict":
        contradict_names = {"svc_list_endpoints"}
    wrapped = []
    for tool in tools:
        if tool.name in fail_names:
            wrapped.append(_WrapperTool(tool, fail=True))
        elif tool.name in contradict_names:
            wrapped.append(
                _WrapperTool(
                    tool,
                    contradicts=(RootCauseCategory.ENDPOINTS_NOT_READY,),
                )
            )
        else:
            wrapped.append(tool)
    return ToolRegistry(wrapped)


def _call(tool_name: str, **arguments: Any) -> LLMToolCall:
    return LLMToolCall(id=f"call-{tool_name}", name=tool_name, arguments=arguments)


def _tools(*calls: LLMToolCall) -> LLMResponse:
    return LLMResponse(tool_calls=list(calls))


def _final(
    *,
    findings: list[dict[str, Any]] | None = None,
    open_questions: list[str] | None = None,
    contradictions: list[str] | None = None,
) -> LLMResponse:
    return LLMResponse(
        content=json.dumps(
            {
                "status": "SUCCESS",
                "findings": findings or [],
                "open_questions": open_questions or [],
                "contradictions": contradictions or [],
            }
        )
    )


def _finding(
    category: str,
    evidence_ids: list[str],
    explanation: str,
    confidence: float = 0.9,
) -> dict[str, Any]:
    return {
        "hypothesis": category,
        "confidence": confidence,
        "explanation": explanation,
        "evidence_ids": evidence_ids,
    }


RESPONSES: dict[str, list[LLMResponse]] = {
    "netpol_deny": [
        _tools(
            _call("svc_get_service", namespace="shop", name="payments"),
            _call("svc_list_endpoints", namespace="shop", service="payments"),
            _call(
                "net_evaluate_policy",
                namespace="shop",
                backend_pod="payments-1",
                source_pod="checkout-1",
                port=8080,
            ),
            _call(
                "net_check_tcp",
                namespace="shop",
                from_pod="checkout-1",
                host="payments",
                port=8080,
            ),
        ),
        _final(
            findings=[
                _finding(
                    "NETWORK_POLICY_DENY",
                    ["ev-single_agent-003", "ev-single_agent-004"],
                    "NetworkPolicy deny-payments selects app=payments and denies checkout-1.",
                )
            ]
        ),
    ],
    "backend_not_ready": [
        _tools(
            _call("svc_get_service", namespace="shop", name="payments"),
            _call("svc_list_endpoints", namespace="shop", service="payments"),
            _call("wl_get_pod", namespace="shop", name="payments-1"),
            _call("wl_check_readiness", namespace="shop", name="payments-1"),
        ),
        _final(
            findings=[
                _finding(
                    "ENDPOINTS_NOT_READY",
                    ["ev-single_agent-002", "ev-single_agent-003"],
                    "payments-1 is Ready=False and has no ready endpoints.",
                )
            ]
        ),
    ],
    "evidence_missing": [
        _tools(
            _call("svc_get_service", namespace="shop", name="payments"),
            _call("svc_list_endpoints", namespace="shop", service="payments"),
            _call("wl_get_pod", namespace="shop", name="payments-1"),
            _call("net_get_dns_config", namespace="shop", name="payments-1"),
            _call("wl_get_logs", namespace="shop", pod="payments-1"),
        ),
        _final(
            open_questions=[
                "DNS configuration and Pod logs timed out; the DNS check is unresolved."
            ]
        ),
    ],
    "evidence_conflict": [
        _tools(
            _call("svc_get_service", namespace="shop", name="payments"),
            _call("svc_list_endpoints", namespace="shop", service="payments"),
            _call("wl_get_pod", namespace="shop", name="payments-1"),
        ),
        _final(
            findings=[
                _finding(
                    "ENDPOINTS_NOT_READY",
                    ["ev-single_agent-002", "ev-single_agent-003"],
                    "Endpoints list payments-1 ready, but the Pod reports Ready=False.",
                )
            ],
            open_questions=["Resolve the endpoint/Pod readiness contradiction."],
        ),
    ],
    "tool_failure": [
        _tools(
            _call("svc_get_service", namespace="shop", name="payments"),
            _call("svc_list_endpoints", namespace="shop", service="payments"),
            _call(
                "net_assess_dns",
                namespace="shop",
                workload="payments-1",
                host="payments",
                port=8080,
                from_pod="checkout-1",
            ),
            _call("net_get_dns_config", namespace="shop", name="payments-1"),
            _call("wl_get_logs", namespace="shop", pod="payments-1"),
        ),
        _final(
            findings=[
                _finding(
                    "DNS_RESOLUTION_FAILURE",
                    ["ev-single_agent-003"],
                    "DNS assessment is DNS_MISCONFIGURED; dnsConfig overrides cluster DNS and TCP fails.",
                    confidence=0.7,
                )
            ],
            open_questions=["Pod DNS config and logs timed out; one check is missing."],
        ),
    ],
    "no_fault": [
        _tools(
            _call("svc_get_service", namespace="shop", name="payments"),
            _call("svc_list_endpoints", namespace="shop", service="payments"),
            _call("wl_get_pod", namespace="shop", name="payments-1"),
            _call(
                "net_check_tcp",
                namespace="shop",
                from_pod="checkout-1",
                host="payments",
                port=8080,
            ),
            _call("net_get_network_policies", namespace="shop"),
        ),
        _final(open_questions=["All Service, backend, DNS, and policy checks are clean."]),
    ],
}


def _task(fixture_id: str) -> SpecialistTask:
    symptom = "checkout cannot reach payments"
    return SpecialistTask(
        incident_id=f"fixture/{fixture_id}",
        namespace="shop",
        symptom=symptom,
        source=ResourceRef(kind="Pod", namespace="shop", name="checkout-1"),
        target=ResourceRef(kind="Service", namespace="shop", name="payments"),
        target_port=8080,
        handoff=HandoffPacket(
            objective=symptom,
            context_digest=f"objective: {symptom}; target: shop/payments",
            token_estimate=8,
        ),
    )


async def run_fixture(fixture_id: str) -> CoordinatorRun:
    backend = FixtureBackend(FIXTURE_DIRS[fixture_id])
    llm = ScriptedLLM(RESPONSES[fixture_id])
    session = SessionMemory()
    loop = AgentLoop(
        llm=llm,
        backend=backend,
        registry=build_fixture_registry(fixture_id),
        config=RuntimeConfig(),
        session=session,
        profile=get_profile("enhanced_single"),
    )
    result = await SingleAgent(loop).run(_task(fixture_id))
    verdict = verify([result])
    report = build_report(
        task=_task(fixture_id),
        results=[result],
        verdict=verdict,
        provenance=Provenance(
            case_id=f"fixture/{fixture_id}",
            run_id=f"fixture-{fixture_id}",
            tool_backend="fixture",
            model_id="scripted",
        ),
    )
    return CoordinatorRun(
        report=report,
        results=[result],
        verdict=verdict,
        route=RouteDecision(route="direct", reason=f"fixture {fixture_id}"),
        session=session,
    )


def write_fixture_run(run_dir: Path, run: CoordinatorRun, grade: dict[str, Any]) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "report.json").write_text(run.report.model_dump_json(indent=2))
    (run_dir / "grade.json").write_text(json.dumps(grade, indent=2, ensure_ascii=False))
    with (run_dir / "trace.jsonl").open("w") as handle:
        for event in run.session.events:
            handle.write(event.model_dump_json() + "\n")
    with (run_dir / "observations.jsonl").open("w") as handle:
        for result in run.results:
            for observation in result.observations:
                handle.write(observation.model_dump_json() + "\n")


async def run_all_fixtures(out_dir: str | Path) -> dict[str, Any]:
    output = Path(out_dir)
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for fixture_id, spec in FIXTURE_SPECS.items():
        run = await run_fixture(fixture_id)
        grade = grade_fixture(run, spec, run_id=f"fixture-{fixture_id}")
        write_fixture_run(output / fixture_id, run, grade)
        rows.append(grade)
    summary = {
        "fixtures": rows,
        "passed": sum(1 for row in rows if row["passed"]),
        "total": len(rows),
    }
    (output / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary


if __name__ == "__main__":
    import sys

    target = sys.argv[1] if len(sys.argv) > 1 else "eval/replay/fixtures-v2"
    print(json.dumps(asyncio.run(run_all_fixtures(target)), ensure_ascii=False, indent=2))
