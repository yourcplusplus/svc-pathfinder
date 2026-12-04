"""A specialist may only claim the root-cause categories it owns.

A finding outside a specialist's categories is kept as an open question, so a
cross-check from another agent can never outrank the agent that owns the cause.
"""

import json

import pytest

from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.orchestrator.coordinator import Coordinator
from svc_pathfinder.runtime.loop import AgentLoop, LLMResponse, LLMToolCall, ScriptedLLM
from svc_pathfinder.runtime.memory import SessionMemory
from svc_pathfinder.runtime.profiles import get_profile
from svc_pathfinder.runtime.schema import RootCauseCategory
from svc_pathfinder.specialists.backend_workload import SPEC as BACKEND
from svc_pathfinder.specialists.backend_workload import BackendWorkloadAgent
from svc_pathfinder.specialists.dns_network import SPEC as DNS
from svc_pathfinder.specialists.service_config import SPEC as SERVICE
from svc_pathfinder.specialists.single_agent import SPEC as SINGLE
from svc_pathfinder.specialists.single_agent import SingleAgent
from svc_pathfinder.specialists.vanilla_agent import SPEC as VANILLA
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.registry import build_registry
from tests.test_orchestrator import FIXTURES, provenance, task


SELECTOR = FIXTURES / "dev" / "selector_mismatch"


def _final(*findings: dict) -> LLMResponse:
    return LLMResponse(
        content=json.dumps(
            {"status": "SUCCESS", "findings": list(findings), "open_questions": [], "contradictions": []}
        )
    )


def _finding(hypothesis: str, ids: list[str], confidence: float) -> dict:
    return {
        "hypothesis": hypothesis,
        "confidence": confidence,
        "explanation": f"{hypothesis} supported by {', '.join(ids)}",
        "evidence_ids": ids,
    }


def _call(tool: str, **arguments) -> LLMResponse:
    return LLMResponse(tool_calls=[LLMToolCall(id=f"t-{tool}", name=tool, arguments=arguments)])


def test_each_category_has_exactly_one_owner_and_baselines_are_unrestricted():
    assert BACKEND.allowed_categories == {
        RootCauseCategory.ENDPOINTS_NOT_READY,
        RootCauseCategory.UNKNOWN,
    }
    assert DNS.allowed_categories == {
        RootCauseCategory.DNS_RESOLUTION_FAILURE,
        RootCauseCategory.NETWORK_POLICY_DENY,
        RootCauseCategory.UNKNOWN,
    }
    assert SERVICE.allowed_categories == {
        RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
        RootCauseCategory.SERVICE_PORT_MISMATCH,
        RootCauseCategory.SERVICE_PROTOCOL_MISMATCH,
        RootCauseCategory.ENDPOINTS_NOT_READY,
        RootCauseCategory.CLIENT_ADDRESS_MISCONFIG,
        RootCauseCategory.UNKNOWN,
    }
    assert SINGLE.allowed_categories is None
    assert VANILLA.allowed_categories is None

    owners: dict[RootCauseCategory, list[str]] = {}
    for spec in (SERVICE, BACKEND, DNS):
        for category in spec.allowed_categories:
            owners.setdefault(category, []).append(spec.name)
    # UNKNOWN and ENDPOINTS_NOT_READY may be reported by more than one scope;
    # every concrete configuration cause has a single owner.
    shared = {RootCauseCategory.UNKNOWN, RootCauseCategory.ENDPOINTS_NOT_READY}
    assert all(
        len(names) == 1 for category, names in owners.items() if category not in shared
    ), owners


@pytest.mark.asyncio
async def test_backend_port_cross_check_cannot_outrank_the_service_agent():
    llm = ScriptedLLM(
        [
            _call("svc_get_service", namespace="shop", name="payments"),
            _final(_finding("SERVICE_SELECTOR_MISMATCH", ["ev-service_config-001"], 0.8)),
            _call("wl_list_pods", namespace="shop"),
            # Higher confidence and equal priority: without ownership this wins.
            _final(_finding("SERVICE_PORT_MISMATCH", ["ev-backend_workload-001"], 0.95)),
        ]
    )
    run = await Coordinator(
        llm=llm,
        backend=FixtureBackend(SELECTOR),
        registry=build_registry(),
        config=RuntimeConfig(),
    ).run(task(), provenance())

    assert run.report.root_cause.category == RootCauseCategory.SERVICE_SELECTOR_MISMATCH
    backend = next(result for result in run.results if result.agent == "backend_workload")
    assert backend.findings == []
    assert backend.status.value == "SUCCESS"  # a note is not a partial result
    assert backend.open_questions[0].startswith(
        "out-of-scope hypothesis SERVICE_PORT_MISMATCH (confidence 0.95)"
    )
    assert "ev-backend_workload-001" in backend.open_questions[0]
    demoted = [event for event in run.session.events if event.type == "demoted_finding"]
    assert [(event.agent, event.payload["hypothesis"]) for event in demoted] == [
        ("backend_workload", "SERVICE_PORT_MISMATCH")
    ]
    # The observation is not lost: it reaches the report and the next handoff.
    assert any(q.startswith("out-of-scope hypothesis") for q in run.report.unresolved_questions)
    handoffs = [event for event in run.session.events if event.type == "handoff"]
    assert handoffs[-1].payload["open_questions"] >= 1


@pytest.mark.asyncio
async def test_in_scope_findings_and_unrestricted_agents_are_untouched():
    llm = ScriptedLLM(
        [
            _call("wl_get_pod", namespace="shop", name="payments-1"),
            _final(_finding("ENDPOINTS_NOT_READY", ["ev-backend_workload-001"], 0.9)),
        ]
    )
    backend = FixtureBackend(SELECTOR)
    loop = AgentLoop(
        llm=llm,
        backend=backend,
        registry=build_registry(),
        config=RuntimeConfig(),
        session=SessionMemory(),
        profile=get_profile("full_multi"),
    )
    result = await BackendWorkloadAgent(loop).run(task())
    assert [finding.hypothesis for finding in result.findings] == [
        RootCauseCategory.ENDPOINTS_NOT_READY
    ]

    single = ScriptedLLM(
        [
            _call("svc_get_service", namespace="shop", name="payments"),
            _final(_finding("NETWORK_POLICY_DENY", ["ev-single_agent-001"], 0.9)),
        ]
    )
    session = SessionMemory()
    result = await SingleAgent(
        AgentLoop(
            llm=single,
            backend=backend,
            registry=build_registry("professional"),
            config=RuntimeConfig(),
            session=session,
            profile=get_profile("enhanced_single"),
        )
    ).run(task())
    assert [finding.hypothesis for finding in result.findings] == [
        RootCauseCategory.NETWORK_POLICY_DENY
    ]
    assert not any(event.type == "demoted_finding" for event in session.events)
