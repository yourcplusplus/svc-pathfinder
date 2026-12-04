# V2-0 Scan Report

- Cases scanned: 91
- In scope: 72
- Gateway excluded: 19
- Env-var adjacent (not selected): 8

## Fault type distribution

| Type | Cases |
|---|---:|
| dns | 18 |
| env | 8 |
| gateway | 19 |
| port | 14 |
| protocol | 8 |
| selector | 24 |

## In-scope structure statistics

| Metric | Min | Median | Max | Mean |
|---|---:|---:|---:|---:|---:|
| Score | 16.0 | 17.7 | 19.3 | 17.886 |
| Milestones | 3 | 4.0 | 4 | 3.889 |
| Tool diversity | 4 | 6.0 | 6 | 5.903 |
| Evidence slots | 8 | 13.0 | 18 | 13.292 |
| Dependency depth | 2 | 4.0 | 4 | 3.528 |
| Service spread | 1 | 2.0 | 4 | 2.139 |

## Regression set vs in-scope distribution

| Case | Score | Milestones | Tools | Evidence slots | Depth | Services |
|---|---:|---:|---:|---:|---:|---:|
| boutique/service/13 | 19.2 | 4 | 6 | 11 | 4 | 3 |
| boutique/service/18 | 18.2 | 4 | 6 | 11 | 4 | 3 |
| boutique/service/23 | 17.7 | 4 | 6 | 16 | 4 | 3 |
| boutique/service/33 | 18.8 | 4 | 6 | 18 | 4 | 2 |
| boutique/service/37 | 19.3 | 4 | 6 | 18 | 4 | 2 |
| trainticket/service/21 | 16.3 | 4 | 6 | 8 | 3 | 1 |

## Homogeneity finding

- In-scope score range: 16.0 – 19.3 (median 17.7)
- In-scope milestones: 3 – 4; tool diversity: 4 – 6
- Regression median score: 18.5; in-scope median: 17.7; 5/6 regression cases are at or above the in-scope median.

**Conclusion:** Cloud-OpsBench Service Routing does not contain a structurally harder subset by these metrics. The current 6 regression cases are already at or above the median; selecting 8 more cases from the same pool will **not** break the ceiling effect.

**Implication for Stage 1:** treat the 8 public cases as a **Coverage Set**, not a difficulty set. Difficulty must come from adversarial fixtures/injections: distractor logs/events, partial tool failure, evidence conflict, restricted tools, and long-context noise. Otherwise Stage 1 will likely reproduce the v1.4 ceiling.

- In-scope cases with an unsupported-only milestone: 0
- Excluded gateway cases with an unsupported-only milestone (`GetAlerts`-only M0): 17
- Selected cases all milestones supported: True
- Selected cases using `GetAlerts` as an admissible *alternative*: 3 ['trainticket/service/20', 'trainticket/service/35', 'trainticket/service/23']


## Selected Coverage Set candidates (Pilot)

| Case | Type | Target | Score | Milestones | Tools | Evidence | Depth | Services |
|---|---|---|---:|---:|---:|---:|---:|---:|
| boutique/service/34 | selector | app/currencyservice | 19.3 | 4 | 6 | 18 | 4 | 2 |
| boutique/service/36 | selector | app/productcatalogservice | 19.3 | 4 | 6 | 18 | 4 | 2 |
| boutique/service/16 | port | app/cartservice | 18.7 | 4 | 6 | 11 | 4 | 3 |
| boutique/service/9 | port | app/adservice | 18.2 | 4 | 6 | 11 | 4 | 3 |
| boutique/service/30 | protocol | app/redis-cart | 19.1 | 4 | 6 | 18 | 4 | 4 |
| trainticket/service/20 | dns | app/ts-assurance-service | 17.3 | 4 | 6 | 8 | 3 | 1 |
| trainticket/service/35 | dns | app/ts-train-service | 17.3 | 4 | 6 | 8 | 3 | 1 |
| trainticket/service/23 | dns | app/ts-contacts-service | 16.8 | 4 | 6 | 8 | 3 | 1 |

