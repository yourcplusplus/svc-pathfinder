"""Coordinator: triage, route, run specialists, aggregate, verify, report."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.orchestrator.report import build_report
from svc_pathfinder.orchestrator.verifier import Verdict, rank_finding, verify
from svc_pathfinder.runtime.guardrails import RunBudget
from svc_pathfinder.runtime.loop import AgentLoop, LLMClient
from svc_pathfinder.runtime.memory import HandoffBuilder, SessionMemory
from svc_pathfinder.runtime.profiles import Profile
from svc_pathfinder.runtime.schema import (
    BudgetUsage,
    DiagnosisReport,
    EvidenceKind,
    Provenance,
    RouteDecision,
    SpecialistResult,
    SpecialistTask,
)
from svc_pathfinder.specialists.backend_workload import SPEC as BACKEND_SPEC
from svc_pathfinder.specialists.backend_workload import BackendWorkloadAgent
from svc_pathfinder.specialists.dns_network import SPEC as DNS_SPEC
from svc_pathfinder.specialists.dns_network import DnsNetworkAgent
from svc_pathfinder.specialists.service_config import SPEC as SERVICE_SPEC
from svc_pathfinder.specialists.service_config import ServiceConfigAgent
from svc_pathfinder.tools.contracts import DiagnosticBackend
from svc_pathfinder.tools.registry import ToolRegistry

_DNS_KEYWORDS = ("dns", "resolve", "resolution", "lookup", "name not known", "nxdomain")
_AGENTS = {
    "service_config": (SERVICE_SPEC, ServiceConfigAgent),
    "backend_workload": (BACKEND_SPEC, BackendWorkloadAgent),
    "dns_network": (DNS_SPEC, DnsNetworkAgent),
}


@dataclass
class CoordinatorRun:
    report: DiagnosisReport
    results: list[SpecialistResult]
    verdict: Verdict
    route: RouteDecision
    session: SessionMemory
    task_budget_used: BudgetUsage | None = None


class Coordinator:
    def __init__(
        self,
        *,
        llm: LLMClient | None = None,
        llm_factory: Callable[[str], LLMClient] | None = None,
        backend: DiagnosticBackend,
        registry: ToolRegistry,
        config: RuntimeConfig | None = None,
        parallel: bool = False,
        extra_supporting_kinds: set[EvidenceKind] | None = None,
        profile: Profile | None = None,
        task_budget: RunBudget | None = None,
    ) -> None:
        if llm is None and llm_factory is None:
            raise ValueError("Coordinator needs llm or llm_factory")
        self.llm = llm
        self.llm_factory = llm_factory
        self.backend = backend
        self.registry = registry
        self.config = config or RuntimeConfig()
        self.parallel = parallel
        self.extra_supporting_kinds = extra_supporting_kinds
        self.profile = profile
        self.task_budget = task_budget
        self.session = SessionMemory()

    def route(self, task: SpecialistTask) -> RouteDecision:
        symptom = task.symptom.lower()
        if any(k in symptom for k in _DNS_KEYWORDS):
            specialists = ["dns_network", "service_config"]
            reason = "symptom mentions name resolution, so DNS is checked first"
        else:
            specialists = ["service_config", "backend_workload"]
            reason = "routing faults usually start at the Service selector/port, then backend readiness"
        return RouteDecision(
            route="specialists",
            specialists=specialists,
            reason=reason,
            plan=[
                "read Service selector/ports/endpoints and compare with backend labels",
                "check backend Pod readiness, events, and logs",
                "check DNS resolution and NetworkPolicy only if the first two are clean",
            ],
        )

    def _loop_for(self, agent: str, task_budget: RunBudget | None = None) -> AgentLoop:
        llm = self.llm if self.llm is not None else self.llm_factory(agent)
        return AgentLoop(
            llm=llm,
            backend=self.backend,
            registry=self.registry,
            config=self.config,
            session=self.session,
            profile=self.profile,
            shared_budget=task_budget,
        )

    async def run(self, task: SpecialistTask, provenance: Provenance) -> CoordinatorRun:
        route = self.route(task)
        results: list[SpecialistResult] = []
        current_task = task
        task_budget = self.task_budget or RunBudget(
            max_steps=10**9,
            max_tool_calls=(
                self.profile.max_tool_calls if self.profile else 18
            ),
            max_input_tokens=(
                self.profile.max_total_input_tokens
                if self.profile
                else self.config.max_total_input_tokens
            ),
            max_output_tokens=(
                self.profile.max_total_output_tokens
                if self.profile
                else self.config.max_total_output_tokens
            ),
            wall_clock_seconds=self.config.wall_clock_seconds,
        )

        for agent_name in route.specialists:
            _spec, agent_cls = _AGENTS[agent_name]
            agent = agent_cls(self._loop_for(agent_name, task_budget))
            results.append(await agent.run(current_task))
            current_task = self._task_with_handoff(
                task, results, remaining_tool_calls=self._remaining_calls(task_budget)
            )
            if self.config.max_steps <= 0:
                break

        top = self._top_finding(results)
        ran = {r.agent for r in results}
        if self._needs_dns(top) and "dns_network" not in ran:
            _spec, agent_cls = _AGENTS["dns_network"]
            results.append(
                await agent_cls(
                    self._loop_for("dns_network", task_budget)
                ).run(current_task)
            )

        verdict = verify(results)
        report = build_report(
            task=task,
            results=results,
            verdict=verdict,
            provenance=provenance,
            supporting_kinds=self.extra_supporting_kinds,
        )
        self.session.append(
            "report",
            "coordinator",
            {"status": report.status.value, "root_cause": (
                report.root_cause.category.value if report.root_cause else None
            )},
        )
        return CoordinatorRun(
            report=report,
            results=results,
            verdict=verdict,
            route=route,
            session=self.session,
            task_budget_used=task_budget.snapshot(),
        )

    @staticmethod
    def _top_finding(results: list[SpecialistResult]):
        findings = [f for r in results for f in r.findings]
        return max(findings, key=rank_finding) if findings else None

    @staticmethod
    def _needs_dns(top) -> bool:
        if top is None:
            return True
        if top.confidence < 0.8:
            return True
        return top.hypothesis.value in {"ENDPOINTS_NOT_READY", "UNKNOWN"}

    @staticmethod
    def _remaining_calls(task_budget: RunBudget) -> int:
        return max(0, task_budget.max_tool_calls - task_budget.usage.tool_calls)

    def _task_with_handoff(
        self,
        base: SpecialistTask,
        results: list[SpecialistResult],
        remaining_tool_calls: int | None = None,
    ) -> SpecialistTask:
        handoff = HandoffBuilder.from_results(
            objective=base.symptom,
            results=results,
            target_port=base.target_port,
        )
        if remaining_tool_calls is not None:
            # The receiver shares one tool-call pool with everyone before it; say
            # how much is left so it can pace itself. This is still a text relay.
            digest = (
                f"{handoff.context_digest}\n"
                f"remaining_tool_calls: {remaining_tool_calls} "
                "(one shared pool for all specialists)"
            )
            handoff = handoff.model_copy(
                update={
                    "remaining_tool_calls": remaining_tool_calls,
                    "context_digest": digest,
                    "token_estimate": max(1, len(digest) // 4),
                }
            )
        self.session.append(
            "handoff",
            "coordinator",
            {
                "confirmed_facts": len(handoff.confirmed_facts),
                "open_questions": len(handoff.open_questions),
                "contradictions": len(handoff.contradictions),
                "evidence_ids": handoff.evidence_ids,
                "objective_present": bool(handoff.objective.strip()),
                "context_digest_present": bool(handoff.context_digest.strip()),
                "remaining_tool_calls": remaining_tool_calls,
            },
            evidence_ids=handoff.evidence_ids,
        )
        return base.model_copy(update={"handoff": handoff})
