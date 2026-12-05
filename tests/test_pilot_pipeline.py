"""End-to-end pipeline check on the six real Cloud-OpsBench snapshots.

This uses a deterministic oracle instead of a model, so it validates the runtime
and the adapter, not model reasoning. The real model run is the 24-run experiment.
"""

import json
from pathlib import Path

import pytest

from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.eval.grader import grade_run
from svc_pathfinder.orchestrator.coordinator import Coordinator
from svc_pathfinder.runtime.loop import LLMResponse, LLMToolCall, ScriptedLLM
from svc_pathfinder.runtime.schema import (
    EvidenceKind,
    HandoffPacket,
    Provenance,
    ReportStatus,
    ResourceRef,
    SpecialistTask,
)
from svc_pathfinder.tools.backends.cloudopsbench import CloudOpsBenchBackend
from svc_pathfinder.tools.registry import build_registry

DATASET = Path("/home/haoliang26/projects/refs/Cloud-OpsBench-pilot")
MANIFEST = Path("src/svc_pathfinder/eval/cases/pilot.json")
pytestmark = pytest.mark.skipif(not DATASET.exists(), reason="local pilot snapshot not present")


def _case(case_key: str) -> dict:
    manifest = json.loads(MANIFEST.read_text())
    return next(c for c in manifest["cases"] if c["id"] == case_key)


def _task(case: dict) -> SpecialistTask:
    metadata = json.loads((DATASET / "benchmark" / case["case_id"] / "metadata.json").read_text())
    return SpecialistTask(
        incident_id=case["case_id"],
        namespace=metadata.get("namespace", case["namespace"]),
        symptom=metadata.get("query", case["query"]),
        target=ResourceRef(
            kind="Service", namespace=case["namespace"], name=case["target_service"]
        ),
        handoff=HandoffPacket(
            objective=metadata.get("query", case["query"]),
            context_digest=f"objective: {metadata.get('query', case['query'])}",
            token_estimate=10,
        ),
    )


def _final(category: str, ids: list[str], confidence: float = 0.93) -> LLMResponse:
    return LLMResponse(
        content=json.dumps(
            {
                "status": "SUCCESS",
                "findings": [
                    {
                        "hypothesis": category,
                        "confidence": confidence,
                        "explanation": f"{category} supported by {', '.join(ids)}",
                        "evidence_ids": ids,
                    }
                ],
                "open_questions": [],
                "contradictions": [],
            }
        )
    )


def _no_findings() -> LLMResponse:
    return LLMResponse(
        content=json.dumps(
            {"status": "SUCCESS", "findings": [], "open_questions": [], "contradictions": []}
        )
    )


def _call(tool: str, **arguments) -> LLMToolCall:
    return LLMToolCall(id=f"t-{tool}-{len(arguments)}", name=tool, arguments=arguments)


def _service_selector(ns: str, svc: str) -> list[LLMResponse]:
    return [
        LLMResponse(
            tool_calls=[
                _call("svc_get_service", namespace=ns, name=svc),
                _call("svc_match_selector", namespace=ns, service=svc),
                _call("svc_list_endpoints", namespace=ns, service=svc),
            ]
        ),
        _final(
            "SERVICE_SELECTOR_MISMATCH",
            ["ev-service_config-001", "ev-service_config-002", "ev-service_config-003"],
        ),
    ]


def _service_port(ns: str, svc: str) -> list[LLMResponse]:
    return [
        LLMResponse(
            tool_calls=[
                _call("svc_get_service", namespace=ns, name=svc),
                _call("svc_get_app_yaml", namespace=ns, name=svc),
                _call("svc_list_endpoints", namespace=ns, service=svc),
            ]
        ),
        _final(
            "SERVICE_PORT_MISMATCH",
            ["ev-service_config-001", "ev-service_config-002", "ev-service_config-003"],
        ),
    ]


def _service_protocol(ns: str, svc: str) -> list[LLMResponse]:
    return [
        LLMResponse(
            tool_calls=[
                _call("svc_get_service", namespace=ns, name=svc),
                _call("svc_get_app_yaml", namespace=ns, name=svc),
            ]
        ),
        _final("SERVICE_PROTOCOL_MISMATCH", ["ev-service_config-001", "ev-service_config-002"]),
    ]


