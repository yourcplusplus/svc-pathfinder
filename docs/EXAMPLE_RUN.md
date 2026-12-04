# Example run — multi-c5-r1

- Case: `trainticket/service/21` (C5, multi)
- Model: `deepseek-chat`
- Tool backend: `cloudopsbench-snapshot`
- Report status: **CONFIRMED**
- Task success: 1
- Root cause: `DNS_RESOLUTION_FAILURE`
- Confidence: 0.75
- Tokens: 41691 | LLM calls: 13 | Duration: 10958 ms

## Incident

Partial Service Unreachability. (target Service/ts-basic-service)

## Root cause

The ts-basic-service Pod runs with dnsPolicy=None and a hand-pinned dnsConfig nameserver of 10.255.10.254, which replaces the cluster DNS resolver entirely (ev-dns_network-002). With that override the Pod cannot resolve cluster-internal names such as the Nacos headless endpoints (nacos-0/1/2.nacos-headless.train-ticket.svc.cluster.local:8848) needed for service registration, and its logs show 'nacos registry, ts-basic-service register failed' with 'NacosException: Client not connected, current status:STARTING' (ev-dns_network-005). Because the instance never registers, callers resolving ts-basic-service get no healthy endpoint, and TCP from ts-travel-service to ts-basic-service:15680 fails on all three workers (worker-01/02/03) (ev-dns_network-004). The deterministic net_assess_dns returned DNS_MISCONFIGURED based on dnsPolicy=None nameservers=['10.255.10.254'] overriding cluster DNS, failed TCP to port 15680, and the nacos/'client not connected'/'register failed' log markers (ev-dns_network-006). The direct lookup tool was unavailable (NO_TOOL, not a resolution result) (ev-dns_network-003), so the conclusion rests on the dnsConfig override plus registration-failure logs rather than a direct NXDOMAIN/SERVFAIL observation, hence moderate confidence.

## Supporting evidence

