"""DNS and Network tools, including a deterministic NetworkPolicy evaluator."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from svc_pathfinder.runtime.schema import EvidenceKind, ResourceRef, ToolStatus, TrustLevel
from svc_pathfinder.tools.contracts import (
    AssessDnsArgs,
    CheckTcpArgs,
    DiagnosticBackend,
    DiagnosticTool,
    DnsLookupArgs,
    EvaluatePolicyArgs,
    GetDnsConfigArgs,
    GetDnsLogsArgs,
    GetNetworkPoliciesArgs,
    ToolResult,
)


def _labels_match(selector: dict[str, str] | None, labels: dict[str, str]) -> bool:
    if not selector:
        return True  # empty selector matches everything in Kubernetes
    return all(labels.get(k) == v for k, v in selector.items())


@dataclass(frozen=True)
class PolicyDecision:
    decision: str  # ALLOW | DENY | NO_POLICY
    matched_policy: str | None
    matched_rule_index: int | None
    reason: str


def evaluate_ingress(
    policies: list[dict[str, Any]],
    *,
    backend_pod_labels: dict[str, str],
    source_pod_labels: dict[str, str],
    source_namespace: str,
    namespace_labels: dict[str, str],
    port: int,
    protocol: str = "TCP",
) -> PolicyDecision:
    selecting = [p for p in policies if _labels_match(p.get("podSelector"), backend_pod_labels)]
    if not selecting:
        return PolicyDecision("NO_POLICY", None, None, "no NetworkPolicy selects the backend pod")

    ingress_policies = [p for p in selecting if "Ingress" in (p.get("policyTypes") or ["Ingress"])]
    if not ingress_policies:
        return PolicyDecision("NO_POLICY", None, None, "selecting policies do not restrict ingress")

    for policy in ingress_policies:
        rules = policy.get("ingress")
        if not rules:
            return PolicyDecision(
                "DENY",
                policy.get("name"),
                None,
                f"policy {policy.get('name')} selects the backend and has an empty ingress list",
            )
        for idx, rule in enumerate(rules):
            if _rule_allows(
                rule,
                source_pod_labels=source_pod_labels,
                source_namespace=source_namespace,
                namespace_labels=namespace_labels,
                port=port,
                protocol=protocol,
            ):
                return PolicyDecision(
                    "ALLOW",
                    policy.get("name"),
                    idx,
                    f"policy {policy.get('name')} rule {idx} allows the source on {port}/{protocol}",
                )

    first = ingress_policies[0]
    return PolicyDecision(
        "DENY",
        first.get("name"),
        None,
        f"policy {first.get('name')} selects the backend but no ingress rule allows the source",
    )


def _rule_allows(
    rule: dict[str, Any],
    *,
    source_pod_labels: dict[str, str],
    source_namespace: str,
    namespace_labels: dict[str, str],
    port: int,
    protocol: str,
) -> bool:
    # Ports: empty means all ports.
    ports = rule.get("ports") or []
    if ports:
        port_ok = any(
            int(p.get("port", -1)) == port
            and str(p.get("protocol", "TCP")).upper() == protocol.upper()
            for p in ports
        )
        if not port_ok:
            return False

    from_items = rule.get("from") or []
    if not from_items:
        return True  # all sources allowed (subject to ports)

    for item in from_items:
        pod_sel = item.get("podSelector")
        ns_sel = item.get("namespaceSelector")
        if pod_sel is not None and ns_sel is not None:
            if (
                _labels_match(pod_sel, source_pod_labels)
                and _labels_match(ns_sel.get("matchLabels"), namespace_labels)
                and source_namespace == ns_sel.get("namespace", source_namespace)
            ):
                return True
        elif pod_sel is not None:
            if _labels_match(pod_sel, source_pod_labels):
                return True
        elif ns_sel is not None:
            if _labels_match(ns_sel.get("matchLabels"), namespace_labels):
                return True
    return False


class NetDnsLookup(DiagnosticTool):
    name = "net_dns_lookup"
    description = (
        "Resolve a Service name from a source Pod; reports RESOLVED / NXDOMAIN / SERVFAIL / "
        "TIMEOUT. Returns UNAVAILABLE when the backend has no DNS query capability."
    )
    args_model = DnsLookupArgs
    evidence_kind = EvidenceKind.DNS

    def run(self, backend: DiagnosticBackend, args: DnsLookupArgs) -> ToolResult:
        entry = backend.dns_lookup(args.namespace, args.from_pod, args.host)
        result = str(entry.get("result", "NO_DATA"))
        addrs = entry.get("addresses") or []
        summary = f"DNS {args.from_pod} -> {args.host}: {result}"
        if addrs:
            summary += f" [{', '.join(map(str, addrs))}]"
        resource = ResourceRef(kind="DNSQuery", namespace=args.namespace, name=args.host)
        if result in {"NO_TOOL", "NO_DATA"}:
            # No lookup happened: this is a missing capability, not a failed resolution.
            summary += " (this backend cannot run DNS queries; this is not a resolution result)"
            return ToolResult(
                status=ToolStatus.UNAVAILABLE,
                summary=summary,
                source=backend.source,
                timestamp=backend.timestamp,
                resource=resource,
                error_code="NO_TOOL",
                data=entry,
            )
        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=resource,
            trust_level=TrustLevel.DERIVED,
            data=entry,
        )


_RESOLUTION_MARKERS = (
    "unknownhost",
    "name or service not known",
    "could not resolve",
    "nxdomain",
    "servfail",
    "resolution",
    "nacos",
    "client not connected",
    "register failed",
)


class NetAssessDns(DiagnosticTool):
    name = "net_assess_dns"
    description = (
        "Deterministically combine dnsPolicy/dnsConfig, TCP connectivity, and resolution logs "
        "into DNS_MISCONFIGURED / DNS_SUSPECT / DNS_UNLIKELY / NO_DNS_FAULT. Use this when the "
        "snapshot has no direct DNS query tool."
    )
    args_model = AssessDnsArgs
    evidence_kind = EvidenceKind.DNS

    def run(self, backend: DiagnosticBackend, args: AssessDnsArgs) -> ToolResult:
        cfg = backend.get_dns_config(args.namespace, args.workload)
        tcp = backend.check_tcp(args.namespace, args.from_pod, args.host, args.port)
        dns_policy = cfg.get("dnsPolicy")
        nameservers = (cfg.get("dnsConfig") or {}).get("nameservers") or []
        tcp_result = str(tcp.get("result", "NO_DATA"))
        # Resolution failures can sit in the logs of the host being resolved or of
        # the workload that failed to resolve it; either is DNS evidence.
        text = "\n".join(
            part
            for part in (
                backend.get_dns_logs(args.namespace, args.host),
                backend.get_dns_logs(args.namespace, args.workload),
            )
            if part
        ).lower()
        markers = [m for m in _RESOLUTION_MARKERS if m in text]
        resource = ResourceRef(kind="DNSAssessment", namespace=args.namespace, name=args.host)
        override = dns_policy == "None" or bool(nameservers)
        tcp_failed = tcp_result in {"failed", "timeout", "refused"}
        tcp_observed = tcp_result in {"connected", "failed", "timeout", "refused"}

        # Evidence first: resolution failures are DNS evidence whether or not the
        # workload overrides cluster DNS, and whatever a debug-pod probe saw.
        if markers and override:
            decision = "DNS_MISCONFIGURED"
            reason = (
                f"dnsPolicy={dns_policy} nameservers={nameservers} replace cluster DNS; "
                f"the logs contain {markers[:3]}"
            )
        elif markers:
            decision = "DNS_SUSPECT"
            reason = (
                f"resolution failures in the logs ({markers[:3]}) without an explicit "
                f"DNS override (dnsPolicy={dns_policy}, nameservers={nameservers or '<default>'})"
            )
        elif not tcp_observed:
            # No connectivity observation and no resolution evidence: report the
            # missing capability instead of reading the gap as "no DNS fault".
            return ToolResult(
                status=ToolStatus.UNAVAILABLE,
                summary=(
                    f"DNS assessment {args.workload} -> {args.host}: UNAVAILABLE; "
                    f"TCP {args.host}:{args.port} has no usable observation ({tcp_result})"
                ),
                source=backend.source,
                timestamp=backend.timestamp,
                resource=resource,
                error_code="NO_TOOL",
                data={
                    "decision": "UNAVAILABLE",
                    "reason": f"tcp_result={tcp_result}",
                    "dnsPolicy": dns_policy,
                    "nameservers": nameservers,
                    "tcp_result": tcp_result,
                    "log_markers": markers,
                },
            )
        elif tcp_failed and override:
            decision = "DNS_SUSPECT"
            reason = (
                f"dnsPolicy={dns_policy} nameservers={nameservers} overrides cluster DNS and "
                f"TCP {args.host}:{args.port} is {tcp_result}, but no resolution log marker was found"
            )
        elif tcp_failed:
            decision = "DNS_UNLIKELY"
            reason = (
                f"no DNS override (dnsPolicy={dns_policy}, nameservers={nameservers or '<default>'}); "
                f"TCP failed, so the fault is more likely Service/port/protocol or NetworkPolicy"
            )
        else:
            decision = "NO_DNS_FAULT"
            reason = f"TCP {args.host}:{args.port} is {tcp_result} and no DNS override is present"

        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary=f"DNS assessment {args.workload} -> {args.host}: {decision}; {reason}",
            source=backend.source,
            timestamp=backend.timestamp,
            resource=resource,
            trust_level=TrustLevel.DERIVED,
            data={
                "decision": decision,
                "reason": reason,
                "dnsPolicy": dns_policy,
                "nameservers": nameservers,
                "tcp_result": tcp_result,
                "log_markers": markers,
            },
        )


class NetGetDnsConfig(DiagnosticTool):
    name = "net_get_dns_config"
    description = "Read a Pod/Deployment dnsPolicy and dnsConfig nameservers/searches/options."
    args_model = GetDnsConfigArgs
    # A DNS configuration observation, not pod state: dnsPolicy and nameservers
    # are the raw DNS evidence, and the only DNS evidence a profile without
    # net_assess_dns can collect on a backend that has no DNS query tool.
    evidence_kind = EvidenceKind.DNS

    def run(self, backend: DiagnosticBackend, args: GetDnsConfigArgs) -> ToolResult:
        cfg = backend.get_dns_config(args.namespace, args.name)
        if not cfg:
            return ToolResult(
                status=ToolStatus.NO_DATA,
                summary=f"no explicit DNS configuration for {args.namespace}/{args.name}",
                source=backend.source,
                timestamp=backend.timestamp,
                resource=ResourceRef(kind="Pod", namespace=args.namespace, name=args.name),
            )
        nameservers = (cfg.get("dnsConfig") or {}).get("nameservers") or []
        summary = (
            f"{args.namespace}/{args.name} dnsPolicy={cfg.get('dnsPolicy')} "
            f"nameservers={nameservers or '<default>'}"
        )
        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=ResourceRef(kind="Pod", namespace=args.namespace, name=args.name),
            trust_level=TrustLevel.AUTHORITATIVE,
            data=cfg,
        )


class NetGetDnsLogs(DiagnosticTool):
    name = "net_get_dns_logs"
    description = "Read DNS/CoreDNS-related error logs for a query name."
    args_model = GetDnsLogsArgs
    evidence_kind = EvidenceKind.LOG
    timeout_seconds = 10

    def run(self, backend: DiagnosticBackend, args: GetDnsLogsArgs) -> ToolResult:
        logs = backend.get_dns_logs(args.namespace, args.query_name, args.since_seconds)
        if not logs:
            return ToolResult(
                status=ToolStatus.NO_DATA,
                summary=f"no DNS logs for {args.query_name}",
                source=backend.source,
                timestamp=backend.timestamp,
                resource=ResourceRef(
                    kind="DNSQuery", namespace=args.namespace, name=args.query_name
                ),
            )
        lines = logs.splitlines()
        summary = f"DNS logs for {args.query_name}: {len(lines)} lines"
        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=ResourceRef(kind="DNSQuery", namespace=args.namespace, name=args.query_name),
            trust_level=TrustLevel.UNTRUSTED,
            data=logs,
        )


class NetCheckTcp(DiagnosticTool):
    name = "net_check_tcp"
    description = "Test TCP connectivity from a source Pod to host:port."
    args_model = CheckTcpArgs
    evidence_kind = EvidenceKind.CONNECTIVITY
    timeout_seconds = 10

    def run(self, backend: DiagnosticBackend, args: CheckTcpArgs) -> ToolResult:
        entry = backend.check_tcp(args.namespace, args.from_pod, args.host, args.port)
        result = str(entry.get("result", "NO_DATA"))
        latency = entry.get("latency_ms")
        summary = f"TCP {args.from_pod} -> {args.host}:{args.port}: {result}"
        if latency is not None:
            summary += f" ({latency}ms)"
        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=ResourceRef(
                kind="TCPCheck", namespace=args.namespace, name=f"{args.host}:{args.port}"
            ),
            trust_level=TrustLevel.DERIVED,
            data=entry,
        )


class NetGetNetworkPolicies(DiagnosticTool):
    name = "net_get_network_policies"
    description = "List NetworkPolicies in the namespace (ingress/egress rules)."
    args_model = GetNetworkPoliciesArgs
    evidence_kind = EvidenceKind.NETWORK_POLICY

    def run(self, backend: DiagnosticBackend, args: GetNetworkPoliciesArgs) -> ToolResult:
        policies = backend.get_network_policies(args.namespace, args.pod_selector)
        summary = f"{len(policies)} NetworkPolicy object(s) in {args.namespace}"
        if policies:
            summary += ": " + ", ".join(p.get("name", "?") for p in policies[:5])
        return ToolResult(
            status=ToolStatus.SUCCESS if policies else ToolStatus.NO_DATA,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=ResourceRef(kind="NetworkPolicy", namespace=args.namespace, name="*"),
            trust_level=TrustLevel.AUTHORITATIVE,
            data=policies,
        )


class NetEvaluatePolicy(DiagnosticTool):
    name = "net_evaluate_policy"
    description = (
        "Deterministically evaluate whether NetworkPolicies allow the source Pod to reach the "
        "backend Pod on a port. Returns ALLOW / DENY / NO_POLICY with the matched policy and rule."
    )
    args_model = EvaluatePolicyArgs
    evidence_kind = EvidenceKind.NETWORK_POLICY

    def run(self, backend: DiagnosticBackend, args: EvaluatePolicyArgs) -> ToolResult:
        backend_pod = backend.get_pod(args.namespace, args.backend_pod)
        source_pod = backend.get_pod(args.namespace, args.source_pod)
        if not backend_pod or not source_pod:
            missing = args.backend_pod if not backend_pod else args.source_pod
            return ToolResult(
                status=ToolStatus.NO_DATA,
                summary=f"Pod {args.namespace}/{missing} not found; cannot evaluate policy",
                source=backend.source,
                timestamp=backend.timestamp,
                resource=ResourceRef(kind="NetworkPolicy", namespace=args.namespace, name="*"),
                error_code="NOT_FOUND",
            )
        policies = backend.get_network_policies(args.namespace)
        decision = evaluate_ingress(
            policies,
            backend_pod_labels=backend_pod.get("labels", {}),
            source_pod_labels=source_pod.get("labels", {}),
            source_namespace=args.namespace,
            namespace_labels=backend.namespace_labels(args.namespace),
            port=args.port,
            protocol=args.protocol,
        )
        summary = (
            f"{decision.decision}: {args.source_pod} -> {args.backend_pod}:{args.port}/"
            f"{args.protocol}; {decision.reason}"
        )
        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary=summary,
            source=backend.source,
            timestamp=backend.timestamp,
            resource=ResourceRef(
                kind="NetworkPolicy",
                namespace=args.namespace,
                name=decision.matched_policy or "*",
            ),
            trust_level=TrustLevel.DERIVED,
            data={
                "decision": decision.decision,
                "matched_policy": decision.matched_policy,
                "matched_rule_index": decision.matched_rule_index,
                "reason": decision.reason,
                "backend_pod": args.backend_pod,
                "source_pod": args.source_pod,
                "port": args.port,
                "protocol": args.protocol,
            },
        )
