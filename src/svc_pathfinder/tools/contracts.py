"""Diagnostic tool contracts.

A tool is read-only by construction: it reads from a ``DiagnosticBackend`` and
returns a ``ToolResult`` with provenance. It never mutates cluster state and it
never raises for expected failures; failures are values.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from svc_pathfinder.runtime.schema import (
    EvidenceKind,
    ResourceRef,
    RootCauseCategory,
    ToolStatus,
    TrustLevel,
)


class ToolResult(BaseModel):
    status: ToolStatus
    summary: str
    source: str
    timestamp: str | None = None
    resource: ResourceRef | None = None
    trust_level: TrustLevel = TrustLevel.SNAPSHOT
    data: Any | None = None
    error_code: str | None = None
    error_message: str | None = None
    artifact_ref: str | None = None
    artifact_sha256: str | None = None
    contradicts: list[RootCauseCategory] = Field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status in (ToolStatus.SUCCESS, ToolStatus.NO_DATA)


@runtime_checkable
class DiagnosticBackend(Protocol):
    """Everything the tools need to read. Implementations: fixture, snapshot."""

    source: str
    timestamp: str | None

    def get_service(self, namespace: str, name: str) -> dict[str, Any]: ...
    def list_endpoints(self, namespace: str, service: str) -> dict[str, Any]: ...
    def list_pods(self, namespace: str, label_selector: str | None = None) -> list[dict[str, Any]]: ...
    def get_pod(self, namespace: str, name: str) -> dict[str, Any]: ...
    # None means the backend cannot read Events at all (see ToolStatus.UNAVAILABLE).
    def get_events(self, namespace: str, kind: str, name: str) -> list[dict[str, Any]] | None: ...
    def get_logs(
        self,
        namespace: str,
        pod: str,
        container: str | None = None,
        tail_lines: int = 100,
        since_seconds: int | None = None,
    ) -> str: ...
    def get_app_yaml(self, namespace: str, name: str) -> str: ...
    def get_service_dependencies(self, namespace: str, service: str) -> dict[str, Any]: ...
    def get_dns_config(self, namespace: str, name: str) -> dict[str, Any]: ...
    def get_dns_logs(self, namespace: str, query_name: str, since_seconds: int = 900) -> str: ...
    def namespace_labels(self, namespace: str) -> dict[str, str]: ...
    def dns_lookup(self, namespace: str, from_pod: str, host: str) -> dict[str, Any]: ...
    def check_tcp(self, namespace: str, from_pod: str, host: str, port: int) -> dict[str, Any]: ...
    def get_network_policies(self, namespace: str, pod_selector: str | None = None) -> list[dict[str, Any]]: ...


class ToolArgs(BaseModel):
    model_config = {"extra": "forbid"}


class GetServiceArgs(ToolArgs):
    namespace: str
    name: str


class ListEndpointsArgs(ToolArgs):
    namespace: str
    service: str


class MatchSelectorArgs(ToolArgs):
    namespace: str
    service: str


class GetAppYamlArgs(ToolArgs):
    namespace: str
    name: str


class GetDependenciesArgs(ToolArgs):
    namespace: str
    service: str


class ListPodsArgs(ToolArgs):
    namespace: str
    label_selector: str | None = None


class GetPodArgs(ToolArgs):
    namespace: str
    name: str


class GetEventsArgs(ToolArgs):
    namespace: str
    kind: str
    name: str


class GetLogsArgs(ToolArgs):
    namespace: str
    pod: str
    container: str | None = None
    tail_lines: int = Field(default=100, ge=1, le=500)
    since_seconds: int | None = Field(default=None, ge=1)


class GetDnsConfigArgs(ToolArgs):
    namespace: str
    name: str


class GetDnsLogsArgs(ToolArgs):
    namespace: str
    query_name: str
    since_seconds: int = Field(default=900, ge=1)


class EvaluatePolicyArgs(ToolArgs):
    namespace: str
    backend_pod: str
    source_pod: str
    port: int = Field(ge=1, le=65535)
    protocol: str = "TCP"


class AssessDnsArgs(ToolArgs):
    namespace: str
    workload: str          # target Deployment/Pod whose dnsPolicy is inspected
    host: str              # Service name / DNS name being resolved
    port: int = Field(ge=1, le=65535)
    from_pod: str = "probe"


class DnsLookupArgs(ToolArgs):
    namespace: str
    from_pod: str
    host: str


class CheckTcpArgs(ToolArgs):
    namespace: str
    from_pod: str
    host: str
    port: int = Field(ge=1, le=65535)


class GetNetworkPoliciesArgs(ToolArgs):
    namespace: str
    pod_selector: str | None = None


class DiagnosticTool(ABC):
    """A read-only tool with a declarative schema and one evidence kind."""

    name: ClassVar[str]
    description: ClassVar[str]
    args_model: ClassVar[type[ToolArgs]]
    evidence_kind: ClassVar[EvidenceKind]
    timeout_seconds: ClassVar[int] = 5
    read_only: ClassVar[bool] = True

    @abstractmethod
    def run(self, backend: DiagnosticBackend, args: ToolArgs) -> ToolResult:
        """Execute against the backend. Must not raise for expected failures."""

    def error(
        self,
        backend: DiagnosticBackend,
        message: str,
        *,
        code: str = "TOOL_ERROR",
        resource: ResourceRef | None = None,
    ) -> ToolResult:
        return ToolResult(
            status=ToolStatus.ERROR,
            summary=f"{self.name} failed: {message}",
            source=backend.source,
            timestamp=backend.timestamp,
            resource=resource,
            error_code=code,
            error_message=message,
        )