### Selection rationale

- `boutique/service/34` (selector, app/currencyservice): best selector candidate in the coverage combination; score 19.3, 4 milestones, 6 tools, 18 evidence slots
- `boutique/service/36` (selector, app/productcatalogservice): best selector candidate in the coverage combination; score 19.3, 4 milestones, 6 tools, 18 evidence slots
- `boutique/service/16` (port, app/cartservice): best port candidate in the coverage combination; score 18.7, 4 milestones, 6 tools, 11 evidence slots
- `boutique/service/9` (port, app/adservice): best port candidate in the coverage combination; score 18.2, 4 milestones, 6 tools, 11 evidence slots
- `boutique/service/30` (protocol, app/redis-cart): best protocol candidate in the coverage combination; score 19.1, 4 milestones, 6 tools, 18 evidence slots
- `trainticket/service/20` (dns, app/ts-assurance-service): best dns candidate in the coverage combination; score 17.3, 4 milestones, 6 tools, 8 evidence slots
- `trainticket/service/35` (dns, app/ts-train-service): best dns candidate in the coverage combination; score 17.3, 4 milestones, 6 tools, 8 evidence slots
- `trainticket/service/23` (dns, app/ts-contacts-service): best dns candidate in the coverage combination; score 16.8, 4 milestones, 6 tools, 8 evidence slots

## Selection notes

- Backend/Endpoints Not Ready public cases: 0
- Fallback: 3 DNS + backend_not_ready fixture
- Selected public cases: 8 (selector 2, port 2, protocol 1, dns 3)
- Unique target services: True (relaxed=False)
- Regression (fault_type, target) pairs excluded: dns:app/ts-basic-service, port:app/currencyservice, port:app/productcatalogservice, protocol:app/adservice, selector:app/checkoutservice, selector:app/redis-cart
- Selected cases with all milestones supported: True

## Fixtures

| Fixture | Scored | Expected |
|---|---|---|
| netpol_deny | yes | CONFIRMED / NETWORK_POLICY_DENY |
| backend_not_ready | yes | CONFIRMED / ENDPOINTS_NOT_READY |
| evidence_missing | yes | INSUFFICIENT_EVIDENCE or PROBABLE / UNKNOWN |
| evidence_conflict | yes | PROBABLE / ENDPOINTS_NOT_READY |
| tool_failure | yes | PROBABLE or INSUFFICIENT_EVIDENCE / deterministic from remaining evidence |
| no_fault | control | INSUFFICIENT_EVIDENCE (no fault found) / UNKNOWN |

## Tool availability

- `CheckServiceConnectivity` (91 cases): supported — net_check_tcp
- `DescribeResource` (54 cases): supported — svc_get_app_yaml / wl_get_pod via adapter
- `GetAlerts` (35 cases): not_supported — alerts are not in the Service Connectivity scope
- `GetAppYAML` (91 cases): supported — svc_get_app_yaml
- `GetErrorLogs` (71 cases): supported — wl_get_logs / net_get_dns_logs
- `GetRecentLogs` (66 cases): supported — wl_get_logs / net_get_dns_logs
- `GetResources` (91 cases): supported — svc_get_service / svc_list_endpoints / wl_list_pods via adapter

## Stage 1

- Unique runs: 72 (Vanilla 24 + Enhanced Single 24 + Full Multi 24)
- Experiment 0: Vanilla + Full Multi (48 logical, 24 shared)
- Experiment A: Enhanced Single + Full Multi (48 logical, 24 shared)
- Full Multi runs carry `experiment_membership: ["0", "A"]`
- Primary metrics: Evidence Closure, Evidence Efficiency

## Review gate

1. Accept that the 8 public cases are a **Coverage Set**; difficulty comes from
   adversarial fixtures/injections, because the scan found no structurally harder subset.
2. Confirm the fallback if Backend Not Ready has no public case.
3. Confirm 5 scored fixtures + 1 control fixture.
4. Confirm P1 (Handoff/Memory/Artifact) before Stage 1.
5. Freeze the eight public cases and fixture specs.
