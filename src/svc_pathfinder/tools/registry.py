"""Tool registry and default tool sets."""

from __future__ import annotations

from collections.abc import Iterable

from svc_pathfinder.tools.contracts import DiagnosticTool
from svc_pathfinder.tools.network import (
    NetAssessDns,
    NetCheckTcp,
    NetDnsLookup,
    NetEvaluatePolicy,
    NetGetDnsConfig,
    NetGetDnsLogs,
    NetGetNetworkPolicies,
)
from svc_pathfinder.tools.service import (
    SvcGetAppYaml,
    SvcGetService,
    SvcGetServiceDependencies,
    SvcListEndpoints,
    SvcListPods,
    SvcMatchSelector,
)
from svc_pathfinder.tools.workload import (
    WlCheckReadiness,
    WlGetEvents,
    WlGetLogs,
    WlGetPod,
    WlListPods,
)

RAW_TOOL_NAMES = frozenset(
    {
        "svc_get_service",
        "svc_list_endpoints",
        "svc_get_app_yaml",
        "svc_get_service_dependencies",
        "svc_list_pods",
        "wl_list_pods",
        "wl_get_pod",
        "wl_check_readiness",
        "wl_get_events",
        "wl_get_logs",
        "net_dns_lookup",
        "net_get_dns_config",
        "net_get_dns_logs",
        "net_check_tcp",
        "net_get_network_policies",
    }
)

# Precomputed diagnostic conclusions; excluded from the Vanilla raw profile.
PRECOMPUTED_TOOLS = frozenset({"svc_match_selector", "net_assess_dns", "net_evaluate_policy"})


class ToolRegistry:
    def __init__(self, tools: Iterable[DiagnosticTool]) -> None:
        self._tools: dict[str, DiagnosticTool] = {}
        for tool in tools:
            if tool.name in self._tools:
                raise ValueError(f"duplicate tool {tool.name}")
            self._tools[tool.name] = tool

    def get(self, name: str) -> DiagnosticTool | None:
        return self._tools.get(name)

    def names(self) -> frozenset[str]:
        return frozenset(self._tools)

    def tools(self) -> list[DiagnosticTool]:
        return list(self._tools.values())

    def fingerprints(self) -> list[dict]:
        """What grading depends on: tool name, evidence kind, argument schema.

        ``schemas`` is the LLM-facing view and carries no evidence kind, so two
        tool sets that score differently can share a schema hash.
        """
        return [
            {
                "name": tool.name,
                "evidence_kind": tool.evidence_kind.value,
                "description": tool.description,
                "parameters": tool.args_model.model_json_schema(),
            }
            for tool in self._tools.values()
        ]

    def schemas(self, allowed: frozenset[str] | None = None) -> list[dict]:
        out = []
        for tool in self._tools.values():
            if allowed is not None and tool.name not in allowed:
                continue
            out.append(
                {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.args_model.model_json_schema(),
                }
            )
        return out


def build_service_registry() -> ToolRegistry:
    """Tools owned by the Service Configuration agent (plus shared pod listing)."""
    return ToolRegistry(
        [
            SvcGetService(),
            SvcListEndpoints(),
            SvcMatchSelector(),
            SvcGetAppYaml(),
            SvcGetServiceDependencies(),
            SvcListPods(),
        ]
    )


def _all_tools() -> list[DiagnosticTool]:
    return [
        SvcGetService(),
        SvcListEndpoints(),
        SvcMatchSelector(),
        SvcGetAppYaml(),
        SvcGetServiceDependencies(),
        SvcListPods(),
        WlListPods(),
        WlGetPod(),
        WlCheckReadiness(),
        WlGetEvents(),
        WlGetLogs(),
        NetDnsLookup(),
        NetGetDnsConfig(),
        NetGetDnsLogs(),
        NetAssessDns(),
        NetCheckTcp(),
        NetGetNetworkPolicies(),
        NetEvaluatePolicy(),
    ]


def build_registry(tool_profile: str = "professional") -> ToolRegistry:
    """Build a registry for a tool profile.

    ``professional`` exposes all tools. ``raw`` exposes only raw observations and
    hides precomputed diagnostic conclusions (Vanilla Baseline).
    """
    tools = _all_tools()
    if tool_profile == "raw":
        tools = [tool for tool in tools if tool.name not in PRECOMPUTED_TOOLS]
    elif tool_profile != "professional":
        raise ValueError(f"unknown tool profile {tool_profile!r}")
    return ToolRegistry(tools)


def build_raw_registry() -> ToolRegistry:
    return build_registry("raw")
