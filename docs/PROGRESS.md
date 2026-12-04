# SvcPathfinder — Progress & Evidence

Last updated: 2026-12-04

## Phase status

| Phase | Status | Evidence |
|---|---|---|
| 0 — read-only audit | done | `docs/SOURCE_AUDIT.md` + 5 companion docs; 91 Service Routing labels analyzed; license gate passed |
| 1 — fork / prune | done | KubeIntellect v2 baseline `259 passed, 5 skipped`; pruned tree; new package `10 passed` |
| 2 — runtime vertical slice | done | shared `AgentLoop`, guardrails, context, memory, Service Config Agent; tests below |
| 3 — domain workflow | done (code + deterministic tests) | Backend Workload, DNS & Network, Coordinator, Verifier, Report, Cloud-OpsBench adapter |
| 4 — 24-run evaluation | running | runner + grader + manifest ready; `deepseek-chat`; artifacts under `eval/results/pilot-v1.0/` |
| 5 — ReflectRAG | not started | optional, read-only HTTP |
| 6 — A/B + optional Kind | not started | depends on Phase 4 |

## Test evidence

```text
$ .venv/bin/python -m pytest -q
64 passed
```

## Runtime fixes applied after the first real runs

| Bug | Fix | Test |
|---|---|---|
| model-declared contradictions were treated as evidence conflicts | contradictions now go to `analyst_notes`; only `Evidence.contradicts` downgrades | `test_verifier.py`, `test_orchestrator.py` |
| `CONFIRMED` rejected non-blocking follow-up questions | CONFIRMED now allows follow-ups but rejects conflicting evidence | `test_schema.py` |
| invalid final JSON left the run PARTIAL with no retry | one repair turn asking for JSON only | `test_loop.py::test_invalid_output_is_repaired_on_second_try` |
| budget exhaustion mid tool-call batch left unanswered `tool_call_id`s → HTTP 400 | every call in the batch gets a tool message, blocked calls return `BUDGET_EXHAUSTED` | `test_loop.py::test_every_tool_call_id_gets_a_message_when_budget_exhausts` |
| single-agent baseline capped at 6 tool calls | 18 tool calls / 16 steps / 48k input, matching aggregate multi budget | `test_config.py` + runner |
| DNS agent guessed port 8080 instead of the Service port | `SpecialistTask.target_port` populated from the Service; DNS prompt forbids guessing | `test_pilot_pipeline.py` + smoke C5 |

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

## Pilot v1.0 (superseded by v1.1)

24/24 runs completed with `deepseek-chat`; artifacts in `eval/results/pilot-v1.0/`.

| Case | Arch | Success | Pass@3 | Pass^3 |
|---|---|---:|---:|---:|
| C1 | multi | 3/3 | 1 | 1 |
| C1 | single | 3/3 | 1 | 1 |
| C2 | multi | 3/3 | 1 | 1 |
| C3 | multi | 3/3 | 1 | 1 |
| C4 | multi | 2/3 | 1 | 0 |
| C5 | multi | 0/3 | 0 | 0 |
| C5 | single | 2/3 | 1 | 0 |
| C6 | multi | 3/3 | 1 | 1 |

v1.0 exposed two real issues:

1. **C5 multi 0/3**: the snapshot has no DNS query tool, so `net_dns_lookup` returned
   `NO_TOOL`; the DNS agent produced `UNKNOWN` instead of `DNS_RESOLUTION_FAILURE`.
   Fixed by adding `net_assess_dns` (deterministic combination of dnsConfig, TCP,
   and resolution logs) and strengthening the DNS prompt.
2. **C4 one failure**: the Service agent emitted a finding without `evidence_ids`;
   the repair prompt now explicitly requires a non-empty `evidence_ids` array.

v1.0 is kept as a failure record; it is not the final result.

`pilot-v1.1` was stopped before completion because the verifier's partial-failure
semantics changed (a non-owner specialist's PARTIAL no longer downgrades a finding
whose required evidence is complete). It is not used for reported results.

## Pilot v1.2 (superseded by v1.3)

24/24 runs completed. C1–C4 and C6 multi passed; C5 multi was 0/3.

Cause: `SpecialistTask` did not carry the target Service port. The DNS agent
guessed `8080` while `ts-basic-service` exposes `15680`; `net_check_tcp` and
`net_assess_dns` therefore saw no connectivity data and returned `NO_DNS_FAULT`.
Fix: `SpecialistTask.target_port` is populated from the Service and included in
the task text; the DNS prompt now forbids guessing a port. Smoke run
(`smoke-c5-v3`) then produced `CONFIRMED` with `tool_selection=1.0`.

v1.2 is kept as a failure record; it is not the final result.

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
