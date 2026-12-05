"""ToolStatus.UNAVAILABLE: a missing capability is not an observation.

A query that runs and comes back empty stays NO_DATA and still produces Evidence
(empty endpoints are evidence). A backend that cannot answer at all returns
UNAVAILABLE, which produces no Evidence and never counts towards closure.
"""

import json
from pathlib import Path

import pytest

import svc_pathfinder
from svc_pathfinder.eval.grader_v2 import (
    ToolObservation,
    compute_required_evidence_closure,
    replay_observations,
    unavailable_evidence_ids,
)
from svc_pathfinder.runtime.guardrails import (
    CapabilityRegistry,
    RepeatedCallGuard,
    RunBudget,
    ToolExecutor,
    ToolGuard,
)
from svc_pathfinder.runtime.schema import EvidenceKind, ToolStatus, TraceStep
from svc_pathfinder.tools.backends.cloudopsbench import CloudOpsBenchBackend
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.contracts import (
    AssessDnsArgs,
    DnsLookupArgs,
    GetDnsConfigArgs,
    GetEventsArgs,
    ListEndpointsArgs,
)
from svc_pathfinder.tools.network import NetAssessDns, NetDnsLookup
from svc_pathfinder.tools.registry import build_registry
from svc_pathfinder.tools.workload import WlGetEvents
from tests.test_grader_v2 import _evidence, _report

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures"
LOOKUP = DnsLookupArgs(namespace="shop", from_pod="checkout-1", host="payments")


def _snapshot(tmp_path: Path) -> CloudOpsBenchBackend:
    """A Cloud-OpsBench snapshot with no cached output at all."""
    case = tmp_path / "benchmark" / "test" / "service" / "1"
    case.mkdir(parents=True)
    (case / "tool_cache.json").write_text(json.dumps({"collection_timestamp": "t"}))
    return CloudOpsBenchBackend(case, "test/service/1")


class _TcpBackend:
    """Duck-typed backend with DNS config and logs but a chosen TCP answer."""

    source = "test"
    timestamp = "t"

    def __init__(self, tcp_result: str) -> None:
        self.tcp_result = tcp_result

    def get_dns_config(self, namespace, name):
        return {"dnsPolicy": "ClusterFirst", "dnsConfig": {}}

    def check_tcp(self, namespace, from_pod, host, port):
        return {"result": self.tcp_result}

    def get_dns_logs(self, namespace, query_name, since_seconds=900):
        return ""


def test_dns_lookup_is_unavailable_when_the_backend_cannot_query(tmp_path):
    result = NetDnsLookup().run(_snapshot(tmp_path), LOOKUP)
    assert result.status == ToolStatus.UNAVAILABLE
    assert result.error_code == "NO_TOOL"
    assert "not a resolution result" in result.summary
    assert result.data["result"] == "NO_TOOL"


def test_dns_lookup_distinguishes_no_tool_from_a_real_answer():
    backend = FixtureBackend(FIXTURES / "dev" / "dns_misconfig")
    # The fixture itself models "this cluster view has no DNS query tool".
    modelled = NetDnsLookup().run(
        backend, DnsLookupArgs(namespace="shop", from_pod="client-1", host="api")
    )
    assert modelled.status == ToolStatus.UNAVAILABLE

    missing = NetDnsLookup().run(
        backend, DnsLookupArgs(namespace="shop", from_pod="client-1", host="nothing")
    )
    assert missing.status == ToolStatus.UNAVAILABLE

    backend.objects["dns"].append({"from": "client-1", "host": "payments", "result": "NXDOMAIN"})
    answered = NetDnsLookup().run(
        backend, DnsLookupArgs(namespace="shop", from_pod="client-1", host="payments")
    )
    assert answered.status == ToolStatus.SUCCESS
    assert answered.data["result"] == "NXDOMAIN"


