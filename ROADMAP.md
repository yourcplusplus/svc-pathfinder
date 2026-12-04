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
| 3 | Backend Workload Agent, DNS & Network Agent, Coordinator, Verifier, Report, Cloud-OpsBench adapter | **95%** | `specialists/*`, `orchestrator/*`, `tools/backends/cloudopsbench.py`; 6-case oracle pipeline passes |
| 4 | 24 runs: 6 cases × 3 multi + 2 cases × 3 single; grader + manifest + report | **running** | `eval/results/pilot-v1.0/`; per-run `report.json` / `grade.json` / `trace.jsonl` |
| 5 | Optional ReflectRAG read-only knowledge | 0% | not started |
| 6 | Single vs Multi A/B summary; optional Kind validation | 0% | depends on Phase 4 |

Overall required MVP (Phases 0–4): **~65%**. Optional Phases 5–6 are not counted.

## What is validated

- **53 deterministic tests** pass (`pytest -q`), including 6 real Cloud-OpsBench
  snapshots driven by a deterministic oracle through the whole pipeline.
- **1 real model run** (DeepSeek `deepseek-chat`, C3 port mapping):
  - `task_success=1`, `root_cause_correct=1`, `evidence_coverage=1.0`
  - `forbidden=0`, `unauthorized executed=0`
  - 16,364 tokens, 7 LLM calls, 6.1 s
  - report status `PROBABLE` because the model declared a conflict (see next fix)

## Immediate next steps

1. Finish `pilot-v1.3` (final, code-consistent 24 runs) and write
   `summary.json` / `summary.md` / one complete example trace.
2. P1 runtime closeout:
   - large tool output → artifact file + `artifact_ref`;
   - full cross-specialist handoff (target_port is already propagated; the rest of
     the `HandoffPacket` is not yet passed from one specialist to the next);
   - WorkingMemory digest into ContextAssembler;
   - deterministic compaction → LLM summarization fallback.
3. P2 runtime: explicit tool_call/decision/compaction trace events,
   Compaction Retention metric, LLM triage/plan, parallel specialist fan-out.
4. Delivery: README results section, final completed/not-completed list.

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
