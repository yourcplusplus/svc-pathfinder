from pathlib import Path

import svc_pathfinder
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.contracts import (
    GetServiceArgs,
    ListEndpointsArgs,
    MatchSelectorArgs,
)
from svc_pathfinder.tools.service import (
    SvcGetService,
    SvcListEndpoints,
    SvcMatchSelector,
    selector_matches,
)

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures" / "dev"


def test_selector_matches_is_exact():
    assert selector_matches({"app": "payments"}, {"app": "payments"})
    assert not selector_matches({"app": "payments"}, {"app": "payment"})
    assert not selector_matches({}, {"app": "payments"})


def test_get_service_reports_ports_and_selector():
    backend = FixtureBackend(FIXTURES / "selector_mismatch")
    result = SvcGetService().run(backend, GetServiceArgs(namespace="shop", name="payments"))
    assert result.status.value == "SUCCESS"
    assert "app=payments" in result.summary
    assert "8080->8080/TCP" in result.summary
    assert result.resource.name == "payments"


def test_list_endpoints_reports_none():
    backend = FixtureBackend(FIXTURES / "selector_mismatch")
    result = SvcListEndpoints().run(
        backend, ListEndpointsArgs(namespace="shop", service="payments")
    )
    assert result.status.value == "NO_DATA"
    assert "no addresses" in result.summary


def test_match_selector_finds_no_match():
    backend = FixtureBackend(FIXTURES / "selector_mismatch")
    result = SvcMatchSelector().run(
        backend, MatchSelectorArgs(namespace="shop", service="payments")
    )
    assert result.status.value == "SUCCESS"
    assert result.data["matched_pods"] == []
    assert result.data["unmatched_reason"]
    assert "0/2 pods" in result.summary
