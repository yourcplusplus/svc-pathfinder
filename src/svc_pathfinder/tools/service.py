"""Service configuration tools (Service / EndpointSlice / selector / app YAML)."""

from __future__ import annotations

from typing import Any

from svc_pathfinder.runtime.schema import EvidenceKind, ResourceRef, ToolStatus, TrustLevel
from svc_pathfinder.tools.contracts import (
    DiagnosticBackend,
    DiagnosticTool,
    GetAppYamlArgs,
    GetDependenciesArgs,
    GetServiceArgs,
    ListEndpointsArgs,
    ListPodsArgs,
    MatchSelectorArgs,
    ToolResult,
)


def _service_ref(args: Any) -> ResourceRef:
    return ResourceRef(kind="Service", namespace=args.namespace, name=getattr(args, "name", None) or getattr(args, "service"))


def _format_selector(selector: dict[str, str] | None) -> str:
    if not selector:
        return "<none>"
    return ",".join(f"{k}={v}" for k, v in sorted(selector.items()))


def _format_ports(ports: list[dict[str, Any]]) -> str:
    if not ports:
        return "<none>"
    parts = []
    for p in ports:
        parts.append(
            f"{p.get('port')}->{p.get('targetPort')}/{p.get('protocol', 'TCP')}"
            + (f" appProtocol={p['appProtocol']}" if p.get("appProtocol") else "")
        )
    return ", ".join(parts)


def selector_matches(selector: dict[str, str] | None, labels: dict[str, str]) -> bool:
    if not selector:
        return False
    return all(labels.get(k) == v for k, v in selector.items())


class SvcGetService(DiagnosticTool):
    name = "svc_get_service"
    description = "Read a Service's selector, ports, targetPort, protocol, and type."
    args_model = GetServiceArgs
    evidence_kind = EvidenceKind.SERVICE_CONFIG

    def run(self, backend: DiagnosticBackend, args: GetServiceArgs) -> ToolResult:
        svc = backend.get_service(args.namespace, args.name)
        if not svc:
            return ToolResult(
                status=ToolStatus.NO_DATA,
                summary=f"Service {args.namespace}/{args.name} not found",
                source=backend.source,
                timestamp=backend.timestamp,
                resource=_service_ref(args),
                error_code="NOT_FOUND",
            )
        ports = svc.get("ports", [])
        summary = (
            f"Service {args.namespace}/{args.name} selector={_format_selector(svc.get('selector'))} "
            f"ports=[{_format_ports(ports)}] type={svc.get('type', 'ClusterIP')}"
        )
        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=_service_ref(args),
            trust_level=TrustLevel.AUTHORITATIVE,
            data=svc,
        )


class SvcListEndpoints(DiagnosticTool):
    name = "svc_list_endpoints"
    description = "Read EndpointSlice/Endpoints addresses, readiness, and ports for a Service."
    args_model = ListEndpointsArgs
    evidence_kind = EvidenceKind.ENDPOINT_STATE

    def run(self, backend: DiagnosticBackend, args: ListEndpointsArgs) -> ToolResult:
        eps = backend.list_endpoints(args.namespace, args.service)
        addresses = eps.get("addresses", [])
        ready = [a for a in addresses if a.get("ready")]
        if not addresses:
            summary = f"Endpoints {args.namespace}/{args.service}: no addresses (<none>)"
        else:
            shown = ", ".join(
                f"{a.get('ip')}:{a.get('port')}{'' if a.get('ready') else '(not ready)'}"
                for a in addresses[:5]
            )
            summary = (
                f"Endpoints {args.namespace}/{args.service}: {len(ready)} ready / "
                f"{len(addresses)} total [{shown}]"
            )
        return ToolResult(
            status=ToolStatus.SUCCESS if addresses else ToolStatus.NO_DATA,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=ResourceRef(kind="Endpoints", namespace=args.namespace, name=args.service),
            trust_level=TrustLevel.AUTHORITATIVE,
            data=eps,
        )


