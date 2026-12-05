"""The handoff tells the next specialist how many shared tool calls remain.

The pool is task-wide (18 for every profile); the specialist prompts describe it
that way instead of promising each agent a private cap.
"""

import json

import pytest

from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.orchestrator.coordinator import Coordinator
from svc_pathfinder.runtime.loop import LLMResponse, LLMToolCall, ScriptedLLM
from svc_pathfinder.runtime.profiles import get_profile
from svc_pathfinder.specialists.backend_workload import SYSTEM_PROMPT as BACKEND_PROMPT
from svc_pathfinder.specialists.dns_network import SYSTEM_PROMPT as DNS_PROMPT
from svc_pathfinder.specialists.service_config import SYSTEM_PROMPT as SERVICE_PROMPT
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.registry import build_registry
from tests.test_orchestrator import FIXTURES, provenance, task


@pytest.mark.parametrize(
    ("prompt", "share"),
    [(SERVICE_PROMPT, "6"), (BACKEND_PROMPT, "6"), (DNS_PROMPT, "7")],
    ids=["service_config", "backend_workload", "dns_network"],
)
def test_specialist_prompts_describe_the_shared_pool(prompt, share):
    text = " ".join(prompt.split())
    assert "All specialists share one pool of 18 tool calls" in text
    assert f"Aim to use about {share} yourself" in text
    assert "remaining_tool_calls" in text
    assert "Use at most" not in text  # no private cap that the runtime does not enforce


@pytest.mark.asyncio
async def test_handoff_carries_the_calls_left_in_the_shared_pool():
    llm = ScriptedLLM(
        [
            LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="t1",
                        name="svc_get_service",
                        arguments={"namespace": "shop", "name": "payments"},
                    )
                ]
            ),
            LLMResponse(
                content=json.dumps(
                    {
                        "status": "SUCCESS",
                        "findings": [
                            {
                                "hypothesis": "SERVICE_SELECTOR_MISMATCH",
                                "confidence": 0.93,
                                "explanation": "selector app=payments matches no pod",
                                "evidence_ids": ["ev-service_config-001"],
                            }
                        ],
                        "open_questions": [],
                        "contradictions": [],
                    }
                )
            ),
            LLMResponse(
                content=json.dumps(
                    {"status": "SUCCESS", "findings": [], "open_questions": [], "contradictions": []}
                )
            ),
        ]
    )
    run = await Coordinator(
        llm=llm,
        backend=FixtureBackend(FIXTURES / "dev" / "selector_mismatch"),
        registry=build_registry(),
        config=RuntimeConfig(),
        profile=get_profile("full_multi"),
    ).run(task(), provenance())

    def task_text(call: dict) -> str:
        return "\n".join(str(message.get("content", "")) for message in call["messages"])

    # The first specialist starts from the incident, not from a handoff
    # (its prompt names the field, but no value is given).
    assert "remaining_tool_calls:" not in task_text(llm.calls[0])
    # One call was spent before the backend specialist was handed the incident.
    assert "remaining_tool_calls: 17" in task_text(llm.calls[2])
    handoffs = [event for event in run.session.events if event.type == "handoff"]
    assert [event.payload["remaining_tool_calls"] for event in handoffs] == [17, 17]
    assert run.task_budget_used.tool_calls == 1
