"""Cloud-OpsBench snapshot adapter.

The benchmark ships frozen tool outputs, not a live cluster. This backend maps our
diagnostic tools onto the snapshot keys and is explicit when the snapshot has no
equivalent tool (for example, there is no DNS query tool in the pilot cases).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

from svc_pathfinder.tools.contracts import DiagnosticBackend

_POD_SUFFIX_RE = re.compile(r"^(?P<svc>.+)-[a-z0-9]+-[a-z0-9]+$")


def _canonical_args(raw: str) -> str:
    try:
        return json.dumps(json.loads(raw), sort_keys=True, ensure_ascii=False)
    except json.JSONDecodeError:
        return raw


def _parse_labels(text: str) -> dict[str, str]:
    labels: dict[str, str] = {}
    for part in text.split(","):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            labels[k.strip()] = v.strip()
    return labels


def _pod_service_name(pod_name: str) -> str:
    match = _POD_SUFFIX_RE.match(pod_name)
    return match.group("svc") if match else pod_name


def _normalize_service_name(host: str, namespace: str) -> str:
    """Strip Kubernetes DNS suffixes so CheckServiceConnectivity keys match."""
    h = host.rstrip(".")
    for suffix in (
        f".{namespace}.svc.cluster.local",
        f".{namespace}.svc",
        ".svc.cluster.local",
        ".svc",
    ):
        if h.endswith(suffix):
            return h[: -len(suffix)]
    return h


class CloudOpsBenchBackend:
    """Read-only adapter over one case directory."""

    def __init__(self, case_dir: str | Path, case_id: str | None = None) -> None:
        self.dir = Path(case_dir)
        self.case_id = case_id or f"{self.dir.parent.name}/{self.dir.name}"
        raw = json.loads((self.dir / "tool_cache.json").read_text())
        self.timestamp: str | None = raw.get("collection_timestamp")
        self.source = f"cloudopsbench:{self.case_id}"
        self._index: dict[tuple[str, str], Any] = {}
        for key, value in raw.items():
            if ":" not in key:
                continue
            tool, args = key.split(":", 1)
            self._index[(tool, _canonical_args(args))] = value
        self._yaml_cache: dict[str, list[dict[str, Any]]] = {}

    # ── key lookup ───────────────────────────────────────────────────────────
    def _lookup(self, tool: str, args: dict[str, Any]) -> Any | None:
        return self._index.get((tool, json.dumps(args, sort_keys=True, ensure_ascii=False)))

    def _resources(
        self, resource_type: str, namespace: str, name: str = "", **flags: Any
    ) -> Any | None:
        aliases = {
            "service": ["services", "service", "svc"],
            "services": ["services", "service", "svc"],
            "pod": ["pods", "pod", "po"],
            "pods": ["pods", "pod", "po"],
            "endpoint": ["endpoints", "endpoint", "ep"],
            "endpoints": ["endpoints", "endpoint", "ep"],
            "deployment": ["deployments", "deployment", "deploy"],
            "deployments": ["deployments", "deployment", "deploy"],
        }.get(resource_type, [resource_type])
        for alias in aliases:
            base = {"resource_type": alias, "name": name, "namespace": namespace}
            value = self._lookup("GetResources", {**base, **flags})
            if value is not None:
                return value
            # Some caches omit false flags.
            value = self._lookup("GetResources", base)
            if value is not None and not flags:
                return value
        for alias in aliases:
            value = self._lookup(
                "DescribeResource",
                {"resource_type": alias, "name": name, "namespace": namespace},
            )
            if value is not None:
                return value
        return None

    def _app_docs(self, name: str) -> list[dict[str, Any]]:
        if name in self._yaml_cache:
            return self._yaml_cache[name]
        raw = self._lookup("GetAppYAML", {"app_name": name})
        docs: list[dict[str, Any]] = []
        if isinstance(raw, str):
            try:
                docs = [d for d in yaml.safe_load_all(raw) if isinstance(d, dict)]
            except yaml.YAMLError:
                docs = []
        self._yaml_cache[name] = docs
        return docs

    # ── DiagnosticBackend ────────────────────────────────────────────────────
    def get_service(self, namespace: str, name: str) -> dict[str, Any]:
        for doc in self._app_docs(name):
            if doc.get("kind") == "Service" and (doc.get("metadata") or {}).get("name") == name:
                spec = doc.get("spec") or {}
                ports = []
                for port in spec.get("ports") or []:
                    p = {
                        "name": port.get("name"),
                        "port": port.get("port"),
                        "targetPort": port.get("targetPort", port.get("port")),
                        "protocol": port.get("protocol", "TCP"),
                    }
                    if port.get("appProtocol"):
                        p["appProtocol"] = port["appProtocol"]
                    ports.append(p)
                return {
                    "name": name,
                    "namespace": namespace,
                    "selector": spec.get("selector") or {},
                    "ports": ports,
                    "type": spec.get("type", "ClusterIP"),
                    "clusterIP": spec.get("clusterIP"),
                }
        raw = self._resources("services", namespace, name)
        if isinstance(raw, str):
            return {
                "name": name,
                "namespace": namespace,
                "selector": {},
                "ports": [],
                "type": "ClusterIP",
                "raw": raw,
            }
        return {}

    def list_endpoints(self, namespace: str, service: str) -> dict[str, Any]:
        # Prefer the describe output: it distinguishes ready and not-ready addresses.
        raw = self._lookup(
            "DescribeResource",
            {"resource_type": "endpoints", "name": service, "namespace": namespace},
        )
        if not (isinstance(raw, str) and "Subsets:" in raw):
            raw = self._resources("endpoints", namespace, service)
        if not isinstance(raw, str):
            return {"service": service, "namespace": namespace, "addresses": []}

        addresses: list[dict[str, Any]] = []
        if "Subsets:" in raw:
            ready_block = re.search(r"Addresses:\s*(.+)", raw)
            not_ready_block = re.search(r"NotReadyAddresses:\s*(.+)", raw)
            port_matches = re.findall(r"^\s+\S+\s+(\d+)\s+(TCP|UDP)\s*$", raw, re.MULTILINE)
            port = int(port_matches[0][0]) if port_matches else None
            for match, ready in ((ready_block, True), (not_ready_block, False)):
                if not match:
                    continue
                value = match.group(1).strip()
                if value in ("<none>", "<unset>", ""):
                    continue
                for ip in [x.strip() for x in value.split(",") if x.strip()]:
                    addresses.append({"ip": ip, "port": port, "ready": ready, "targetRef": None})
        else:
            lines = [ln for ln in raw.splitlines() if ln.strip()]
            for line in lines[1:]:
                cols = line.split()
                if len(cols) < 2:
                    continue
                endpoints = cols[1]
                if endpoints in ("<none>", "<unset>"):
                    continue
                for item in endpoints.split(","):
                    if ":" in item:
                        ip, port = item.rsplit(":", 1)
                        if port.isdigit():
                            addresses.append(
                                {"ip": ip, "port": int(port), "ready": True, "targetRef": None}
                            )
        return {
            "service": service,
            "namespace": namespace,
            "addresses": addresses,
            "ready": sum(1 for a in addresses if a["ready"]),
            "total": len(addresses),
        }

    def list_pods(self, namespace: str, label_selector: str | None = None) -> list[dict[str, Any]]:
        wanted = _parse_labels(label_selector or "")
        pods = self._pods_from_table(namespace)
        if wanted:
            pods = [p for p in pods if all(p["labels"].get(k) == v for k, v in wanted.items())]
        return pods

    def _pods_from_table(self, namespace: str) -> list[dict[str, Any]]:
        raw = self._resources("pods", namespace, "", show_labels=True)
        if not isinstance(raw, str):
            raw = self._resources("pods", namespace)
        if not isinstance(raw, str):
            return []
        lines = [ln for ln in raw.splitlines() if ln.strip()]
        if not lines:
            return []
        pods = []
        row_re = re.compile(
            r"^(?P<name>\S+)\s+(?P<ready>\d+/\d+)\s+(?P<status>\S+)\s+"
            r"(?P<restarts>\d+)(?:\s+\([^)]*\))?\s+(?P<age>\S+)\s*(?P<labels>.*)$"
        )
        for line in lines[1:]:
            match = row_re.match(line)
            if not match:
                continue
            ready_text = match.group("ready")
            pods.append(
                {
                    "name": match.group("name"),
                    "namespace": namespace,
                    "phase": match.group("status"),
                    "ready": ready_text.split("/")[0] == ready_text.split("/")[-1]
                    and ready_text != "0/0",
                    "restarts": int(match.group("restarts")),
                    "labels": _parse_labels(match.group("labels").strip()),
                }
            )
        return pods

    def get_pod(self, namespace: str, name: str) -> dict[str, Any]:
        raw = self._lookup(
            "DescribeResource",
            {"resource_type": "pods", "name": name, "namespace": namespace},
        )
        if not isinstance(raw, str):
            for pod in self._pods_from_table(namespace):
                if pod["name"] == name:
                    return pod
            return {}

        labels: dict[str, str] = {}
        labels_match = re.search(r"^Labels:\s*(.+)$", raw, re.MULTILINE)
        if labels_match:
            labels = _parse_labels(labels_match.group(1))
        # Multi-line Labels block continuation.
        if labels_match:
            tail = raw[labels_match.end() :].splitlines()
            for line in tail[1:]:
                if not line.startswith(" " * 18):
                    break
                labels.update(_parse_labels(line.strip()))

        status_match = re.search(r"^Status:\s*(\S+)", raw, re.MULTILINE)
        ready_match = re.search(r"^\s+Ready:\s*(True|False)", raw, re.MULTILINE)
        restart_match = re.search(r"^\s+Restart Count:\s*(\d+)", raw, re.MULTILINE)
        ports = [int(p) for p in re.findall(r"^\s+Port:\s+(\d+)/", raw, re.MULTILINE)]
        failing_probe = "Readiness" if "Readiness probe failed" in raw else None
        return {
            "name": name,
            "namespace": namespace,
            "labels": labels,
            "phase": status_match.group(1) if status_match else None,
            "ready": ready_match.group(1) == "True" if ready_match else False,
            "restarts": int(restart_match.group(1)) if restart_match else 0,
            "containerPorts": ports,
            "failing_probe": failing_probe,
            "conditions": [],
        }

    def get_events(self, namespace: str, kind: str, name: str) -> list[dict[str, Any]] | None:
        # The snapshot has no Events output, so "no events" cannot be told apart
        # from "not collected": report the capability as unavailable.
        return None

    # Tools this snapshot can never answer: it has no Events output and no DNS
    # query tool. Both report UNAVAILABLE and produce no Evidence, so a required
    # evidence kind that only they produce cannot be closed on this backend.
    UNSUPPORTED_TOOLS = frozenset({"net_dns_lookup", "wl_get_events"})

    def unsupported_tools(self) -> frozenset[str]:
        return self.UNSUPPORTED_TOOLS

    def get_logs(
        self,
        namespace: str,
        pod: str,
        container: str | None = None,
        tail_lines: int = 100,
        since_seconds: int | None = None,
    ) -> str:
        service = _pod_service_name(pod)
        raw = self._lookup("GetErrorLogs", {"namespace": namespace, "service_name": service})
        if raw is None:
            raw = self._lookup("GetRecentLogs", {"namespace": namespace, "service_name": service})
        if isinstance(raw, dict):
            text = "\n".join(f"[{k}]\n{v}" for k, v in raw.items())
        else:
            text = str(raw or "")
        return "\n".join(text.splitlines()[-tail_lines:])

    def get_app_yaml(self, namespace: str, name: str) -> str:
        raw = self._lookup("GetAppYAML", {"app_name": name})
        return raw if isinstance(raw, str) else ""

    def get_service_dependencies(self, namespace: str, service: str) -> dict[str, Any]:
        raw = self._lookup("GetServiceDependencies", {"service_name": service})
        if not isinstance(raw, str):
            return {"service": service, "namespace": namespace, "upstream": [], "downstream": []}
        upstream: list[str] = []
        downstream: list[str] = []
        for line in raw.splitlines():
            if line.startswith("[Upstream"):
                upstream = [x.strip() for x in line.split(":", 1)[1].split(",") if x.strip()]
            elif line.startswith("[Downstream"):
                tail = line.split(":", 1)[1].strip()
                if tail and "no downstream" not in tail.lower():
                    downstream = [x.strip() for x in tail.split(",") if x.strip()]
        return {
            "service": service,
            "namespace": namespace,
            "upstream": upstream,
            "downstream": downstream,
        }

    def _workload_name(self, name: str) -> str:
        """The workload a snapshot keys its YAML (and dnsPolicy) by.

        Agents sometimes pass the pod they listed (``demo-abc-1``); the snapshot
        stores the Deployment, Service and its dnsPolicy under the workload name.
        """
        if self._app_docs(name):
            return name
        parts = name.rsplit("-", 2)
        if len(parts) == 3 and self._app_docs(parts[0]):
            return parts[0]
        return name

    def get_dns_config(self, namespace: str, name: str) -> dict[str, Any]:
        for doc in self._app_docs(self._workload_name(name)):
            spec = (doc.get("spec") or {}).get("template", {}).get("spec", {})
            if "dnsPolicy" in spec or "dnsConfig" in spec:
                return {
                    "dnsPolicy": spec.get("dnsPolicy"),
                    "dnsConfig": spec.get("dnsConfig") or {},
                }
        return {}

    def get_dns_logs(self, namespace: str, query_name: str, since_seconds: int = 900) -> str:
        # Reuse the service error logs; DNS cases surface resolution errors there.
        service = self._workload_name(_normalize_service_name(query_name, namespace))
        raw = self._lookup("GetErrorLogs", {"namespace": namespace, "service_name": service})
        if isinstance(raw, dict):
            return "\n".join(str(v) for v in raw.values())
        return str(raw or "")

    def namespace_labels(self, namespace: str) -> dict[str, str]:
        return {}

    def dns_lookup(self, namespace: str, from_pod: str, host: str) -> dict[str, Any]:
        return {
            "from": from_pod,
            "host": host,
            "result": "NO_TOOL",
            "note": "Cloud-OpsBench snapshot has no DNS query tool; use dnsConfig + connectivity + logs",
        }

    def check_tcp(self, namespace: str, from_pod: str, host: str, port: int) -> dict[str, Any]:
        service = _normalize_service_name(host, namespace)
        raw = self._lookup(
            "CheckServiceConnectivity",
            {"namespace": namespace, "service_name": service, "port": port},
        )
        if not isinstance(raw, str):
            return {"from": from_pod, "host": host, "port": port, "result": "NO_TOOL"}
        lowered = raw.lower()
        # The snapshot reports "Connection Succeeded" / "... open"; both mean the
        # probe reached the target. Only the word "failed" means it did not.
        connected = "success" in lowered or "succeed" in lowered or "connected" in lowered
        if "connection failed" in lowered or ("failed" in lowered and not connected):
            result = "failed"
        elif connected:
            result = "connected"
        else:
            result = "unknown"
        return {
            "from": from_pod,
            "host": host,
            "port": port,
            "result": result,
            "raw": raw,
        }

    def get_network_policies(
        self, namespace: str, pod_selector: str | None = None
    ) -> list[dict[str, Any]]:
        return []
