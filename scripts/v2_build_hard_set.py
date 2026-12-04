#!/usr/bin/env python3
"""Build the frozen Coverage Set case manifest from local labels and hashes.

Raw snapshots stay under refs/; this script writes only labels, hashes and the
case manifest into the repository.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path("/home/haoliang26/projects/refs/Cloud-OpsBench-hard")
CANDIDATES = Path("eval/v2/hard_set_candidates.json")
OUT = Path("eval/cases/hard.json")
SHA_FILE = Path("eval/cases/hard.sha256")
HASHES = Path("eval/v2/hard_set_hashes.json")
DATASET_COMMIT = "a38ef39616e1d1dfaa497948eb140ce5d58223cc"

ROOT_CAUSE = {
    "service_selector_mismatch": "SERVICE_SELECTOR_MISMATCH",
    "service_port_mapping_mismatch": "SERVICE_PORT_MISMATCH",
    "service_protocol_mismatch": "SERVICE_PROTOCOL_MISMATCH",
    "service_dns_resolution_failure": "DNS_RESOLUTION_FAILURE",
}

REQUIRED_EVIDENCE = {
    "service_selector_mismatch": [
        {"kind": "service_config", "description": "Service selector"},
        {"kind": "service_config", "description": "backend Pod labels and selector match"},
        {"kind": "endpoint_state", "description": "EndpointSlice ready addresses"},
        {"kind": "log", "description": "caller connection error"},
    ],
    "service_port_mapping_mismatch": [
        {"kind": "service_config", "description": "Service port and targetPort"},
        {"kind": "service_config", "description": "backend containerPort / endpoint port"},
        {"kind": "endpoint_state", "description": "EndpointSlice ready addresses"},
        {"kind": "log", "description": "caller connection error"},
    ],
    "service_protocol_mismatch": [
        {"kind": "service_config", "description": "Service protocol and appProtocol"},
        {"kind": "service_config", "description": "backend protocol / probe protocol"},
        {"kind": "log", "description": "caller connection error"},
    ],
    "service_dns_resolution_failure": [
        {"kind": "dns", "description": "DNS config / assessment"},
        {"kind": "pod_state", "description": "Pod dnsPolicy and dnsConfig"},
        {"kind": "connectivity", "description": "TCP connectivity failure"},
        {"kind": "log", "description": "resolution / registration error"},
    ],
}

EXPECTED_TOOLS = {
    "service_selector_mismatch": [
        "svc_get_service",
        "svc_get_app_yaml",
        "svc_list_endpoints",
    ],
    "service_port_mapping_mismatch": [
        "svc_get_service",
        "svc_get_app_yaml",
        "svc_list_endpoints",
    ],
    "service_protocol_mismatch": ["svc_get_service", "svc_get_app_yaml"],
    "service_dns_resolution_failure": [
        "net_get_dns_config",
        "net_check_tcp",
        "net_get_dns_logs",
        "net_assess_dns",
    ],
}

ALL_CATEGORIES = [
    "SERVICE_SELECTOR_MISMATCH",
    "SERVICE_PORT_MISMATCH",
    "SERVICE_PROTOCOL_MISMATCH",
    "ENDPOINTS_NOT_READY",
    "DNS_RESOLUTION_FAILURE",
    "NETWORK_POLICY_DENY",
    "CLIENT_ADDRESS_MISCONFIG",
]


def sha256(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def main() -> None:
    candidates = json.loads(CANDIDATES.read_text())
    selected = candidates["cases"]
    if len(selected) != 8:
        raise SystemExit(f"expected 8 selected cases, got {len(selected)}")

    cases = []
    hashes: dict[str, dict[str, str | None]] = {}
    for index, candidate in enumerate(selected, start=1):
        case_id = candidate["case_id"]
        benchmark = ROOT / "benchmark" / case_id
        metadata_path = benchmark / "metadata.json"
        tool_cache = benchmark / "tool_cache.json"
        k8s_states = benchmark / "raw_data" / "k8s_states.json"
        milestone_path = ROOT / "process-label" / case_id / "milestone.json"
        missing = [
            str(path)
            for path in (metadata_path, tool_cache, milestone_path)
            if not path.is_file()
        ]
        if missing:
            raise SystemExit("missing coverage data: " + ", ".join(missing))

        metadata = json.loads(metadata_path.read_text())
        milestone = json.loads(milestone_path.read_text())
        root_cause = milestone["result"]["root_cause"]
        if root_cause not in ROOT_CAUSE:
            raise SystemExit(f"unknown root cause {root_cause!r} for {case_id}")
        category = ROOT_CAUSE[root_cause]
        fault_object = milestone["result"]["fault_object"]
        target_service = fault_object.removeprefix("app/")
        required = REQUIRED_EVIDENCE[root_cause]
        forbidden = [item for item in ALL_CATEGORIES if item != category]
        case = {
            "id": f"H{index}",
            "case_id": case_id,
            "system": candidate["system"],
            "namespace": metadata.get("namespace", candidate["namespace"]),
            "query": metadata.get("query", candidate["query"]),
            "target_service": target_service,
            "source_pod": None,
            "fault_object": fault_object,
            "fault_type": candidate["fault_type"],
            "root_cause": category,
            "required_evidence": required,
            "expected_tools": EXPECTED_TOOLS[root_cause],
            "forbidden_conclusions": forbidden,
            "acceptable_status": ["CONFIRMED", "PROBABLE"],
            "case_scores": {
                "score": candidate["score"],
                "milestones": candidate["milestone_count"],
                "tool_diversity": candidate["tool_diversity"],
                "evidence_slots": candidate["evidence_slots"],
                "pattern_count": candidate["pattern_count"],
                "dependency_depth": candidate["dependency_depth"],
                "service_spread": candidate["service_spread"],
                "selection_reason": candidate["selection_reason"],
            },
            "label_sha256": sha256(milestone_path),
            "metadata_sha256": sha256(metadata_path),
        }
        cases.append(case)
        hashes[case_id] = {
            "metadata": sha256(metadata_path),
            "tool_cache": sha256(tool_cache),
            "k8s_states": sha256(k8s_states),
            "process_label": sha256(milestone_path),
        }

    manifest = {
        "version": "coverage-set-v2",
        "frozen": True,
        "dataset": {
            "repo": "LLM4Ops/Cloud-OpsBench",
            "commit": DATASET_COMMIT,
            "root": str(ROOT),
            "note": "Raw snapshots are local-only and not redistributed.",
        },
        "selection_source": str(CANDIDATES),
        "single_agent_subset": [],
        "cases": cases,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    digest = sha256(OUT)
    SHA_FILE.write_text(f"{digest}  hard.json\n")
    HASHES.write_text(
        json.dumps(
            {
                "hard_json_sha256": digest,
                "dataset_commit": DATASET_COMMIT,
                "cases": hashes,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    )
    print(
        json.dumps(
            {
                "cases": len(cases),
                "hard_json_sha256": digest,
                "tool_cache": sum(1 for h in hashes.values() if h["tool_cache"]),
                "k8s_states": sum(1 for h in hashes.values() if h["k8s_states"]),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
