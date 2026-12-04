import json
from pathlib import Path

import pytest

import svc_pathfinder
from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.runtime.loop import AgentLoop, LLMResponse, ScriptedLLM
from svc_pathfinder.runtime.profiles import PROFILES, ProfileName, get_profile
from svc_pathfinder.runtime.schema import HandoffPacket, ResourceRef, SpecialistTask
from svc_pathfinder.specialists.service_config import SPEC
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.registry import (
    PRECOMPUTED_TOOLS,
    build_raw_registry,
    build_registry,
)

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures" / "dev"


def _task() -> SpecialistTask:
    return SpecialistTask(
        incident_id="profile-test",
        namespace="shop",
        symptom="checkout cannot reach payments",
        target=ResourceRef(kind="Service", namespace="shop", name="payments"),
        handoff=HandoffPacket(objective="x", context_digest="x", token_estimate=1),
    )


def test_three_profiles_have_expected_flags():
    vanilla = get_profile("vanilla")
    enhanced = get_profile(ProfileName.ENHANCED_SINGLE)
    full = get_profile("full_multi")

    assert vanilla.tool_profile == "raw"
    assert vanilla.memory_mode == "none"
    assert vanilla.compaction_mode == "none"
    assert vanilla.verifier_enabled is False
    assert vanilla.handoff_enabled is False

    assert enhanced.agent_mode == "single"
    assert enhanced.tool_profile == "professional"
    assert enhanced.memory_mode == "digest"
    assert enhanced.compaction_mode == "deterministic"
    assert enhanced.verifier_enabled is True
    assert enhanced.handoff_enabled is False

    assert full.agent_mode == "multi"
    assert full.handoff_enabled is True
    assert full.memory_mode == enhanced.memory_mode
    assert full.compaction_mode == enhanced.compaction_mode
    assert full.verifier_enabled == enhanced.verifier_enabled


def test_unknown_profile_raises():
    with pytest.raises(ValueError):
        get_profile("nope")


def test_raw_registry_hides_precomputed_tools():
    raw = build_raw_registry().names()
    professional = build_registry().names()
    assert PRECOMPUTED_TOOLS.isdisjoint(raw)
    assert PRECOMPUTED_TOOLS <= professional
    assert raw < professional


@pytest.mark.asyncio
async def test_loop_records_profile_flags_in_trace():
    llm = ScriptedLLM(
        [
            LLMResponse(
                content=json.dumps(
                    {"status": "SUCCESS", "findings": [], "open_questions": [], "contradictions": []}
                )
            )
        ]
    )
    loop = AgentLoop(
        llm=llm,
        backend=FixtureBackend(FIXTURES / "selector_mismatch"),
        registry=build_raw_registry(),
        profile=get_profile("vanilla"),
    )
    await loop.run(_task(), SPEC)
    start = loop.session.events[0]
    assert start.type == "run_start"
    assert start.payload["profile"]["tool_profile"] == "raw"
    assert start.payload["profile"]["memory_mode"] == "none"


@pytest.mark.asyncio
async def test_enhanced_single_injects_working_memory():
    llm = ScriptedLLM(
        [
            LLMResponse(
                content=json.dumps(
                    {"status": "SUCCESS", "findings": [], "open_questions": [], "contradictions": []}
                )
            )
        ]
    )
    loop = AgentLoop(
        llm=llm,
        backend=FixtureBackend(FIXTURES / "selector_mismatch"),
        registry=build_registry(),
        profile=get_profile("enhanced_single"),
    )
    await loop.run(_task(), SPEC)
    combined = "\n".join(str(m.get("content", "")) for m in llm.calls[0]["messages"])
    assert "## Working Memory" in combined


@pytest.mark.asyncio
async def test_runner_vanilla_profile_uses_raw_agent():
    from svc_pathfinder.eval.runner import run_vanilla

    llm = ScriptedLLM(
        [
            LLMResponse(
                content=json.dumps(
                    {"status": "SUCCESS", "findings": [], "open_questions": [], "contradictions": []}
                )
            )
        ]
    )
    run = await run_vanilla(
        task=_task(),
        backend=FixtureBackend(FIXTURES / "selector_mismatch"),
        client=llm,
        config=RuntimeConfig(),
        run_id="vanilla-1",
    )
    assert run.results[0].agent == "vanilla_agent"
    assert run.session.events[0].payload["profile"]["tool_profile"] == "raw"


@pytest.mark.asyncio
async def test_runner_full_multi_profile_propagates_handoff():
    from svc_pathfinder.eval.runner import run_profile

    no_findings = json.dumps(
        {"status": "SUCCESS", "findings": [], "open_questions": [], "contradictions": []}
    )
    llm = ScriptedLLM(
        [LLMResponse(content=no_findings), LLMResponse(content=no_findings), LLMResponse(content=no_findings)]
    )
    run = await run_profile(
        "full_multi",
        task=_task(),
        backend=FixtureBackend(FIXTURES / "selector_mismatch"),
        client=llm,
        config=RuntimeConfig(),
        run_id="multi-1",
    )
    assert any(e.type == "handoff" for e in run.session.events)
    profiles = [
        e.payload.get("profile")
        for e in run.session.events
        if e.type == "run_start"
    ]
    assert profiles and all(p["handoff_enabled"] for p in profiles)
