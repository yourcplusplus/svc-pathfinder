"""Deterministic in-memory backend used by unit tests and hand-written fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from svc_pathfinder.tools.contracts import DiagnosticBackend


def _parse_selector(selector: str | None) -> dict[str, str]:
    if not selector:
        return {}
    out: dict[str, str] = {}
    for part in selector.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        out[key.strip()] = value.strip()
    return out


class FixtureBackend:
    """Loads one fixture directory containing ``objects.json``.

    The fixture is an object graph, not a set of canned tool strings, so the
    deterministic tools (selector match, policy evaluation) actually run.
    """

    def __init__(self, fixture_dir: str | Path) -> None:
        self.dir = Path(fixture_dir)
        self.objects: dict[str, Any] = json.loads((self.dir / "objects.json").read_text())
        self.case_id: str = self.objects.get("case_id", self.dir.name)
        self.source = f"fixture:{self.case_id}"
        self.timestamp: str | None = self.objects.get("timestamp")

    # ── helpers ──────────────────────────────────────────────────────────────
    def _svc(self, name: str) -> dict[str, Any] | None:
        return (self.objects.get("services") or {}).get(name)

    def _pod(self, name: str) -> dict[str, Any] | None:
        return (self.objects.get("pods") or {}).get(name)

    # ── DiagnosticBackend ────────────────────────────────────────────────────
    def get_service(self, namespace: str, name: str) -> dict[str, Any]:
        svc = self._svc(name)
        if not svc:
            return {}
        return {
            "name": svc.get("name", name),
            "namespace": svc.get("namespace", namespace),
            "selector": svc.get("selector") or {},
            "ports": svc.get("ports") or [],
            "type": svc.get("type", "ClusterIP"),
            "clusterIP": svc.get("clusterIP"),
        }

    def list_endpoints(self, namespace: str, service: str) -> dict[str, Any]:
        eps = (self.objects.get("endpoints") or {}).get(service) or {}
        addresses = eps.get("addresses") or []
        return {
            "service": service,
            "namespace": namespace,
            "addresses": addresses,
            "ready": sum(1 for a in addresses if a.get("ready")),
            "total": len(addresses),
        }

    def list_pods(self, namespace: str, label_selector: str | None = None) -> list[dict[str, Any]]:
        wanted = _parse_selector(label_selector)
        pods = []
        for pod in (self.objects.get("pods") or {}).values():
            labels = pod.get("labels") or {}
            if wanted and not all(labels.get(k) == v for k, v in wanted.items()):
                continue
            pods.append(pod)
        return pods

    def get_pod(self, namespace: str, name: str) -> dict[str, Any]:
        return self._pod(name) or {}

    def get_events(self, namespace: str, kind: str, name: str) -> list[dict[str, Any]]:
        events = self.objects.get("events") or []
        return [
            e for e in events
            if str(e.get("kind", "")).lower() == kind.lower() and e.get("name") == name
        ]

    def get_logs(
        self,
        namespace: str,
        pod: str,
        container: str | None = None,
        tail_lines: int = 100,
        since_seconds: int | None = None,
    ) -> str:
        logs = (self.objects.get("logs") or {}).get(pod, "")
        if isinstance(logs, dict):
            logs = logs.get(container or "", "")
        lines = str(logs).splitlines()
        return "\n".join(lines[-tail_lines:])

    def get_app_yaml(self, namespace: str, name: str) -> str:
        app = (self.objects.get("app_yaml") or {}).get(name)
        if app is None:
            dep = (self.objects.get("deployments") or {}).get(name)
            if isinstance(dep, str):
                return dep
            return ""
        return app

    def get_service_dependencies(self, namespace: str, service: str) -> dict[str, Any]:
        deps = (self.objects.get("dependencies") or {}).get(service) or {}
        return {
            "service": service,
            "namespace": namespace,
            "upstream": deps.get("upstream", []),
            "downstream": deps.get("downstream", []),
        }

    def get_dns_config(self, namespace: str, name: str) -> dict[str, Any]:
        cfg = (self.objects.get("dns_config") or {}).get(name)
        if cfg is not None:
            return cfg
        pod = self._pod(name)
        if pod and ("dnsPolicy" in pod or "dnsConfig" in pod):
            return {"dnsPolicy": pod.get("dnsPolicy"), "dnsConfig": pod.get("dnsConfig")}
        return {}

    def get_dns_logs(self, namespace: str, query_name: str, since_seconds: int = 900) -> str:
        logs = self.objects.get("dns_logs") or {}
        if isinstance(logs, dict):
            return str(logs.get(query_name, ""))
        return str(logs)

    def namespace_labels(self, namespace: str) -> dict[str, str]:
        ns = (self.objects.get("namespaces") or {}).get(namespace) or {}
        return ns.get("labels", {})

    def dns_lookup(self, namespace: str, from_pod: str, host: str) -> dict[str, Any]:
        entries = self.objects.get("dns") or []
        for entry in entries:
            if entry.get("from") == from_pod and entry.get("host") == host:
                return entry
        for entry in entries:
            if entry.get("host") == host:
                return entry
        return {"from": from_pod, "host": host, "result": "NO_DATA"}

    def check_tcp(self, namespace: str, from_pod: str, host: str, port: int) -> dict[str, Any]:
        entries = self.objects.get("connectivity") or []
        for entry in entries:
            if (
                entry.get("from") == from_pod
                and entry.get("host") == host
                and int(entry.get("port", -1)) == port
            ):
                return entry
        for entry in entries:
            if entry.get("host") == host and int(entry.get("port", -1)) == port:
                return entry
        return {"from": from_pod, "host": host, "port": port, "result": "NO_DATA"}

    def get_network_policies(
        self, namespace: str, pod_selector: str | None = None
    ) -> list[dict[str, Any]]:
        return list(self.objects.get("networkpolicies") or [])
