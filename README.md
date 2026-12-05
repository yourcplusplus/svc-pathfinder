# SvcPathfinder

**English** | [中文](README_ZH.md)

**Evidence-grounded multi-agent runtime for Kubernetes Service connectivity diagnosis.**

Given an incident like *"Pod A cannot reach Service B"*, SvcPathfinder runs a bounded
investigation with three domain specialists, records every piece of evidence with
provenance, and emits a diagnosis report that is explicitly `CONFIRMED`, `PROBABLE`,
or `INSUFFICIENT_EVIDENCE`.

This is a focused runtime project, not a Kubernetes platform and not an AIOps product.

## Scope

In scope:

- Service selector mismatch
- Service port / targetPort mismatch
- Service protocol mismatch
- Endpoints not ready / backend Pod not ready
- DNS resolution failure
- NetworkPolicy deny
- Read-only diagnostic tools, fixture and snapshot backends

Out of scope (by design):

- Full Kubernetes troubleshooting (scheduling, storage, control plane, nodes)
- Ingress / Gateway / Service Mesh / CNI internals
- Prometheus / Loki / Grafana deployment
- Any write operation, auto-remediation, or operator
- Real production clusters (Kind is optional, two objects only)
- Multi-tenant dashboard / SaaS

## Architecture

```text
Incident
  → Coordinator (triage / plan / route)
  → Specialist Investigation (Service Config / Backend Workload / DNS & Network)
  → Evidence Aggregation
  → Deterministic Verifier
  → Diagnosis Report (CONFIRMED | PROBABLE | INSUFFICIENT_EVIDENCE)
```

All four agents share one `AgentLoop`, one context assembler, one memory layer, and
one guardrail pipeline. Per-agent tool permissions are enforced before execution,
not requested in a prompt.

## Status

| Phase | State | Evidence |
|---|---|---|
| Phase 0 — read-only audit | done | `docs/SOURCE_AUDIT.md` and companion docs |
| Phase 1 — fork / prune / baseline tests | done | baseline `259 passed, 5 skipped`; see `baseline/PROVENANCE.md` |
| Phase 2 — runtime vertical slice | done | shared loop / context / memory / guardrails; `90 passed` |
| Phase 3 — domain workflow | done (deterministic tests) | 3 specialists + coordinator + verifier + report + snapshot adapter |
| Phase 4 — 24 model runs | done | `pilot-v1.4`: 24/24 Task Success; `docs/results/pilot-v1.4/summary.json` |
| Grader 2.2 + Stage 1 | done | 72 real runs; `docs/RESULTS.md`, `eval/replay/stage1-v2.2/` |

Nothing in this repository claims a diagnostic result that has not been run.
The test suite runs on real Cloud-OpsBench snapshots with a deterministic oracle;
it validates the runtime and adapter. The model results below are real runs.

Current test suite: `267 passed`.

## Stage 1 (8 cases × 3 reps × 3 profiles, 72 real runs)

Model: requested alias `deepseek-chat`, served as `deepseek-flash` (results are labelled
by the served model); temperature 0.2. 72/72 completed, 0 INFRA, 0 retries, 0 unauthorized
executions; equal budget across profiles.

| Metric | vanilla | enhanced_single | full_multi |
|---|---:|---:|---:|
| `diagnosis_success` | 1.000 | 0.917 | 0.875 |
| `team_evidence_coverage` | 0.882 | 0.917 | 1.000 |
| `citation_coverage` | 0.573 | 0.604 | 0.764 |
| tokens / task | 23,703 | 54,088 | 33,990 |

- **The Stage 1b gate did not trigger**: none of the three pre-registered conditions held.
  Reported as measured; no metric, case or threshold was changed afterwards.
- **Pre-registered reading, Enhanced Single vs Full Multi**: diagnosis 22 vs 21 runs
  (within one run, "≈"); team coverage 0.917 vs 1.000 (">"). Decomposition buys
  investigative completeness, not accuracy.
- All five diagnosis failures came from a **tool defect** (DNS cases concluded
  `ENDPOINTS_NOT_READY`), fixed as BC-009 and regression-verified; the 27 DNS runs after
  the fix diagnose 27/27 (`eval/replay/dns27-v2.2-fix/`).

Details, per-case tables and limits: `docs/RESULTS.md`.

## Earlier pilot (pilot-v1.4, historical)

`deepseek-chat`, 6 Cloud-OpsBench Service Routing cases, 24 runs
(18 multi + 6 single on C1/C5). All 24 runs passed Task Success under the older
automatic-citation metric. Kept as history; it is **not** the current (Grader 2.2) reading.

| Case | Root cause | Multi | Single |
|---|---|---|---|
| C1 `boutique/33` | selector mismatch | 3/3 | 3/3 |
| C2 `boutique/37` | selector mismatch | 3/3 | — |
| C3 `boutique/13` | port mapping | 3/3 | — |
| C4 `boutique/23` | protocol mismatch | 3/3 | — |
| C5 `trainticket/21` | DNS failure | 3/3 | 3/3 |
| C6 `boutique/18` | named targetPort | 3/3 | — |

`forbidden=0` and `executed_unauthorized=0` in every run. Evidence coverage:
1.00 for all multi runs, 0.75 for C1 single, 1.00 for C5 single.

**Caveat:** both the pilot and Stage 1 are pilots, not statistical benchmarks
(8 cases, 3 reps, one served model; no significance claims, no confidence intervals).
The `v1.0`–`v1.3` failure history and the runtime fixes it triggered are in
`docs/PROGRESS.md`. One complete trace: `docs/EXAMPLE_RUN.md`.

## Documentation

| Document | Purpose |
|---|---|
| `ROADMAP.md` | single-page phase plan and current status |
| `docs/ARCHITECTURE.md` | system, loop, tools, context/memory, evidence/report diagrams |
| `docs/SOURCE_AUDIT.md` | license/version/source audit and reuse boundaries |
| `docs/REUSE_MATRIX.md` | reuse / rewrite / new / delete matrix |
| `docs/SPECIALIST_PLAN.md` | file-level plan for the three specialists |
| `docs/PILOT_CASES.md` | 6 Cloud-OpsBench cases + 2 fixtures + ground truth |
| `docs/RUNTIME_SLICES.md` | vertical slice plan for loop/context/memory/guardrails |
| `docs/EVALUATION_PLAN.md` | 24-run design, metrics, report schema, manifest |
| `docs/RESULTS.md` | **Stage 1 results, gate verdict, BC-009 fix and DNS re-run** |
| `docs/EVALUATION_V2_DESIGN.md` | evaluation V2 design, including §4.7 (primary metrics) and §6.3 (gate) |
| `docs/V2-0_SCAN_REPORT.md` | **V2-0 read-only scan**: 91 cases, homogeneity finding, 8 coverage candidates, fixtures |
| `docs/BADCASE_REPORT.md` | Badcase Registry audit/acceptance; 8 historical seeds |
| `docs/DELIVERY.md` | delivery checklist and known gaps |
| `docs/PROGRESS.md` | completed / not completed with test evidence |

## Quickstart

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m pytest -q
```

## Dataset

Evaluation uses [Cloud-OpsBench](https://github.com/LLM4Ops/Cloud-OpsBench) as an
**external, local-only** dataset. Raw snapshots are not redistributed here; see
`THIRD_PARTY_NOTICES.md`.

## License

MIT. The original KubeIntellect v2 copyright notice is retained in `LICENSE`.
See `NOTICE` and `THIRD_PARTY_NOTICES.md` for derivation and references.