class SvcMatchSelector(DiagnosticTool):
    name = "svc_match_selector"
    description = (
        "Deterministically compare a Service selector with the labels of all Pods in the "
        "namespace. Returns matched pods and an explicit unmatched reason."
    )
    args_model = MatchSelectorArgs
    evidence_kind = EvidenceKind.SERVICE_CONFIG

    def run(self, backend: DiagnosticBackend, args: MatchSelectorArgs) -> ToolResult:
        svc = backend.get_service(args.namespace, args.service)
        pods = backend.list_pods(args.namespace)
        selector = (svc or {}).get("selector") or {}
        matched = [p for p in pods if selector_matches(selector, p.get("labels", {}))]

        if not selector:
            reason = "service has no selector"
        elif not matched:
            reason = (
                f"no pod in namespace {args.namespace} carries selector "
                f"{_format_selector(selector)}"
            )
        else:
            reason = None

        summary = (
            f"selector {_format_selector(selector)} matches {len(matched)}/{len(pods)} pods"
            + (f"; {reason}" if reason else "")
        )
        data = {
            "service": args.service,
            "namespace": args.namespace,
            "selector": selector,
            "matched_pods": [
                {"name": p.get("name"), "labels": p.get("labels", {})} for p in matched
            ],
            "pod_count": len(pods),
            "unmatched_reason": reason,
            "pod_labels": [
                {"name": p.get("name"), "labels": p.get("labels", {})} for p in pods
            ],
        }
        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=ResourceRef(kind="Service", namespace=args.namespace, name=args.service),
            trust_level=TrustLevel.DERIVED,
            data=data,
        )


class SvcGetAppYaml(DiagnosticTool):
    name = "svc_get_app_yaml"
    description = (
        "Read the Deployment + Service YAML for an app: labels, containerPort, env, "
        "and Service ports. Used to compare both sides of a selector/port/protocol relation."
    )
    args_model = GetAppYamlArgs
    evidence_kind = EvidenceKind.SERVICE_CONFIG

    def run(self, backend: DiagnosticBackend, args: GetAppYamlArgs) -> ToolResult:
        yaml_text = backend.get_app_yaml(args.namespace, args.name)
        if not yaml_text:
            return ToolResult(
                status=ToolStatus.NO_DATA,
                summary=f"app YAML for {args.namespace}/{args.name} not found",
                source=backend.source,
                timestamp=backend.timestamp,
                resource=ResourceRef(kind="Deployment", namespace=args.namespace, name=args.name),
                error_code="NOT_FOUND",
            )
        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary=f"app YAML for {args.namespace}/{args.name} ({len(yaml_text)} chars)",
            source=backend.source,
            timestamp=backend.timestamp,
            resource=ResourceRef(kind="Deployment", namespace=args.namespace, name=args.name),
            trust_level=TrustLevel.AUTHORITATIVE,
            data=yaml_text,
        )


class SvcGetServiceDependencies(DiagnosticTool):
    name = "svc_get_service_dependencies"
    description = "Read upstream/downstream callers of a Service to scope the incident."
    args_model = GetDependenciesArgs
    evidence_kind = EvidenceKind.TOPOLOGY

    def run(self, backend: DiagnosticBackend, args: GetDependenciesArgs) -> ToolResult:
        deps = backend.get_service_dependencies(args.namespace, args.service)
        upstream = deps.get("upstream", [])
        downstream = deps.get("downstream", [])
        summary = (
            f"topology {args.namespace}/{args.service}: upstream={upstream or '<none>'} "
            f"downstream={downstream or '<none>'}"
        )
        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=ResourceRef(kind="Service", namespace=args.namespace, name=args.service),
            trust_level=TrustLevel.DERIVED,
            data=deps,
        )


class SvcListPods(DiagnosticTool):
    """Read-only pod labels, used by the Service agent to evaluate selectors."""

    name = "svc_list_pods"
    description = "List Pods (name + labels) in a namespace, optionally filtered by label selector."
    args_model = ListPodsArgs
    evidence_kind = EvidenceKind.POD_STATE

    def run(self, backend: DiagnosticBackend, args: ListPodsArgs) -> ToolResult:
        pods = backend.list_pods(args.namespace, args.label_selector)
        summary = f"{len(pods)} pod(s) in {args.namespace}"
        if args.label_selector:
            summary += f" matching {args.label_selector}"
        return ToolResult(
            status=ToolStatus.SUCCESS if pods else ToolStatus.NO_DATA,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=ResourceRef(kind="Pod", namespace=args.namespace, name="*"),
            trust_level=TrustLevel.AUTHORITATIVE,
            data=pods,
        )