def test_events_are_unavailable_on_snapshot_and_empty_on_a_real_backend(tmp_path):
    args = GetEventsArgs(namespace="shop", kind="Pod", name="payments-1")
    assert WlGetEvents().run(_snapshot(tmp_path), args).status == ToolStatus.UNAVAILABLE

    empty = WlGetEvents().run(FixtureBackend(FIXTURES / "dev" / "selector_mismatch"), args)
    assert empty.status == ToolStatus.NO_DATA  # a real "no events" observation
    assert empty.data == []

    ready = FIXTURES / "v2" / "backend_not_ready"
    event = json.loads((ready / "objects.json").read_text())["events"][0]
    found = WlGetEvents().run(
        FixtureBackend(ready),
        GetEventsArgs(namespace="shop", kind=event["kind"], name=event["name"]),
    )
    assert found.status == ToolStatus.SUCCESS


@pytest.mark.parametrize("tcp_result", ["NO_TOOL", "NO_DATA"])
def test_dns_assessment_without_connectivity_data_is_unavailable(tcp_result):
    args = AssessDnsArgs(namespace="shop", workload="payments", host="payments", port=8080)
    result = NetAssessDns().run(_TcpBackend(tcp_result), args)
    assert result.status == ToolStatus.UNAVAILABLE
    assert result.data["decision"] == "UNAVAILABLE"
    # A "NO_DNS_FAULT" verdict must not be manufactured from missing data.
    assert "NO_DNS_FAULT" not in result.summary


def test_dns_assessment_still_decides_when_connectivity_is_observed():
    args = AssessDnsArgs(namespace="shop", workload="payments", host="payments", port=8080)
    result = NetAssessDns().run(_TcpBackend("failed"), args)
    assert result.status == ToolStatus.SUCCESS
    assert result.data["decision"] == "DNS_UNLIKELY"


def _executor(backend, allowed: dict[str, set[str]], profile: str = "professional") -> ToolExecutor:
    registry = build_registry(profile)
    guard = ToolGuard(CapabilityRegistry(allowed), registry, incident_namespace="shop")
    budget = RunBudget(
        max_steps=8,
        max_tool_calls=18,
        max_input_tokens=100_000,
        max_output_tokens=10_000,
        wall_clock_seconds=90,
    )
    return ToolExecutor(backend, registry, guard, budget, RepeatedCallGuard())


@pytest.mark.asyncio
async def test_unavailable_call_creates_no_evidence_but_an_empty_answer_does(tmp_path):
    lookup = await _executor(_snapshot(tmp_path), {"dns_network": {"net_dns_lookup"}}).execute(
        "dns_network", "net_dns_lookup", LOOKUP.model_dump()
    )
    assert lookup.record.executed is True
    assert lookup.record.status == ToolStatus.UNAVAILABLE
    assert lookup.evidence is None
    assert lookup.record.evidence_ids == []

    # Empty endpoints are the key observation of a selector mismatch: keep them.
    endpoints = await _executor(
        FixtureBackend(FIXTURES / "dev" / "selector_mismatch"),
        {"service_config": {"svc_list_endpoints"}},
    ).execute(
        "service_config",
        "svc_list_endpoints",
        ListEndpointsArgs(namespace="shop", service="payments").model_dump(),
    )
    assert endpoints.record.status == ToolStatus.NO_DATA
    assert endpoints.evidence is not None
    assert endpoints.evidence.kind == EvidenceKind.ENDPOINT_STATE


def test_unavailable_evidence_is_excluded_from_required_closure():
    report = _report(cited=["ev-1", "ev-2"])
    index = {
        "ev-1": _evidence("ev-1", EvidenceKind.DNS),
        "ev-2": _evidence("ev-2", EvidenceKind.POD_STATE),
    }
    case = {
        "root_cause": "DNS_RESOLUTION_FAILURE",
        "required_evidence": [{"kind": "dns"}, {"kind": "pod_state"}],
    }
    kept = compute_required_evidence_closure(report, case, index)
    assert kept["required_evidence_closure"] == 1
    assert kept["excluded_unavailable_cited"] == []

    excluded = compute_required_evidence_closure(report, case, index, {"ev-1"})
    assert excluded["required_evidence_closure"] == 0
    assert excluded["required_evidence_missing"] == [
        {"kind": "dns", "required": 1, "cited": 0, "descriptions": [""]}
    ]
    assert excluded["excluded_unavailable_cited"] == ["ev-1"]
    assert excluded["minimal_evidence_closure"] == 0


