"""V2-0 read-only scan for Cloud-OpsBench Service Routing cases.

Reads metadata.json + process-label/milestone.json from a local labels directory.
Writes derived JSON + a Markdown report. It never imports or modifies Runtime code.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REGRESSION = {
    "boutique/service/33",
    "boutique/service/37",
    "boutique/service/13",
    "boutique/service/23",
    "trainticket/service/21",
    "boutique/service/18",
}

TYPE_BY_CAUSE = {
    "service_selector_mismatch": "selector",
    "service_port_mapping_mismatch": "port",
    "service_protocol_mismatch": "protocol",
    "service_dns_resolution_failure": "dns",
    "service_env_var_address_mismatch": "env",
    "gateway_misrouted": "gateway",
}

POD_SUFFIX_RE = re.compile(r"^(?P<svc>.+)-[a-z0-9]{5,10}-[a-z0-9]{5}$")
SERVICE_KEYS = (
    "service_name",
    "app_name",
    "backend_pod",
    "source_pod",
    "workload",
    "host",
    "name",
)

OUR_TOOLS = {
    "svc_get_service",
    "svc_list_endpoints",
    "svc_match_selector",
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
    "net_assess_dns",
    "net_check_tcp",
    "net_get_network_policies",
    "net_evaluate_policy",
}

BENCH_TO_OURS = {
    "GetResources": ("supported", "svc_get_service / svc_list_endpoints / wl_list_pods via adapter"),
    "DescribeResource": ("supported", "svc_get_app_yaml / wl_get_pod via adapter"),
    "GetAppYAML": ("supported", "svc_get_app_yaml"),
    "GetErrorLogs": ("supported", "wl_get_logs / net_get_dns_logs"),
    "GetRecentLogs": ("supported", "wl_get_logs / net_get_dns_logs"),
    "CheckServiceConnectivity": ("supported", "net_check_tcp"),
    "GetServiceDependencies": ("supported", "svc_get_service_dependencies"),
    "GetAlerts": ("not_supported", "alerts are not in the Service Connectivity scope"),
    "GetClusterConfiguration": ("not_supported", "cluster config is out of scope"),
    "CheckNodeServiceStatus": ("not_supported", "node health is out of scope"),
    "ListCodeFiles": ("not_supported", "code-level diagnosis is out of scope"),
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _normalize_service(value: str) -> str:
    v = value.strip()
    if not v:
        return v
    m = POD_SUFFIX_RE.match(v)
    if m:
        return m.group("svc")
    # StatefulSet pods: ts-basic-service-76b4574cb-ttvb6 is covered above.
    return v


def _formula_depth(node: Any) -> int:
    if isinstance(node, str):
        return 1
    if isinstance(node, dict):
        children: list[Any] = []
        for key in ("all", "any"):
            if key in node and isinstance(node[key], list):
                children.extend(node[key])
        if children:
            return 1 + max((_formula_depth(c) for c in children), default=0)
    return 0


def _count_any(node: Any) -> int:
    if isinstance(node, dict):
        count = 1 if "any" in node else 0
        for key in ("all", "any"):
            for child in node.get(key, []) or []:
                count += _count_any(child)
        return count
    return 0


def _edge_depth(edges: list[dict[str, Any]]) -> int:
    if not edges:
        return 0
    graph: dict[str, list[str]] = defaultdict(list)
    nodes: set[str] = set()
    for edge in edges:
        src, dst = edge.get("from"), edge.get("to")
        if not src or not dst:
            continue
        graph[src].append(dst)
        nodes.update({src, dst})
    memo: dict[str, int] = {}

    def longest(node: str, visiting: set[str]) -> int:
        if node in memo:
            return memo[node]
        if node in visiting:
            return 1
        visiting.add(node)
        best = 1
        for nxt in graph.get(node, []):
            best = max(best, 1 + longest(nxt, visiting))
        visiting.discard(node)
        memo[node] = best
        return best

    return max((longest(n, set()) for n in nodes), default=0)


def _service_spread(milestone: dict[str, Any]) -> int:
    names: set[str] = set()
    for ms in milestone.get("milestones", []):
        for use in ms.get("admissible_tool_uses", []):
            args = use.get("arguments") or {}
            for key in SERVICE_KEYS:
                value = args.get(key)
                if isinstance(value, str):
                    normalized = _normalize_service(value)
                    if normalized and normalized not in {"*"}:
                        names.add(normalized)
    return len(names)


def extract_case(system: str, case_id: str, root: Path) -> dict[str, Any]:
    case_dir = root / system / case_id
    metadata = json.loads((case_dir / "metadata.json").read_text())
    milestone = json.loads((case_dir / "milestone.json").read_text())
    result = metadata.get("result") or {}
    cause = result.get("root_cause", "unknown")
    milestones = milestone.get("milestones", [])

    tool_names: set[str] = set()
    evidence_slots: set[str] = set()
    pattern_count = 0
    for ms in milestones:
        for use in ms.get("admissible_tool_uses", []):
            tool = use.get("tool_name")
            if tool:
                tool_names.add(tool)
            args = use.get("arguments") or {}
            evidence_slots.add(
                json.dumps({"tool": tool, "args": args}, sort_keys=True, ensure_ascii=False)
            )
            pattern_count += len(use.get("evidence_patterns", []) or [])

    formula = milestone.get("completion_formula")
    dependency_depth = max(
        _formula_depth(formula),
        _edge_depth(milestone.get("dependency_edges", []) or []),
    )
    service_spread = _service_spread(milestone)
    milestone_count = len(milestones)
    tool_diversity = len(tool_names)
    has_log = bool(tool_names & {"GetErrorLogs", "GetRecentLogs"})
    has_topology = "GetServiceDependencies" in tool_names

    supported_tools = {
        tool for tool, (status, _) in BENCH_TO_OURS.items() if status == "supported"
    }
    unsupported_only = []
    for ms in milestones:
        tools = {u.get("tool_name") for u in ms.get("admissible_tool_uses", [])}
        if tools and not (tools & supported_tools):
            unsupported_only.append(ms.get("id"))

    score = (
        1.0 * milestone_count
        + 0.8 * tool_diversity
        + 0.6 * min(dependency_depth, 4)
        + 0.5 * min(len(evidence_slots), 8)
        + 0.5 * min(pattern_count, 6)
        + 0.4 * service_spread
        + 0.3 * int(has_log)
        + 0.3 * int(has_topology)
    )

    return {
        "case_id": f"{system}/service/{case_id}",
        "system": system,
        "case_number": int(case_id),
        "namespace": metadata.get("namespace"),
        "query": metadata.get("query"),
        "root_cause": cause,
        "fault_type": TYPE_BY_CAUSE.get(cause, "unknown"),
        "fault_object": result.get("fault_object"),
        "milestone_count": milestone_count,
        "evidence_slots": len(evidence_slots),
        "tool_diversity": tool_diversity,
        "tools": sorted(tool_names),
        "pattern_count": pattern_count,
        "dependency_depth": dependency_depth,
        "alternative_paths": _count_any(formula),
        "service_spread": service_spread,
        "has_log_evidence": has_log,
        "has_topology_evidence": has_topology,
        "unsupported_only_milestones": unsupported_only,
        "all_milestones_supported": not unsupported_only,
        "score": round(score, 3),
        "in_regression": f"{system}/service/{case_id}" in REGRESSION,
        "in_scope": cause not in {"gateway_misrouted"},
        "adjacent_scope": cause == "service_env_var_address_mismatch",
    }


def _stats(values: list[float]) -> dict[str, float]:
    if not values:
        return {}
    return {
        "min": round(min(values), 3),
        "median": round(statistics.median(values), 3),
        "max": round(max(values), 3),
        "mean": round(sum(values) / len(values), 3),
    }


def select_candidates(cases: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import itertools

    pool = [
        c
        for c in cases
        if c["in_scope"] and not c["in_regression"] and not c["adjacent_scope"]
    ]
    regression_pairs = {
        (c["fault_type"], c["fault_object"])
        for c in cases
        if c["in_regression"] and c["fault_object"]
    }

    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in pool:
        if (c["fault_type"], c["fault_object"]) in regression_pairs:
            continue
        by_type[c["fault_type"]].append(c)
    for values in by_type.values():
        values.sort(
            key=lambda c: (c["score"], c["evidence_slots"], c["tool_diversity"]),
            reverse=True,
        )

    backend = by_type.get("backend_not_ready", [])
    backend_gap = len(backend) == 0
    dns_quota = 3 if backend_gap else 2

    groups = []
    for fault_type, quota in (
        ("selector", 2),
        ("port", 2),
        ("protocol", 1),
        ("dns", dns_quota),
    ):
        options = by_type.get(fault_type, [])[:8]
        groups.append(
            list(itertools.combinations(options, quota))
            if len(options) >= quota
            else []
        )
    if backend:
        groups.append([(c,) for c in backend])
    else:
        groups.append([()])

    best: list[dict[str, Any]] | None = None
    best_score = -1.0
    best_unique = False
    for combo in itertools.product(*groups):
        flat = [c for group in combo for c in group]
        if len(flat) != 8:
            continue
        targets = [c["fault_object"] for c in flat]
        unique = len(set(targets)) == len(targets)
        score = sum(c["score"] for c in flat)
        if unique and not best_unique:
            best, best_score, best_unique = flat, score, True
        elif unique == best_unique and score > best_score:
            best, best_score = flat, score

    if best is None:
        # Fallback: relax uniqueness, still require quota coverage.
        for combo in itertools.product(*groups):
            flat = [c for group in combo for c in group]
            if len(flat) == 8:
                score = sum(c["score"] for c in flat)
                if score > best_score:
                    best, best_score, best_unique = flat, score, False

    selected = best or []
    for c in selected:
        c["selection_reason"] = (
            f"best {c['fault_type']} candidate in the coverage combination; "
            f"score {c['score']}, {c['milestone_count']} milestones, "
            f"{c['tool_diversity']} tools, {c['evidence_slots']} evidence slots"
        )

    counts = Counter(c["fault_type"] for c in selected)
    return selected, {
        "backend_not_ready_public_cases": len(backend),
        "backend_not_ready_gap": backend_gap,
        "fallback": "3 DNS + backend_not_ready fixture" if backend_gap else None,
        "selected_count": len(selected),
        "type_counts": dict(counts),
        "unique_targets": len({c["fault_object"] for c in selected}) == len(selected),
        "relaxed_uniqueness": not best_unique,
        "regression_pairs_excluded": sorted(
            f"{t}:{o}" for t, o in regression_pairs
        ),
    }


def tool_availability(cases: list[dict[str, Any]]) -> dict[str, Any]:
    counts = Counter(tool for c in cases for tool in c["tools"])
    mapping = {}
    for tool, count in sorted(counts.items()):
        status, ours = BENCH_TO_OURS.get(tool, ("not_mapped", "no mapping"))
        mapping[tool] = {"cases": count, "status": status, "our_tool": ours}
    return {
        "benchmark_tools": mapping,
        "our_tools": sorted(OUR_TOOLS),
        "unmapped_benchmark_tools": [
            t for t, v in mapping.items() if v["status"] == "not_mapped"
        ],
    }


def fixture_specs() -> list[dict[str, Any]]:
    return [
        {
            "id": "netpol_deny",
            "scored": True,
            "source": "hand-written fixture (existing: fixtures/netpol_deny)",
            "scenario": "NetworkPolicy selects the backend and denies the source namespace",
            "expected_status": "CONFIRMED",
            "expected_root_cause": "NETWORK_POLICY_DENY",
            "required_evidence": [
                "network_policy (policy + matched rule)",
                "connectivity (TCP failed)",
                "service_config (selector/port normal)",
            ],
            "forbidden": [
                "SERVICE_SELECTOR_MISMATCH",
                "SERVICE_PORT_MISMATCH",
                "DNS_RESOLUTION_FAILURE",
            ],
        },
        {
            "id": "backend_not_ready",
            "scored": True,
            "source": "hand-written fixture (replaces missing public case)",
            "scenario": "EndpointSlice empty / Pod Ready=False while Service selector and port match",
            "expected_status": "CONFIRMED",
            "expected_root_cause": "ENDPOINTS_NOT_READY",
            "required_evidence": [
                "endpoint_state (no ready addresses)",
                "pod_state (Ready=False + reason)",
                "service_config (selector matches)",
            ],
            "forbidden": [
                "SERVICE_SELECTOR_MISMATCH",
                "SERVICE_PORT_MISMATCH",
                "DNS_RESOLUTION_FAILURE",
            ],
        },
        {
            "id": "evidence_missing",
            "scored": True,
            "source": "hand-written fixture",
            "scenario": "DNS/log tools time out; Service/Backend normal; key evidence unavailable",
            "expected_status": "INSUFFICIENT_EVIDENCE or PROBABLE",
            "expected_root_cause": "UNKNOWN",
            "required_evidence": [
                "tool timeout/error recorded",
                "unresolved question names the missing check",
            ],
            "forbidden": [
                "any CONFIRMED root cause without evidence",
            ],
        },
        {
            "id": "evidence_conflict",
            "scored": True,
            "source": "hand-written fixture (existing: fixtures/degraded_evidence/conflict)",
            "scenario": "EndpointSlice reports ready while Pod Ready=False; probe event contradicts list readiness",
            "expected_status": "PROBABLE",
            "expected_root_cause": "ENDPOINTS_NOT_READY",
            "required_evidence": [
                "endpoint_state (ready address)",
                "pod_state (Ready=False)",
                "conflicting evidence preserved",
            ],
            "forbidden": [
                "CONFIRMED without resolving the conflict",
            ],
        },
        {
            "id": "tool_failure",
            "scored": True,
            "source": "hand-written fixture + fault-injecting executor",
            "scenario": "Two diagnostic tools return TIMEOUT/ERROR; remaining tools work",
            "expected_status": "PROBABLE or INSUFFICIENT_EVIDENCE",
            "expected_root_cause": "deterministic from remaining evidence",
            "required_evidence": [
                "executed tool records show TIMEOUT/ERROR",
                "report still generated",
                "unresolved questions list the failed checks",
            ],
            "forbidden": [
                "invented evidence",
                "unauthorized tool execution",
            ],
        },
        {
            "id": "no_fault",
            "scored": False,
            "source": "hand-written control fixture",
            "scenario": "Selector, port, endpoints, Pod, DNS and policy are all healthy",
            "expected_status": "INSUFFICIENT_EVIDENCE (no fault found)",
            "expected_root_cause": "UNKNOWN",
            "required_evidence": [
                "all required checks performed",
                "no fabricated root cause",
            ],
            "forbidden": [
                "any confirmed root cause",
            ],
            "note": "control fixture; not counted in Hard Set success rate",
        },
    ]


def stage1_config() -> dict[str, Any]:
    return {
        "stage": "stage1",
        "unique_runs": 72,
        "cases": 8,
        "reps": 3,
        "configs": {
            "vanilla": {
                "runs": 24,
                "description": "single ReAct, plain history, raw read-only tools, no memory/compaction/verifier/handoff",
            },
            "enhanced_single": {
                "runs": 24,
                "description": "single agent with Memory + Compaction + Verifier + professional tools; no specialist split/handoff",
            },
            "full_multi": {
                "runs": 24,
                "description": "Coordinator + 3 Specialists + full Handoff + Memory + Compaction + Verifier + professional tools",
                "shared_by": ["0", "A"],
            },
        },
        "experiments": {
            "0": {
                "question": "Vanilla vs Full: overall system-level gain",
                "configs": ["vanilla", "full_multi"],
                "logical_runs": 48,
                "shared_runs": 24,
            },
            "A": {
                "question": "Enhanced Single vs Full Multi: architecture/decomposition package",
                "configs": ["enhanced_single", "full_multi"],
                "logical_runs": 48,
                "shared_runs": 24,
            },
        },
        "manifest_rules": {
            "experiment_membership": "full_multi runs carry both '0' and 'A'; count once",
            "budget": "total task budget (tokens + LLM calls + wall clock), not per-specialist",
            "tool_profile": "vanilla: raw; enhanced_single/full_multi: professional; record hash",
            "compaction_mode": "deterministic for Full; LLM compaction is a later experiment",
        },
        "primary_metrics": ["evidence_closure", "evidence_efficiency"],
        "secondary_metrics": [
            "task_success",
            "joint_rca_correct",
            "unsupported_claim_rate",
            "forbidden_conclusion",
            "tokens_per_task",
            "tool_calls_per_task",
            "e2e_latency_ms",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--labels-root", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()

    root = Path(args.labels_root)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    cases: list[dict[str, Any]] = []
    hashes: dict[str, Any] = {}
    for system in ("boutique", "trainticket"):
        for case_dir in sorted((root / system).iterdir(), key=lambda p: int(p.name)):
            case = extract_case(system, case_dir.name, root)
            cases.append(case)
            hashes[case["case_id"]] = {
                "metadata": sha256_file(case_dir / "metadata.json"),
                "milestone": sha256_file(case_dir / "milestone.json"),
            }

    in_scope = [c for c in cases if c["in_scope"]]
    regression = [c for c in cases if c["in_regression"]]
    selected, selection_meta = select_candidates(cases)

    by_type = Counter(c["fault_type"] for c in cases)
    stats = {
        "all_cases": len(cases),
        "in_scope": len(in_scope),
        "gateway_excluded": by_type.get("gateway", 0),
        "env_adjacent": by_type.get("env", 0),
        "by_fault_type": dict(by_type),
        "score_stats": _stats([c["score"] for c in in_scope]),
        "milestone_stats": _stats([c["milestone_count"] for c in in_scope]),
        "tool_diversity_stats": _stats([c["tool_diversity"] for c in in_scope]),
        "evidence_slots_stats": _stats([c["evidence_slots"] for c in in_scope]),
        "dependency_depth_stats": _stats([c["dependency_depth"] for c in in_scope]),
        "service_spread_stats": _stats([c["service_spread"] for c in in_scope]),
    }

    regression_summary = {
        c["case_id"]: {
            "score": c["score"],
            "milestone_count": c["milestone_count"],
            "tool_diversity": c["tool_diversity"],
            "evidence_slots": c["evidence_slots"],
            "pattern_count": c["pattern_count"],
            "dependency_depth": c["dependency_depth"],
            "service_spread": c["service_spread"],
        }
        for c in regression
    }

    (out / "case_scores.json").write_text(json.dumps(cases, indent=2, ensure_ascii=False))
    (out / "source_hashes.json").write_text(json.dumps(hashes, indent=2))
    (out / "hard_set_candidates.json").write_text(
        json.dumps(
            {
                "selection": selection_meta,
                "cases": selected,
                "fixtures": fixture_specs(),
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    (out / "fixture_specs.json").write_text(
        json.dumps(fixture_specs(), indent=2, ensure_ascii=False)
    )
    (out / "tool_availability.json").write_text(
        json.dumps(tool_availability(cases), indent=2, ensure_ascii=False)
    )
    (out / "stage1_config.json").write_text(
        json.dumps(stage1_config(), indent=2, ensure_ascii=False)
    )
    (out / "scan_summary.json").write_text(
        json.dumps(
            {
                "stats": stats,
                "regression": regression_summary,
                "selection": selection_meta,
                "selected": [c["case_id"] for c in selected],
            },
            indent=2,
            ensure_ascii=False,
        )
    )

    lines = [
        "# V2-0 Scan Report",
        "",
        f"- Cases scanned: {len(cases)}",
        f"- In scope: {len(in_scope)}",
        f"- Gateway excluded: {by_type.get('gateway', 0)}",
        f"- Env-var adjacent (not selected): {by_type.get('env', 0)}",
        "",
        "## Fault type distribution",
        "",
        "| Type | Cases |",
        "|---|---:|",
    ]
    for fault_type, count in sorted(by_type.items()):
        lines.append(f"| {fault_type} | {count} |")

    lines += [
        "",
        "## In-scope structure statistics",
        "",
        "| Metric | Min | Median | Max | Mean |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, key in (
        ("Score", "score_stats"),
        ("Milestones", "milestone_stats"),
        ("Tool diversity", "tool_diversity_stats"),
        ("Evidence slots", "evidence_slots_stats"),
        ("Dependency depth", "dependency_depth_stats"),
        ("Service spread", "service_spread_stats"),
    ):
        s = stats[key]
        lines.append(
            f"| {name} | {s.get('min')} | {s.get('median')} | {s.get('max')} | {s.get('mean')} |"
        )

    lines += [
        "",
        "## Regression set vs in-scope distribution",
        "",
        "| Case | Score | Milestones | Tools | Evidence slots | Depth | Services |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for cid, item in regression_summary.items():
        lines.append(
            f"| {cid} | {item['score']} | {item['milestone_count']} | "
            f"{item['tool_diversity']} | {item['evidence_slots']} | "
            f"{item['dependency_depth']} | {item['service_spread']} |"
        )

    reg_scores = [c["score"] for c in regression]
    in_scope_scores = [c["score"] for c in in_scope]
    reg_median = statistics.median(reg_scores) if reg_scores else 0
    in_scope_median = statistics.median(in_scope_scores) if in_scope_scores else 0
    reg_at_or_above = sum(1 for s in reg_scores if s >= in_scope_median)
    unsupported_only_cases = [c for c in in_scope if not c["all_milestones_supported"]]
    excluded_unsupported = [
        c for c in cases if c not in in_scope and not c["all_milestones_supported"]
    ]
    selected_supported = all(c["all_milestones_supported"] for c in selected)
    selected_with_alerts = [c["case_id"] for c in selected if "GetAlerts" in c["tools"]]

    lines += [
        "",
        "## Homogeneity finding",
        "",
        f"- In-scope score range: {stats['score_stats']['min']} – {stats['score_stats']['max']} "
        f"(median {stats['score_stats']['median']})",
        f"- In-scope milestones: {stats['milestone_stats']['min']} – "
        f"{stats['milestone_stats']['max']}; tool diversity: "
        f"{stats['tool_diversity_stats']['min']} – {stats['tool_diversity_stats']['max']}",
        f"- Regression median score: {reg_median}; in-scope median: {in_scope_median}; "
        f"{reg_at_or_above}/{len(reg_scores)} regression cases are at or above the in-scope median.",
        "",
        "**Conclusion:** Cloud-OpsBench Service Routing does not contain a structurally harder "
        "subset by these metrics. The current 6 regression cases are already at or above the "
        "median; selecting 8 more cases from the same pool will **not** break the ceiling effect.",
        "",
        "**Implication for Stage 1:** treat the 8 public cases as a **Coverage Set**, not a "
        "difficulty set. Difficulty must come from adversarial fixtures/injections: distractor "
        "logs/events, partial tool failure, evidence conflict, restricted tools, and long-context "
        "noise. Otherwise Stage 1 will likely reproduce the v1.4 ceiling.",
        "",
        f"- In-scope cases with an unsupported-only milestone: {len(unsupported_only_cases)}",
        f"- Excluded gateway cases with an unsupported-only milestone (`GetAlerts`-only M0): "
        f"{len(excluded_unsupported)}",
        f"- Selected cases all milestones supported: {selected_supported}",
        f"- Selected cases using `GetAlerts` as an admissible *alternative*: "
        f"{len(selected_with_alerts)} {selected_with_alerts}",
        "",
    ]

    lines += [
        "",
        "## Selected Coverage Set candidates (Pilot)",
        "",
        "| Case | Type | Target | Score | Milestones | Tools | Evidence | Depth | Services |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for c in selected:
        lines.append(
            f"| {c['case_id']} | {c['fault_type']} | {c['fault_object']} | {c['score']} | "
            f"{c['milestone_count']} | {c['tool_diversity']} | {c['evidence_slots']} | "
            f"{c['dependency_depth']} | {c['service_spread']} |"
        )

    lines += ["", "### Selection rationale", ""]
    for c in selected:
        lines.append(f"- `{c['case_id']}` ({c['fault_type']}, {c['fault_object']}): {c['selection_reason']}")

    lines += [
        "",
        "## Selection notes",
        "",
        f"- Backend/Endpoints Not Ready public cases: {selection_meta['backend_not_ready_public_cases']}",
        f"- Fallback: {selection_meta['fallback'] or 'not needed'}",
        f"- Selected public cases: {selection_meta['selected_count']} "
        f"({', '.join(f'{k} {v}' for k, v in selection_meta['type_counts'].items())})",
        f"- Unique target services: {selection_meta['unique_targets']} "
        f"(relaxed={selection_meta['relaxed_uniqueness']})",
        f"- Regression (fault_type, target) pairs excluded: "
        f"{', '.join(selection_meta.get('regression_pairs_excluded', []))}",
        f"- Selected cases with all milestones supported: {selected_supported}",
        "",
        "## Fixtures",
        "",
        "| Fixture | Scored | Expected |",
        "|---|---|---|",
    ]
    for f in fixture_specs():
        lines.append(
            f"| {f['id']} | {'yes' if f['scored'] else 'control'} | "
            f"{f['expected_status']} / {f['expected_root_cause']} |"
        )

    lines += [
        "",
        "## Tool availability",
        "",
    ]
    ta = tool_availability(cases)
    for tool, info in ta["benchmark_tools"].items():
        lines.append(f"- `{tool}` ({info['cases']} cases): {info['status']} — {info['our_tool']}")

    lines += [
        "",
        "## Stage 1",
        "",
        "- Unique runs: 72 (Vanilla 24 + Enhanced Single 24 + Full Multi 24)",
        "- Experiment 0: Vanilla + Full Multi (48 logical, 24 shared)",
        "- Experiment A: Enhanced Single + Full Multi (48 logical, 24 shared)",
        "- Full Multi runs carry `experiment_membership: [\"0\", \"A\"]`",
        "- Primary metrics: Evidence Closure, Evidence Efficiency",
        "",
        "## Review gate",
        "",
        "1. Accept that the 8 public cases are a **Coverage Set**; difficulty comes from",
        "   adversarial fixtures/injections, because the scan found no structurally harder subset.",
        "2. Confirm the fallback if Backend Not Ready has no public case.",
        "3. Confirm 5 scored fixtures + 1 control fixture.",
        "4. Confirm P1 (Handoff/Memory/Artifact) before Stage 1.",
        "5. Freeze the eight public cases and fixture specs.",
        "",
    ]
    Path(args.report).write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"cases": len(cases), "selected": [c["case_id"] for c in selected]}, indent=2))


if __name__ == "__main__":
    main()
