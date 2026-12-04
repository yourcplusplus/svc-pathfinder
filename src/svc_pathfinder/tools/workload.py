"""Backend Workload tools (Pod readiness, events, logs, container ports)."""

from __future__ import annotations

from typing import Any

from svc_pathfinder.runtime.schema import EvidenceKind, ResourceRef, ToolStatus, TrustLevel
from svc_pathfinder.tools.contracts import (
    DiagnosticBackend,
    DiagnosticTool,
    GetEventsArgs,
    GetLogsArgs,
    GetPodArgs,
    ListPodsArgs,
    ToolResult,
)


def _pod_ref(args: Any) -> ResourceRef:
    name = getattr(args, "name", None) or getattr(args, "pod", None) or "*"
    return ResourceRef(kind="Pod", namespace=args.namespace, name=name)


def _ready(pod: dict[str, Any]) -> bool:
    if "ready" in pod:
        return bool(pod["ready"])
    for cond in pod.get("conditions") or []:
        if cond.get("type") == "Ready":
            return cond.get("status") == "True"
    return False


class WlListPods(DiagnosticTool):
    name = "wl_list_pods"
    description = "List Pods with phase/readiness and labels; optional label selector."
    args_model = ListPodsArgs
    evidence_kind = EvidenceKind.POD_STATE

    def run(self, backend: DiagnosticBackend, args: ListPodsArgs) -> ToolResult:
        pods = backend.list_pods(args.namespace, args.label_selector)
        ready = sum(1 for p in pods if _ready(p))
        summary = f"{len(pods)} pod(s) in {args.namespace}, {ready} ready"
        if args.label_selector:
            summary += f" (selector {args.label_selector})"
        return ToolResult(
            status=ToolStatus.SUCCESS if pods else ToolStatus.NO_DATA,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=ResourceRef(kind="Pod", namespace=args.namespace, name="*"),
            trust_level=TrustLevel.AUTHORITATIVE,
            data=[
                {
                    "name": p.get("name"),
                    "phase": p.get("phase"),
                    "ready": _ready(p),
                    "labels": p.get("labels", {}),
                    "restarts": p.get("restarts", 0),
                }
                for p in pods
            ],
        )


class WlGetPod(DiagnosticTool):
    name = "wl_get_pod"
    description = "Read one Pod: phase, conditions, container statuses, restarts, container ports."
    args_model = GetPodArgs
    evidence_kind = EvidenceKind.POD_STATE

    def run(self, backend: DiagnosticBackend, args: GetPodArgs) -> ToolResult:
        pod = backend.get_pod(args.namespace, args.name)
        if not pod:
            return ToolResult(
                status=ToolStatus.NO_DATA,
                summary=f"Pod {args.namespace}/{args.name} not found",
                source=backend.source,
                timestamp=backend.timestamp,
                resource=_pod_ref(args),
                error_code="NOT_FOUND",
            )
        summary = (
            f"Pod {args.namespace}/{args.name} phase={pod.get('phase')} "
            f"ready={_ready(pod)} restarts={pod.get('restarts', 0)}"
        )
        if pod.get("reason"):
            summary += f" reason={pod['reason']}"
        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=_pod_ref(args),
            trust_level=TrustLevel.AUTHORITATIVE,
            data=pod,
        )


class WlCheckReadiness(DiagnosticTool):
    name = "wl_check_readiness"
    description = "Check whether a Pod is Ready and which probe/container state is failing."
    args_model = GetPodArgs
    evidence_kind = EvidenceKind.POD_STATE

    def run(self, backend: DiagnosticBackend, args: GetPodArgs) -> ToolResult:
        pod = backend.get_pod(args.namespace, args.name)
        if not pod:
            return ToolResult(
                status=ToolStatus.NO_DATA,
                summary=f"Pod {args.namespace}/{args.name} not found",
                source=backend.source,
                timestamp=backend.timestamp,
                resource=_pod_ref(args),
                error_code="NOT_FOUND",
            )
        ready = _ready(pod)
        failing = pod.get("failing_probe")
        condition = next(
            (c for c in pod.get("conditions") or [] if c.get("type") == "Ready"), None
        )
        summary = f"Pod {args.namespace}/{args.name} ready={ready}"
        if failing:
            summary += f"; failing probe={failing}"
        elif condition and condition.get("message"):
            summary += f"; {condition['message']}"
        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=_pod_ref(args),
            trust_level=TrustLevel.DERIVED,
            data={
                "ready": ready,
                "failing_probe": failing,
                "conditions": pod.get("conditions", []),
                "container_statuses": pod.get("containerStatuses", []),
            },
        )


class WlGetEvents(DiagnosticTool):
    name = "wl_get_events"
    description = (
        "Read Kubernetes Events for one object, with type/reason/message. Returns UNAVAILABLE "
        "when the backend has no Events data at all."
    )
    args_model = GetEventsArgs
    evidence_kind = EvidenceKind.EVENT

    def run(self, backend: DiagnosticBackend, args: GetEventsArgs) -> ToolResult:
        events = backend.get_events(args.namespace, args.kind, args.name)
        resource = ResourceRef(kind=args.kind, namespace=args.namespace, name=args.name)
        if events is None:
            # Capability missing, not "no events": this must not become Evidence.
            return ToolResult(
                status=ToolStatus.UNAVAILABLE,
                summary=(
                    f"{backend.source} cannot read Events for {args.kind}/{args.name}; "
                    "treat this as unknown, not as 'no events'"
                ),
                source=backend.source,
                timestamp=backend.timestamp,
                resource=resource,
                error_code="NO_TOOL",
            )
        warnings = [e for e in events if str(e.get("type", "")).lower() == "warning"]
        summary = f"{len(events)} event(s) for {args.kind}/{args.name}, {len(warnings)} warning"
        if warnings:
            summary += "; " + "; ".join(
                f"{e.get('reason')}: {str(e.get('message', ''))[:120]}" for e in warnings[:3]
            )
        return ToolResult(
            status=ToolStatus.SUCCESS if events else ToolStatus.NO_DATA,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=resource,
            trust_level=TrustLevel.AUTHORITATIVE,
            data=events,
        )


class WlGetLogs(DiagnosticTool):
    name = "wl_get_logs"
    description = "Read recent container logs (tail); full output can be spilled to an artifact."
    args_model = GetLogsArgs
    evidence_kind = EvidenceKind.LOG
    timeout_seconds = 10

    def run(self, backend: DiagnosticBackend, args: GetLogsArgs) -> ToolResult:
        logs = backend.get_logs(
            args.namespace,
            args.pod,
            container=args.container,
            tail_lines=args.tail_lines,
            since_seconds=args.since_seconds,
        )
        if not logs:
            return ToolResult(
                status=ToolStatus.NO_DATA,
                summary=f"no logs for Pod {args.namespace}/{args.pod} in the requested window",
                source=backend.source,
                timestamp=backend.timestamp,
                resource=_pod_ref(args),
            )
        lines = logs.splitlines()
        error_lines = [
            ln for ln in lines if any(k in ln.lower() for k in ("error", "exception", "failed", "refused", "timeout"))
        ]
        summary = f"logs {args.namespace}/{args.pod}: {len(lines)} lines, {len(error_lines)} error-like"
        if error_lines:
            summary += f" | {error_lines[-1][:160]}"
        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=_pod_ref(args),
            trust_level=TrustLevel.UNTRUSTED,
            data=logs,
        )
