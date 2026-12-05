import json

from svc_pathfinder.tools.backends.cloudopsbench import CloudOpsBenchBackend

APP_YAML = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: demo
  namespace: shop
spec:
  template:
    spec:
      dnsPolicy: "None"
      dnsConfig:
        nameservers:
        - 10.255.10.254
      containers:
      - name: server
        ports:
        - containerPort: 3550
---
apiVersion: v1
kind: Service
metadata:
  name: demo
  namespace: shop
spec:
  selector:
    app: demo
  ports:
  - name: grpc
    port: 3550
    targetPort: 8081
"""

PODS_TABLE = """NAME           READY   STATUS    RESTARTS   AGE   LABELS
demo-abc-1     1/1     Running   0          60s   app=demo,pod-template-hash=abc
other-xyz-2    0/1     Running   2          60s   app=other
"""

DESCRIBE_POD = """Name:             demo-abc-1
Namespace:        shop
Labels:           app=demo
                  pod-template-hash=abc
Status:           Running
Containers:
  server:
    Port:           3550/TCP
    Ready:          True
    Restart Count:  0
Events:           <none>
"""

ENDPOINTS_TABLE = """NAME   ENDPOINTS          AGE
demo   10.1.0.5:8081     60s
"""

CONNECTIVITY = """=== Service demo:3550 Connectivity test report ===
Debug Pod test results deployed on worker-01: Connection Failed
Debug Pod test results deployed on worker-02: Connection Failed
"""

# The snapshot's own wording for a reachable target.
CONNECTIVITY_OK = """=== Service demo:8081 Connectivity test report ===
Debug Pod test results deployed on worker-01: demo (10.1.0.5:8081) open
Connection Succeeded
Debug Pod test results deployed on worker-02: demo (10.1.0.5:8081) open
Connection Succeeded
"""


def _backend(tmp_path) -> CloudOpsBenchBackend:
    tool_cache = {
        "collection_timestamp": "2026-01-01T00:00:00Z",
        'GetAppYAML:{"app_name":"demo"}': APP_YAML,
        'GetResources:{"resource_type":"pods","name":"","namespace":"shop","show_labels":true}': PODS_TABLE,
        'DescribeResource:{"resource_type":"pods","name":"demo-abc-1","namespace":"shop"}': DESCRIBE_POD,
        'GetResources:{"resource_type":"endpoints","name":"demo","namespace":"shop"}': ENDPOINTS_TABLE,
        'CheckServiceConnectivity:{"namespace":"shop","service_name":"demo","port":3550}': CONNECTIVITY,
        'CheckServiceConnectivity:{"namespace":"shop","service_name":"demo","port":8081}': CONNECTIVITY_OK,
        'GetErrorLogs:{"namespace":"shop","service_name":"demo"}': {"app": "ERROR connection refused"},
        'GetServiceDependencies:{"service_name":"demo"}': (
            "[Service]: demo\n[Upstream (Called By)]: checkout\n[Downstream (Calls)]: \n"
            "(Leaf Node - No downstream calls)"
        ),
    }
    (tmp_path / "tool_cache.json").write_text(json.dumps(tool_cache))
    return CloudOpsBenchBackend(tmp_path, "test/1")


def test_adapter_parses_service_yaml(tmp_path):
    backend = _backend(tmp_path)
    svc = backend.get_service("shop", "demo")
    assert svc["selector"] == {"app": "demo"}
    assert svc["ports"][0]["port"] == 3550
    assert svc["ports"][0]["targetPort"] == 8081


def test_adapter_parses_pod_table_and_labels(tmp_path):
    backend = _backend(tmp_path)
    pods = backend.list_pods("shop")
    assert len(pods) == 2
    demo = next(p for p in pods if p["name"] == "demo-abc-1")
    assert demo["labels"]["app"] == "demo"
    assert demo["ready"] is True
    assert backend.list_pods("shop", "app=demo")[0]["name"] == "demo-abc-1"


def test_adapter_parses_describe_pod(tmp_path):
    backend = _backend(tmp_path)
    pod = backend.get_pod("shop", "demo-abc-1")
    assert pod["ready"] is True
    assert pod["containerPorts"] == [3550]
    assert pod["labels"]["pod-template-hash"] == "abc"


def test_adapter_parses_endpoints_table(tmp_path):
    backend = _backend(tmp_path)
    eps = backend.list_endpoints("shop", "demo")
    assert eps["addresses"][0]["ip"] == "10.1.0.5"
    assert eps["addresses"][0]["port"] == 8081


def test_adapter_parses_dns_config_and_connectivity(tmp_path):
    backend = _backend(tmp_path)
    cfg = backend.get_dns_config("shop", "demo")
    assert cfg["dnsPolicy"] == "None"
    assert cfg["dnsConfig"]["nameservers"] == ["10.255.10.254"]
    tcp = backend.check_tcp("shop", "other-xyz-2", "demo", 3550)
    assert tcp["result"] == "failed"


def test_adapter_normalizes_fqdn_host(tmp_path):
    backend = _backend(tmp_path)
    tcp = backend.check_tcp("shop", "other-xyz-2", "demo.shop.svc.cluster.local", 3550)
    assert tcp["result"] == "failed"
    logs = backend.get_dns_logs("shop", "demo.shop.svc.cluster.local")
    assert "connection refused" in logs


def test_adapter_parses_dependencies_and_logs(tmp_path):
    backend = _backend(tmp_path)
    deps = backend.get_service_dependencies("shop", "demo")
    assert deps["upstream"] == ["checkout"]
    logs = backend.get_logs("shop", "demo-abc-1")
    assert "connection refused" in logs


def test_adapter_reads_connection_succeeded_as_connected(tmp_path):
    """The snapshot says "Connection Succeeded"; that is not an unknown result."""
    backend = _backend(tmp_path)
    tcp = backend.check_tcp("shop", "other-xyz-2", "demo", 8081)
    assert tcp["result"] == "connected"


def test_adapter_resolves_a_pod_to_its_workload(tmp_path):
    """Agents pass the pod they listed; dnsPolicy and logs are keyed by workload."""
    backend = _backend(tmp_path)
    assert backend.get_dns_config("shop", "demo-abc-1")["dnsPolicy"] == "None"
    assert "connection refused" in backend.get_dns_logs("shop", "demo-abc-1")
