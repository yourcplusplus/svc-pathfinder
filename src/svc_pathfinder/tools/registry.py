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


def build_registry() -> ToolRegistry:
    """All registered diagnostic tools. Per-agent allowlists decide visibility."""
    return ToolRegistry(
        [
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
    )
