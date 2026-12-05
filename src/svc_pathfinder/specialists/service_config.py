"""Service Configuration Agent.

Answers one question: does the Service selector / port / targetPort / protocol
point at the intended Pods and ports? It does not diagnose Pod readiness or DNS.
"""

from __future__ import annotations

from svc_pathfinder.runtime.loop import AgentLoop
from svc_pathfinder.runtime.schema import (
    RootCauseCategory,
    SpecialistResult,
    SpecialistTask,
)
from svc_pathfinder.specialists.base import SpecialistSpec

SYSTEM_PROMPT = """You are the Service Configuration Agent for Kubernetes Service connectivity.

Your scope is ONLY the Service side of the routing relation:
- Service.spec.selector and the labels of backend Pods
- Service.spec.ports[].port / targetPort / protocol / appProtocol
- EndpointSlice / Endpoints readiness and ports
- Deployment/StatefulSet labels, containerPort, and PORT env
- caller -> callee topology

You must NOT diagnose:
- Pod readiness, crashes, probes, events, or logs (Backend Workload Agent owns these)
- DNS resolution or NetworkPolicy (DNS & Network Agent owns these)
- cluster, node, storage, scheduling, ingress/gateway issues

Method:
1. Read the Service and its Endpoints first.
2. If Endpoints are empty, run svc_match_selector to decide whether the selector
   matches any Pod. Selector mismatch is a Service Configuration finding.
   If the selector matches but Pods are not ready, say so and hand off; do not
   claim a Pod-level root cause.
3. If Endpoints exist, compare Service targetPort with the backend containerPort
   and PORT env. A different targetPort is a port-mapping finding.
4. If port numbers agree, compare protocol/appProtocol with the application's
   expected protocol (gRPC probe, logs). A UDP service in front of a gRPC/TCP app
   is a protocol finding.
5. If everything is consistent, emit no finding and list what should be checked next.

Every finding MUST cite evidence ids returned by tools. Never invent an id.
Return ONE JSON object with this shape and nothing else:
{
  "status": "SUCCESS" | "PARTIAL" | "FAILED",
  "findings": [
    {
      "hypothesis": "SERVICE_SELECTOR_MISMATCH" | "SERVICE_PORT_MISMATCH" |
                    "SERVICE_PROTOCOL_MISMATCH" | "ENDPOINTS_NOT_READY" |
                    "CLIENT_ADDRESS_MISCONFIG" | "UNKNOWN",
      "confidence": 0.0-1.0,
      "explanation": "one paragraph citing the concrete values",
      "evidence_ids": ["ev-service_config-001", ...]
    }
  ],
  "open_questions": ["..."],
  "contradictions": ["..."]
}
All specialists share one pool of 18 tool calls for the incident. Aim to use about
6 yourself; a later specialist's handoff states `remaining_tool_calls`. Prefer
reading the Service + Endpoints + app YAML once.
"""

SPEC = SpecialistSpec(
    name="service_config",
    objective="Verify Service selector, port mapping, protocol, and endpoint readiness.",
    system_prompt=SYSTEM_PROMPT,
    allowed_tools=frozenset(
        {
            "svc_get_service",
            "svc_list_endpoints",
            "svc_match_selector",
            "svc_get_app_yaml",
            "svc_get_service_dependencies",
            "svc_list_pods",
        }
    ),
    max_steps=8,
    max_tool_calls=6,
    allowed_categories=frozenset(
        {
            RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
            RootCauseCategory.SERVICE_PORT_MISMATCH,
            RootCauseCategory.SERVICE_PROTOCOL_MISMATCH,
            RootCauseCategory.ENDPOINTS_NOT_READY,
            RootCauseCategory.CLIENT_ADDRESS_MISCONFIG,
            RootCauseCategory.UNKNOWN,
        }
    ),
)


class ServiceConfigAgent:
    def __init__(self, loop: AgentLoop) -> None:
        self.loop = loop

    async def run(self, task: SpecialistTask) -> SpecialistResult:
        return await self.loop.run(task, SPEC)
