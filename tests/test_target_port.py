import json

import pytest

from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.eval.runner import build_task
from svc_pathfinder.runtime.memory import task_to_text
from svc_pathfinder.runtime.profiles import get_profile
from svc_pathfinder.runtime.schema import HandoffPacket, ResourceRef, SpecialistTask
from svc_pathfinder.specialists.dns_network import SPEC as DNS_SPEC


def _task(target_port=15680) -> SpecialistTask:
    return SpecialistTask(
        incident_id="bc004",
        namespace="train-ticket",
        symptom="cannot reach ts-basic-service",
        target=ResourceRef(kind="Service", namespace="train-ticket", name="ts-basic-service"),
        target_port=target_port,
        handoff=HandoffPacket(objective="x", context_digest="x", token_estimate=1),
    )


def test_task_text_carries_target_port():
    text = task_to_text(_task(15680))
    assert "target_port: 15680" in text


def test_dns_prompt_prioritizes_assessment_and_target_port():
    prompt = DNS_SPEC.system_prompt
    assert "target_port" in prompt
    assert "Never guess a port" in prompt
    assert "net_assess_dns" in prompt
    lines = prompt.splitlines()
    assess_line = next(
        i for i, line in enumerate(lines) if line.strip().startswith("6. Call net_assess_dns")
    )
    policy_line = next(
        i
        for i, line in enumerate(lines)
        if line.strip().startswith("7. Only after net_assess_dns")
    )
    assert assess_line < policy_line
    assert "net_assess_dns" in DNS_SPEC.allowed_tools
    assert DNS_SPEC.max_tool_calls >= 7


def test_runner_build_task_populates_target_port():
    case = {
        "case_id": "trainticket/service/21",
        "namespace": "train-ticket",
        "target_service": "ts-basic-service",
        "query": "Partial Service Unreachability.",
    }
    metadata = {"namespace": "train-ticket", "query": "Partial Service Unreachability."}
    task = build_task(case, metadata, target_port=15680)
    assert task.target_port == 15680
    assert "target_port: 15680" in task_to_text(task)