def test_unavailable_ids_come_from_observations():
    observations = [
        ToolObservation(
            call_index=1,
            agent="dns_network",
            tool="net_dns_lookup",
            arguments={},
            status=ToolStatus.UNAVAILABLE,
            executed=True,
            evidence_ids=["ev-dns_network-001"],
        ),
        ToolObservation(
            call_index=2,
            agent="dns_network",
            tool="net_get_dns_config",
            arguments={},
            status=ToolStatus.NO_DATA,
            executed=True,
            evidence_ids=["ev-dns_network-002"],
        ),
    ]
    assert unavailable_evidence_ids(observations) == {"ev-dns_network-001"}


def test_replay_relabels_calls_that_are_unavailable_today(tmp_path):
    # A v1.x run recorded this lookup as NO_DATA and kept its evidence id.
    _snapshot(tmp_path)
    report = _report(cited=[])
    report.investigation_trace = [
        TraceStep(
            seq=1,
            agent="dns_network",
            action="net_dns_lookup({'namespace': 'shop', 'from_pod': 'a', 'host': 'b'})",
            detail="NO_DATA",
            evidence_ids=["ev-dns_network-001"],
        )
    ]
    observations = replay_observations(report, tmp_path, "test/service/1")
    assert observations[0].status == ToolStatus.UNAVAILABLE
    assert observations[0].executed is True
    assert observations[0].output_text == ""
    assert unavailable_evidence_ids(observations) == {"ev-dns_network-001"}


@pytest.mark.asyncio
async def test_dns_config_is_dns_evidence_in_the_raw_and_the_professional_registry():
    """dnsPolicy and nameservers are a DNS observation, not pod state.

    They are the only DNS evidence a profile without net_assess_dns can collect
    on a backend that has no DNS query tool, so a DNS case stays reachable for
    the Vanilla baseline.
    """
    backend = FixtureBackend(FIXTURES / "dev" / "dns_misconfig")
    args = GetDnsConfigArgs(namespace="shop", name="api-1")
    for profile, agent in (("raw", "vanilla_agent"), ("professional", "dns_network")):
        call = await _executor(backend, {agent: {"net_get_dns_config"}}, profile).execute(
            agent, "net_get_dns_config", args.model_dump()
        )
        assert call.record.status == ToolStatus.SUCCESS
        assert call.evidence is not None
        assert call.evidence.kind == EvidenceKind.DNS
        assert "nameservers=['10.255.10.254']" in call.evidence.summary


@pytest.mark.asyncio
async def test_no_explicit_dns_config_is_an_observation_not_a_missing_capability(tmp_path):
    call = await _executor(_snapshot(tmp_path), {"vanilla_agent": {"net_get_dns_config"}}).execute(
        "vanilla_agent",
        "net_get_dns_config",
        GetDnsConfigArgs(namespace="shop", name="payments-1").model_dump(),
    )
    # The query ran and found no dnsConfig override: NO_DATA, still DNS evidence.
    assert call.record.status == ToolStatus.NO_DATA
    assert call.evidence is not None
    assert call.evidence.kind == EvidenceKind.DNS


def test_snapshot_backend_declares_the_tools_it_cannot_answer(tmp_path):
    backend = _snapshot(tmp_path)
    assert backend.unsupported_tools() == {"net_dns_lookup", "wl_get_events"}
    lookup = NetDnsLookup().run(backend, LOOKUP)
    events = WlGetEvents().run(backend, GetEventsArgs(namespace="shop", kind="Pod", name="x"))
    assert {lookup.status, events.status} == {ToolStatus.UNAVAILABLE}
