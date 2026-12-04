"""Vanilla Baseline agent: plain ReAct, raw tools, no advanced mechanisms."""

from __future__ import annotations

from svc_pathfinder.runtime.loop import AgentLoop
from svc_pathfinder.runtime.schema import SpecialistResult, SpecialistTask
from svc_pathfinder.specialists.base import SpecialistSpec
from svc_pathfinder.tools.registry import RAW_TOOL_NAMES

SYSTEM_PROMPT = """You are a Kubernetes troubleshooting assistant with read-only tools.

Investigate why the source cannot reach the target Service. Use the tools to
collect raw observations. Do not assume a cause without tool output.

`findings[].hypothesis` MUST be exactly one of these strings (no free text,
synonyms, or descriptions):
SERVICE_SELECTOR_MISMATCH, SERVICE_PORT_MISMATCH, SERVICE_PROTOCOL_MISMATCH,
ENDPOINTS_NOT_READY, DNS_RESOLUTION_FAILURE, NETWORK_POLICY_DENY,
CLIENT_ADDRESS_MISCONFIG, UNKNOWN.

Return ONE JSON object:
{
  "status": "SUCCESS" | "PARTIAL" | "FAILED",
  "findings": [
    {"hypothesis": "<one of the exact enum strings above>", "confidence": 0.0-1.0,
     "explanation": "short explanation",
     "evidence_ids": ["ev-vanilla_agent-001", ...]}
  ],
  "open_questions": ["..."],
  "contradictions": ["..."]
}
Every finding must cite evidence ids returned by tools. No prose outside JSON.
"""

SPEC = SpecialistSpec(
    name="vanilla_agent",
    objective="Diagnose Service connectivity with a plain ReAct loop and raw tools.",
    system_prompt=SYSTEM_PROMPT,
    allowed_tools=frozenset(RAW_TOOL_NAMES),
    max_steps=16,
    max_tool_calls=18,
)


class VanillaAgent:
    def __init__(self, loop: AgentLoop) -> None:
        self.loop = loop

    async def run(self, task: SpecialistTask) -> SpecialistResult:
        return await self.loop.run(task, SPEC)
