# SvcPathfinder — Roadmap & Status

> This is the single-page plan. Detailed design lives in `docs/`.
> Status is evidence-based: a phase is only "done" if its tests/runs were executed.

## Goal

**SvcPathfinder** — an evidence-grounded multi-agent runtime for Kubernetes
Service connectivity diagnosis. Given "Pod A cannot reach Service B", run a
bounded investigation, collect provenance-tagged evidence, and emit a report that
is explicitly `CONFIRMED`, `PROBABLE`, or `INSUFFICIENT_EVIDENCE`.

Not an AIOps platform, not full K8s diagnosis, no writes, no real production cluster.

## Phase plan and current status

| Phase | Deliverable | Status | Evidence |
|---|---|---|---|
| 0 | Source/license audit, reuse matrix, specialist plan, pilot mapping, runtime slices, 24-run design | **100%** | `docs/SOURCE_AUDIT.md`, `REUSE_MATRIX.md`, `SPECIALIST_PLAN.md`, `PILOT_CASES.md`, `RUNTIME_SLICES.md`, `EVALUATION_PLAN.md` |
| 1 | Fork KubeIntellect v2 @ `ca26ab7`, keep LICENSE/NOTICE, prune platform layer, run baseline tests | **100%** | baseline `259 passed, 5 skipped`; pruned tree; new package `10 passed` |
| 2 | Shared AgentLoop, Context, Memory, Guardrails, Service Configuration Agent | **100%** | `runtime/*`, `specialists/service_config.py`; tests for loop/context/memory/guardrails |
| 3 | Backend Workload Agent, DNS & Network Agent, Coordinator, Verifier, Report, Cloud-OpsBench adapter | **100%** | `specialists/*`, `orchestrator/*`, `tools/backends/cloudopsbench.py`; 6-case oracle pipeline passes |
| 4 | 24 runs: 6 cases × 3 multi + 2 cases × 3 single; grader + manifest + report | **100%** | `pilot-v1.4`: 24/24 Task Success; `eval/results/pilot-v1.4/summary.md` |
| 5 | Optional ReflectRAG read-only knowledge | 0% | not started |
| 6 | Single vs Multi A/B summary; optional Kind validation | A/B done, Kind 0% | C1 + C5 paired single/multi in `pilot-v1.4` |

Required MVP (Phases 0–4): **100% of the handoff deliverables**. Full runtime
polish (P1/P2 below) is **not** complete; optional Phases 5–6 are not counted.

## What is validated

- **238 deterministic tests** pass (`pytest -q`), including 6 real Cloud-OpsBench
  snapshots driven by a deterministic oracle through the whole pipeline.
- **24/24 real model runs** (`pilot-v1.4`, DeepSeek `deepseek-chat`):
  - every case Multi and Single: 3/3 Task Success (C1, C5 paired; C2–C4, C6 Multi)
  - `root_cause_correct=1`, `forbidden=0`, `executed_unauthorized=0` in all runs
  - evidence coverage: 1.00 for all Multi; 0.75 for C1 Single; 1.00 for C5 Single
  - **caveat**: 6 selected cases, not a statistical benchmark; the A/B on C1/C5
    shows no measured multi-agent advantage in this pilot.
- Failure history (`v1.0`–`v1.3`) is kept; each iteration fixed a real runtime
  bug (conflict semantics, JSON repair, tool_call completeness, target-port
  handoff, token-budget semantics, FQDN normalization).

## Immediate next steps

0. **V2-0 scan approved.** Report: `docs/V2-0_SCAN_REPORT.md`; data: `eval/v2/*.json`.
   Key finding: Cloud-OpsBench Service Routing has **no structurally harder
   subset**; the 8 selected cases are a **Coverage Set**, not a difficulty set.
1. **P1-0..P1-3 implemented and tested** (90 tests):
   - P1-0 Configuration Profiles + Raw Tool Registry;
   - P1-1 full HandoffPacket propagation + trace event;
   - P1-2 WorkingMemory digest injected into Context (single + multi);
   - P1-3 Artifact spill at 50 KiB serialized bytes + sha256 + read.
   P1-4 basic acceptance is covered by tests and trace assertions; the formal
   Full Runtime acceptance is still gated on Grader V2.
2. **B1 Badcase Registry implemented** (`eval/badcases`, `scripts/badcase.py`):
   - 8 historical seeds; 6 `REGRESSION_VERIFIED`, 2 `FIXED` (contract-only);
   - report: `docs/BADCASE_REPORT.md`.
3. **Grader V2 implemented and validated** (113 tests):
   - design: `docs/GRADER_V2_DESIGN.md` (6 decisions frozen);
   - code: `eval/grader_v2.py`, `eval/fixture_grader.py`, `eval/replay_v14.py`;
   - v1.4 replay: `eval/replay/grader-v2/pilot-v1.4/` — 24/24, 0 old-metric mismatch;
   - Fixtures: `eval/replay/fixtures-v2/` — 6/6 passed.
4. **Coverage Set data ready** (`refs/Cloud-OpsBench-hard`, 8/8; raw not committed):
   - `eval/cases/hard.json` + `eval/cases/hard.sha256` + `eval/v2/hard_set_hashes.json`.
