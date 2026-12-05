from pathlib import Path

import svc_pathfinder
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.contracts import AssessDnsArgs
from svc_pathfinder.tools.network import NetAssessDns

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures"


def test_assess_dns_detects_override_and_failure():
    backend = FixtureBackend(FIXTURES / "dev" / "dns_misconfig")
    result = NetAssessDns().run(
        backend,
        AssessDnsArgs(namespace="shop", workload="api-1", host="api", port=8080),
    )
    assert result.status.value == "SUCCESS"
    assert result.data["decision"] == "DNS_MISCONFIGURED"
    assert result.data["dnsPolicy"] == "None"
    assert "10.255.10.254" in str(result.data["nameservers"])
    assert result.data["log_markers"]


def test_assess_dns_does_not_blame_dns_without_override():
    backend = FixtureBackend(FIXTURES / "degraded_evidence" / "conflict")
    result = NetAssessDns().run(
        backend,
        AssessDnsArgs(namespace="shop", workload="checkout-1", host="payments", port=8080),
    )
    assert result.data["decision"] == "DNS_UNLIKELY"
    assert result.data["tcp_result"] == "timeout"


class _DnsBackend:
    """A backend that returns exactly the DNS inputs a test sets."""

    source = "test"
    timestamp = "2026-01-01T00:00:00Z"

    def __init__(self, *, config, tcp, host_logs="", workload_logs=""):
        self._config = config
        self._tcp = tcp
        self._host_logs = host_logs
        self._workload_logs = workload_logs

    def get_dns_config(self, namespace, name):
        return self._config

    def check_tcp(self, namespace, from_pod, host, port):
        return {"result": self._tcp}

    def get_dns_logs(self, namespace, name):
        return self._host_logs if name == "backend" else self._workload_logs


def _assess(backend):
    return NetAssessDns().run(
        backend, AssessDnsArgs(namespace="shop", workload="api-1", host="backend", port=8080)
    )


def test_assess_dns_reads_resolution_markers_without_an_override():
    """Resolution failures are DNS evidence even when cluster DNS is not overridden."""
    result = _assess(
        _DnsBackend(
            config={"dnsPolicy": "ClusterFirst"},
            tcp="failed",
            host_logs="ERROR UnknownHostException: backend",
        )
    )
    assert result.status.value == "SUCCESS"
    assert result.data["decision"] == "DNS_SUSPECT"
    assert "unknownhost" in result.data["log_markers"]


def test_assess_dns_reads_resolution_markers_from_the_workload_logs():
    """The workload that fails to resolve is where the error is logged."""
    result = _assess(
        _DnsBackend(
            config={"dnsPolicy": "None", "dnsConfig": {"nameservers": ["10.255.5.254"]}},
            tcp="connected",
            workload_logs="could not resolve backend",
        )
    )
    assert result.data["decision"] == "DNS_MISCONFIGURED"


def test_assess_dns_does_not_read_a_missing_tcp_observation_as_no_fault():
    """A gap in the data is not a clean bill of health."""
    result = _assess(_DnsBackend(config={}, tcp="unknown"))
    assert result.status.value == "UNAVAILABLE"
    assert result.data["decision"] == "UNAVAILABLE"


def test_assess_dns_keeps_no_dns_fault_for_a_clean_target():
    result = _assess(_DnsBackend(config={}, tcp="connected"))
    assert result.status.value == "SUCCESS"
    assert result.data["decision"] == "NO_DNS_FAULT"
