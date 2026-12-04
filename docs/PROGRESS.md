# SvcPathfinder — Progress & Evidence

Last updated: 2026-12-04

## Phase status

| Phase | Status | Evidence |
|---|---|---|
| 0 — read-only audit | done | `docs/SOURCE_AUDIT.md` + 5 companion docs; 91 Service Routing labels analyzed; license gate passed |
| 1 — fork / prune | done | KubeIntellect v2 baseline `259 passed, 5 skipped`; pruned tree; new package `10 passed` |
| 2 — runtime vertical slice | done | shared `AgentLoop`, guardrails, context, memory, Service Config Agent; tests below |
| 3 — domain workflow | done (code + deterministic tests) | Backend Workload, DNS & Network, Coordinator, Verifier, Report, Cloud-OpsBench adapter |
| 4 — 24-run evaluation | **blocked on model credentials** | runner + grader + manifest ready; 0/24 real model runs |
| 5 — ReflectRAG | not started | optional, read-only HTTP |
| 6 — A/B + optional Kind | not started | depends on Phase 4 |

## Test evidence

```text
$ .venv/bin/python -m pytest -q
53 passed in 0.57s
```

Breakdown:

| Area | Tests |
|---|---:|
| schema / config | 10 |
| service tools | 4 |
| guardrails (allowlist, namespace, duplicate, timeout, budget) | 7 |
| context (truncation tail, compaction retention) | 4 |
| loop (tool error, max steps, last-step no tools, invalid output) | 6 |
| Service Config Agent | 1 |
| orchestrator (netpol confirm, conflict downgrade, insufficient) | 3 |
| Cloud-OpsBench adapter parsing | 6 |
| eval grader / manifest / pilot manifest | 6 |
| **real-snapshot pipeline (6 cases, oracle-driven)** | **6** |

The 6-case pipeline test loads real `tool_cache.json` / `process-label` from
`refs/Cloud-OpsBench-pilot` and runs the full path:

```text
CloudOpsBenchBackend -> Specialist tools -> AgentLoop -> Coordinator
-> Verifier -> DiagnosisReport -> Grader
```

It asserts, per case: `CONFIRMED`, correct root-cause category, `task_success=1`,
`forbidden=0`, `executed_unauthorized=0`, `failure_class=None`.

This validates the runtime and the adapter. It does **not** validate model
reasoning, because the LLM is a deterministic scripted oracle.

## Real-data checks (not mocks)

| Case | Observed from snapshot |
|---|---|
| `boutique/service/13` | Service `port=3550`, `targetPort=8081`; containerPort `3550`; endpoint `172.20.1.16:8081` |
| `boutique/service/18` | Service `port=7000`, `targetPort=grpc-api` (named); containerPort `7000` with no matching name; endpoints empty |
| `boutique/service/23` | Service `protocol=UDP`; container/probe gRPC on `9555` |
| `boutique/service/33` | Service selector `app=checkout_service`; 0 of 11 pods match; endpoints `<none>` |
| `boutique/service/37` | selector mismatch; endpoints empty |
| `trainticket/service/21` | `dnsPolicy=None`, nameserver `10.255.10.254`; pod `0/2`; endpoint not ready; Nacos registration errors |

## Dataset state

- Local-only directory: `/home/haoliang26/projects/refs/Cloud-OpsBench-pilot`
- 6 cases, tool_cache + k8s_states (except `trainticket/21` k8s_states) + metadata + process-label
- `SHA256SUMS` present; raw data is **not** in the git repo
- Source: Cloud-OpsBench `a38ef39616e1d1dfaa497948eb140ce5d58223cc`

## What is not done

1. **24 real model runs.** No model endpoint/key is available in this
   environment. The runner refuses to start without `SVCPATH_API_KEY` /
   `SVCPATH_MODEL_ID`. This is the only current blocker.
2. **ReflectRAG** (Phase 5) and **Kind** (Phase 6) are optional and not started.
3. **Compaction retention metric** is implemented in the context layer and unit
   tested, but not yet emitted into per-run grade JSON (needs a context snapshot
   trace event per agent).
4. **Single-agent baseline** is implemented (`specialists/single_agent.py`) but
   has only unit coverage through the runner code path; it needs the real 24-run
   execution.
5. **Delivery report** (one full trace, architecture diagram, evaluation
   summary) will be produced after the 24 runs.

## Definition of done for Phase 4

- 18 multi runs + 6 single runs complete (24 total);
- each run has `report.json`, `trace.jsonl`, `grade.json`;
- `manifest.json` has commit, model ID, prompt hashes, dataset hashes, runtime config;
- `summary.json` reports per-case Pass@3 / Pass^3 (no single aggregate headline);
- failure cases are listed with `failure_class`.

## Commands

```bash
# deterministic suite
.venv/bin/python -m pytest -q

# 24-run experiment (needs credentials)
SVCPATH_API_KEY=... SVCPATH_MODEL_ID=... \
.venv/bin/python -m svc_pathfinder.eval.runner \
  --experiment-id pilot-v1.0 \
  --out eval/results/pilot-v1.0
```