5. **Stage 1 dry run passed** (`eval/replay/dry-run-v2/`):
   - 1 case × 3 Profiles; flags/manifest/trace/handoff/grader/budget checks pass;
   - shared task budget 200k/40k/18/90s; manifest `budget_scope=task`;
   - multi run was `ENDPOINTS_NOT_READY` (GT DNS) but joint RCA is recorded; not a config failure.
6. **Batch 1 measurement fixes (2026-12-05)** on branch `batch1-measurement`:
   - report cites only evidence the findings cite; `UNAVAILABLE` (missing
     capability) is split from `NO_DATA` (query ran, empty) and creates no
     evidence; degenerate metrics (`joint_rca_correct`, handoff scores) leave
     the Stage 1 table; gate decided on unrounded means; INFRA runs excluded
     from primary metrics and shown in a sensitivity block;
   - **metric-validity blocker fixed**: `net_get_dns_config` carries `dns`
     evidence, so the Vanilla baseline can reach the `dns` required kind on the
     three DNS cases (it was capped at 5/8 = 0.625); the Stage 1 runner now
     refuses any (case, profile) whose closure ceiling is below the gate;
   - Enhanced Single prompt carries the specialists' checklist; Vanilla prompt
     unchanged (sha256 pinned); Stage 1 runner with failure policy, breaker,
     dirty-tree and resume guards; wall clock 180 s for Stage 1;
   - design: `docs/EVALUATION_V2_DESIGN.md` (batch-1 record, §4.6, §6.2),
     `docs/GRADER_V2_DESIGN.md` §18.
   - merged to main; dry run (`eval/replay/dry-run-v2.1/`) and the 18-run
     smoke (`eval/replay/smoke-18-v2.1/`, wiring check only, not a baseline)
     pass every wiring check: 18/18 completed, no INFRA, no retry.
   - **Decided (2026-12-05, grader 2.2, `docs/EVALUATION_V2_DESIGN.md`
     §4.7):** diagnosis and evidence are now measured apart. Primary
     metrics: `diagnosis_success` (no evidence requirement) and
     `team_evidence_coverage` (required kinds any agent collected, no
     citation needed). `citation_coverage` is report quality, reported
     only. Gate: both >= 0.95 on all three profiles and team-coverage
     max-min < 0.05. Calibration on the frozen v1.4 runs: 24/24, the
     closure/citation identity holds (`eval/replay/grader-v2.2/pilot-v1.4/`).
     Power analysis (`scripts/stage1_power_analysis.py`): under the
     behaviour seen so far the gate does not trigger; it needs
     near-perfect runs from all three profiles.
   - **Stage 1 completed (2026-12-05, commit `07864ec`):**
     `eval/replay/stage1-v2.2/`, 72/72 completed, 0 INFRA, 0
     unauthorized executions, one served model. The gate did not
     trigger: diagnosis 1.000 / 0.917 / 0.875, team coverage
     0.882 / 0.917 / 1.000, spread 0.118. On the pre-registered
     reading, Enhanced Single vs Full Multi is diagnosis =
     (22 vs 21 runs) and team coverage > (0.917 vs 1.000), i.e.
     decomposition buys investigative completeness, not accuracy.
     Five diagnosis failures are all `ENDPOINTS_NOT_READY`
     (a forbidden conclusion) on the DNS cases, in both
     professional-tool profiles; Vanilla got all nine right.
     Results and limits: `docs/RESULTS.md`.
   - **BC-009 fixed and verified (2026-12-05, commit `fd64c59`):** the five
     DNS diagnosis failures were a tool defect, not an architecture
     difference. `net_assess_dns` only read resolution log markers when an
     override and a failed TCP probe were both present, read unknown TCP
     results as "no DNS fault", and the adapter neither mapped a pod name
     to its workload nor parsed "Connection Succeeded". After the fix the
     27 DNS runs (H6-H8 x 3 reps x 3 profiles) diagnose 27/27 with no
     forbidden conclusion (`eval/replay/dns27-v2.2-fix/`, a restricted
     run). The Stage 1 reading is unchanged: diagnosis =, team coverage >.
6. P2 runtime: explicit tool_call/decision/compaction trace events,
   Compaction Retention metric, LLM triage/plan, parallel specialist fan-out.
7. Optional Phase 5 ReflectRAG, Phase 6 Kind.

## Fixed decisions

| Decision | Value |
|---|---|
| Base | KubeIntellect v2 `ca26ab7` (MIT) |
| Dataset | Cloud-OpsBench `a38ef39`, local-only pilot snapshot, not redistributed |
| Pilot | C1 `boutique/33`, C2 `boutique/37`, C3 `boutique/13`, C4 `boutique/23`, C5 `trainticket/21`, C6 `boutique/18` |
| Single-agent subset | C1 + C5 |
| Model | `deepseek-chat` (tool calling), temperature 0.2 |
| Report states | `CONFIRMED` / `PROBABLE` / `INSUFFICIENT_EVIDENCE` |
| Out of scope | GatewayMisroute, Ingress/Gateway/Mesh/CNI, writes, full K8s |

## Reproduce

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m pytest -q

# 24 runs (needs .env with SVCPATH_*)
.venv/bin/python -m svc_pathfinder.eval.runner \
  --experiment-id pilot-v1.0 \
  --dataset-root /home/haoliang26/projects/refs/Cloud-OpsBench-pilot \
  --out eval/results/pilot-v1.0
```