| Evidence | Summary |
|---|---|
| `ev-dns_network-002` | train-ticket/ts-basic-service dnsPolicy=None nameservers=['10.255.10.254'] |
| `ev-dns_network-003` | DNS ts-travel-service -> ts-basic-service: NO_TOOL (snapshot has no DNS query tool; this is not a resolution result) |
| `ev-dns_network-004` | TCP ts-travel-service -> ts-basic-service:15680: failed |
| `ev-dns_network-005` | DNS logs for ts-basic-service: 3 lines |
| `ev-dns_network-006` | DNS assessment ts-basic-service -> ts-basic-service: DNS_MISCONFIGURED; dnsPolicy=None nameservers=['10.255.10.254'] overrides cluster DNS; TCP ts-basic-service:15680 is failed; logs contain ['nacos', 'client not connected', 'register failed'] |
| `ev-backend_workload-001` | 1 pod(s) in train-ticket, 0 ready (selector app=ts-basic-service) |
| `ev-backend_workload-002` | Pod train-ticket/ts-basic-service-76b4574cb-ttvb6 phase=Running ready=True restarts=0 |
| `ev-backend_workload-003` | Pod train-ticket/ts-basic-service-76b4574cb-ttvb6 ready=True |
| `ev-backend_workload-005` | logs train-ticket/ts-basic-service-76b4574cb-ttvb6: 6 lines, 3 error-like \| ["2026-03-17 03:45:57.361 ERROR 1 --- [           main] c.a.c.n.registry.NacosServiceRegistry    : nacos registry, ts-basic-service register failed...NacosRegis |

## Analyst notes

- The Service selector and port mapping are correct and the selector matches a live Pod, yet the EndpointSlice reports that same address as not ready — so the failure is readiness-gated, not a Service configuration mismatch.
- The Pod carries Istio sidecar labels (security.istio.io/tlsMode=istio, service.istio.io/canonical-name=ts-basic-service) while the Service is a plain ClusterIP with no mesh port naming convention beyond 'http'; if mTLS or sidecar interception is involved, plain TCP reachability checks may behave differently than expected.
- wl_list_pods reported ready=false with restarts=4 for ts-basic-service-76b4574cb-ttvb6, while wl_get_pod and wl_check_readiness both reported ready=true with restarts=0 and no failing probe. The list result appears stale or from a different snapshot; the direct Pod read is treated as authoritative for readiness.
- No Kubernetes events exist for the Pod (0 events, 0 warnings), which is inconsistent with a 4-restart history implied by the list output — further supporting that the list's restart count is stale.
- dnsPolicy=None with a single non-cluster nameserver (10.255.10.254) is inconsistent with a workload that must resolve cluster-internal Nacos headless service names; this is the core misconfiguration.
- The symptom is described as 'Partial Service Unreachability', yet TCP to ts-basic-service:15680 failed from all three probe workers, suggesting broader than partial failure at the network layer.

## Investigation trace

| # | Agent | Action | Result | Evidence |
|---:|---|---|---|---|
| 1 | service_config | `svc_get_service({'namespace': 'train-ticket', 'name': 'ts-basic-service'})` | SUCCESS | `ev-service_config-001` |
| 2 | service_config | `svc_list_endpoints({'namespace': 'train-ticket', 'service': 'ts-basic-service'})` | SUCCESS | `ev-service_config-002` |
| 3 | service_config | `svc_get_app_yaml({'namespace': 'train-ticket', 'name': 'ts-basic-service'})` | SUCCESS | `ev-service_config-003` |
| 4 | service_config | `svc_match_selector({'namespace': 'train-ticket', 'service': 'ts-basic-service'})` | SUCCESS | `ev-service_config-004` |
| 5 | backend_workload | `wl_list_pods({'namespace': 'train-ticket', 'label_selector': 'app=ts-basic-service'})` | SUCCESS | `ev-backend_workload-001` |
| 6 | backend_workload | `wl_get_pod({'namespace': 'train-ticket', 'name': 'ts-basic-service-76b4574cb-ttvb6'})` | SUCCESS | `ev-backend_workload-002` |
| 7 | backend_workload | `wl_check_readiness({'namespace': 'train-ticket', 'name': 'ts-basic-service-76b4574cb-ttvb6'})` | SUCCESS | `ev-backend_workload-003` |
| 8 | backend_workload | `wl_get_events({'kind': 'Pod', 'name': 'ts-basic-service-76b4574cb-ttvb6', 'namespace': 'train-ticket'})` | NO_DATA | `ev-backend_workload-004` |
| 9 | backend_workload | `wl_get_logs({'namespace': 'train-ticket', 'pod': 'ts-basic-service-76b4574cb-ttvb6', 'tail_lines': 100})` | SUCCESS | `ev-backend_workload-005` |
| 10 | dns_network | `svc_get_service_dependencies({'namespace': 'train-ticket', 'service': 'ts-basic-service'})` | SUCCESS | `ev-dns_network-001` |
| 11 | dns_network | `net_get_dns_config({'namespace': 'train-ticket', 'name': 'ts-basic-service'})` | SUCCESS | `ev-dns_network-002` |
| 12 | dns_network | `net_dns_lookup({'namespace': 'train-ticket', 'from_pod': 'ts-travel-service', 'host': 'ts-basic-service'})` | NO_DATA | `ev-dns_network-003` |
| 13 | dns_network | `net_check_tcp({'namespace': 'train-ticket', 'from_pod': 'ts-travel-service', 'host': 'ts-basic-service', 'port': 15680})` | SUCCESS | `ev-dns_network-004` |
| 14 | dns_network | `net_get_dns_logs({'namespace': 'train-ticket', 'query_name': 'ts-basic-service', 'since_seconds': 900})` | SUCCESS | `ev-dns_network-005` |
| 15 | dns_network | `net_assess_dns({'namespace': 'train-ticket', 'workload': 'ts-basic-service', 'host': 'ts-basic-service', 'port': 15680, 'from_pod': 'ts-travel-service'})` | SUCCESS | `ev-dns_network-006` |

## Recommended actions (read-only)

- Check the Pod dnsPolicy and dnsConfig nameservers — read-only
- Restore the intended DNS configuration (manual change) — only after confirming the resolver

## Artifacts

- `eval/results/pilot-v1.4/runs/multi-c5-r1/report.json`
- `eval/results/pilot-v1.4/runs/multi-c5-r1/grade.json`
- `eval/results/pilot-v1.4/runs/multi-c5-r1/trace.jsonl`