def _backend_log_only(ns: str, svc: str) -> list[LLMResponse]:
    return [
        LLMResponse(tool_calls=[_call("wl_get_logs", namespace=ns, pod=svc, tail_lines=50)]),
        _no_findings(),
    ]


def _backend_pod_state(ns: str) -> list[LLMResponse]:
    """Pod state is the backend specialist's evidence; the DNS agent has no tool for it."""
    return [
        LLMResponse(tool_calls=[_call("wl_list_pods", namespace=ns)]),
        _no_findings(),
    ]


def _dns(ns: str, svc: str, port: int) -> list[LLMResponse]:
    return [
        LLMResponse(
            tool_calls=[
                _call("net_dns_lookup", namespace=ns, from_pod="probe", host=svc),
                _call("net_get_dns_config", namespace=ns, name=svc),
                _call("net_check_tcp", namespace=ns, from_pod="probe", host=svc, port=port),
                _call("net_get_dns_logs", namespace=ns, query_name=svc),
                _call(
                    "net_assess_dns",
                    namespace=ns,
                    workload=svc,
                    host=svc,
                    port=port,
                ),
            ]
        ),
        _final(
            "DNS_RESOLUTION_FAILURE",
            [
                "ev-dns_network-001",
                "ev-dns_network-002",
                "ev-dns_network-003",
                "ev-dns_network-004",
                "ev-dns_network-005",
            ],
            confidence=0.9,
        ),
    ]


SCRIPTS = {
    "C1": (("boutique", "checkoutservice"), "selector"),
    "C2": (("boutique", "redis-cart"), "selector"),
    "C3": (("boutique", "productcatalogservice"), "port"),
    "C4": (("boutique", "adservice"), "protocol"),
    "C5": (("train-ticket", "ts-basic-service"), "dns"),
    "C6": (("boutique", "currencyservice"), "port"),
}


def _responses(kind: str, ns: str, svc: str) -> list[LLMResponse]:
    if kind == "selector":
        return _service_selector(ns, svc) + [_no_findings()]
    if kind == "port":
        return _service_port(ns, svc) + [_no_findings()]
    if kind == "protocol":
        return _service_protocol(ns, svc) + _backend_log_only(ns, svc)
    if kind == "dns":
        return [_no_findings()] + _backend_pod_state(ns) + _dns(ns, svc, 15680)
    raise ValueError(kind)


@pytest.mark.asyncio
@pytest.mark.parametrize("case_key", ["C1", "C2", "C3", "C4", "C5", "C6"])
async def test_pipeline_on_real_snapshot(case_key):
    case = _case(case_key)
    (ns, svc), kind = SCRIPTS[case_key]
    backend = CloudOpsBenchBackend(DATASET / "benchmark" / case["case_id"], case["case_id"])
    llm = ScriptedLLM(_responses(kind, ns, svc))
    kinds = {EvidenceKind(item["kind"]) for item in case["required_evidence"]}
    coordinator = Coordinator(
        llm=llm,
        backend=backend,
        registry=build_registry(),
        config=RuntimeConfig(),
        extra_supporting_kinds=kinds,
    )
    provenance = Provenance(
        case_id=case["case_id"],
        run_id=f"oracle-{case_key.lower()}",
        tool_backend="cloudopsbench-snapshot",
        model_id="oracle",
    )
    run = await coordinator.run(_task(case), provenance)
    grade = grade_run(run, case, run_id=f"oracle-{case_key.lower()}", architecture="multi")

    assert run.report.status == ReportStatus.CONFIRMED, (case_key, run.report)
    assert run.report.root_cause.category.value == case["root_cause"]
    assert grade["domain"]["task_success"] == 1, (case_key, grade)
    assert grade["domain"]["forbidden_conclusion"] == 0
    assert grade["runtime"]["unauthorized"]["executed"] == 0
    assert grade["failure_class"] is None
