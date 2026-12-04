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
