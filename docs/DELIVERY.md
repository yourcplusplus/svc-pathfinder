# SvcPathfinder — Delivery Checklist

> Handoff §9.5 F / §9.6 E. A checked item must have a path to real output, not a promise.

## Required artifacts

| Item | Status | Path / evidence |
|---|---|---|
| Architecture diagram | ✅ | `docs/ARCHITECTURE.md` (Mermaid: system, loop, tools, context/memory, evidence/report) |
| One complete diagnosis execution record | ✅ | `docs/EXAMPLE_RUN.md` (from `eval/results/pilot-v1.4/runs/multi-c5-r1/`) |
| Machine-readable JSON diagnosis report | ✅ per run | `eval/results/pilot-v1.0/runs/*/report.json` |
| Evaluation summary with sample size and failures | ✅ | `eval/results/pilot-v1.4/summary.json` + `summary.md` |
| Local start/run commands | ✅ | `README.md`, `ROADMAP.md`, `docs/PROGRESS.md` |
| README: boundaries, references, reused code, license, measured results | ✅ results section added | `README.md`, `THIRD_PARTY_NOTICES.md` |

## §9.5 A — Evaluation is first-class

| Requirement | Status | Where |
|---|---|---|
| Domain Evaluation vs Runtime Evaluation separated | ✅ | `docs/EVALUATION_PLAN.md` §2; `eval/grader.py` returns `domain` and `runtime` blocks |
| No single aggregate “success rate” headline | ✅ | `summary.md` is per-case; no aggregate percentage |
| Pass@3 / Pass^3 per case | ✅ | `eval/grader.py::aggregate_case`; `summary.md` |
| Forbidden Conclusion Rate | ✅ | `grader.grade_forbidden` |
| Evidence Coverage | ✅ | `grader.grade_evidence_coverage` |
| Tool Selection / Argument / Execution | ✅ | `grader.grade_tool_*` |
| Unauthorized Tool Execution counters | ✅ | `grader.unauthorized_counts` |
| Timeout / Partial Recovery | ✅ | `grader.recovery` + specialist `PARTIAL` |
| Token/Task, LLM Calls/Task, P50/P95 | 🟡 tokens/calls yes; P50/P95 computable from `grade.json` but not rendered |

## §9.5 B — Ground truth

| Requirement | Status | Where |
|---|---|---|
| Dev vs frozen pilot separated | ✅ | `eval/cases/pilot.json` (frozen cases) + `src/svc_pathfinder/fixtures/dev/*` |
| 6 Pilot from Cloud-OpsBench Service Routing | ✅ | `docs/PILOT_CASES.md`; C1–C6 |
| GatewayMisroute excluded | ✅ | no `gateway_misrouted` in `pilot.json` |
| `process-label` used for process scoring | ✅ | milestone files local; adapter/grader consume evidence requirements |
| `golden-trajectory` not used for scoring | ✅ | not referenced by grader |
| Custom fixtures: NetworkPolicy, insufficient, timeout, conflict | ✅ | `fixtures/netpol_deny`, `fixtures/degraded_evidence/conflict`; timeout covered by guardrail tests |
| Per-case root cause / required evidence / forbidden / acceptable / degradation | ✅ | `eval/cases/pilot.json` |

## §9.5 C — Diagnostic Tool Adapter

| Requirement | Status | Where |
|---|---|---|
| One interface, backends hidden | ✅ | `tools/contracts.py::DiagnosticBackend` |
| Fixture backend | ✅ | `tools/backends/fixture.py` |
| Cloud-OpsBench snapshot adapter | ✅ | `tools/backends/cloudopsbench.py` |
| Kubernetes API adapter optional | ❌ | not implemented (post-MVP) |
| Structured result with source/timestamp/resource/trust | ✅ | `ToolResult` + `Evidence` |
| Large output spill + reference | ✅ | `runtime/artifacts.py`: >50 KiB serialized output → file + sha256 + `artifact_ref` |

## §9.5 D — Diagnosis Report Schema

| Requirement | Status | Where |
|---|---|---|
| `CONFIRMED` / `PROBABLE` / `INSUFFICIENT_EVIDENCE` | ✅ | `runtime/schema.py::ReportStatus` |
| Incident summary | ✅ | `DiagnosisReport.incident_summary` |
| Root cause / hypothesis | ✅ | `DiagnosisReport.root_cause` |
| Supporting evidence | ✅ | `supporting_evidence` (ids + summaries) |
| Conflicting evidence | ✅ | `conflicting_evidence` (evidence-level `contradicts`) |
| Confidence + rationale | ✅ | `confidence`, `confidence_rationale` |
| Unresolved questions | ✅ | `unresolved_questions` (non-blocking follow-ups allowed under CONFIRMED) |
| Analyst notes | ✅ | `analyst_notes` (model-declared contradictions) |
| Recommended actions | ✅ | `recommended_actions` (read-only only) |
| Investigation trace | ✅ | `investigation_trace` per tool call |
| Correct refusal counts as success | ✅ | grader accepts `INSUFFICIENT_EVIDENCE` for no-fault/insufficient cases |

## §9.5 E — Reproducibility Manifest

| Field | Status |
|---|---|
| Git commit | ✅ `eval/manifest.py` (`git rev-parse HEAD`) |
| Model ID / temperature / max tokens | ✅ |
| Prompt hashes | ✅ (service/backend/dns) |
| Dataset commit + per-case file hashes | ✅ (`sha256` per metadata/tool_cache/k8s_states/process-label) |
| Fixture hashes | ✅ (parameter; currently empty for pilot runs) |
| Runtime config (timeout/iteration/retry) | ✅ |
| Experiment ID | ✅ |
| Refuses to run without credentials | ✅ `runner.main` exits without model/key |
| Refuses to run without manifest? | 🟡 manifest is written by the runner; runs are not blocked if missing |

## §9.5 F — Delivery

| Item | Status |
|---|---|
| Architecture diagram | ✅ |
| One complete execution record | ✅ `docs/EXAMPLE_RUN.md` |
| JSON diagnosis report | ✅ per run |
| Evaluation summary with n and failures | ✅ `pilot-v1.4` (24 runs, no failures) |
| Run commands | ✅ |
| README boundaries / references / license / results | ✅ |
| No Web Dashboard / SaaS | ✅ |

## §9.5 G — OCR-QE overlap boundary

| Allowed overlap | Status |
|---|---|
| Trace / observability | ✅ own `TraceEvent` + JSONL, no OCR-QE code |
| Evaluation methodology | ✅ own grader |
| Failure handling | ✅ own `ToolResult` errors |
| Safety principles | ✅ own guardrails |

Not duplicated from OCR-QE:

- Messages-strict Replay / Recorded Client: ❌ not used;
- generic Fake OpenAI / MCP: ❌ only a local `ScriptedLLM` test double;
- generic Harness Runner / code review evaluation: ❌ not used.

## §9.6 C — 24 runs

| Requirement | Status |
|---|---|
| 18 multi (6 cases × 3) | ✅ `pilot-v1.4`, 18/18 Task Success |
| 6 single (2 cases × 3) | ✅ `pilot-v1.4`, 6/6 Task Success |
| Single subset of multi cases (C1, C5) | ✅ `pilot.json::single_agent_subset` |
| 2 special fixtures not counted in 24 | ✅ deterministic tests |
| Per-case Pass@3/Pass^3, no aggregate headline | ✅ `summary.md` |

## Known gaps (must stay visible)

1. No real Kubernetes API adapter (Fixture + snapshot only).
2. Artifact spill only triggers above 50 KiB serialized bytes; small outputs stay in context by design.
3. Context compaction has no LLM summarization fallback and no provider tokenizer.
4. Knowledge Memory is a protocol stub; ReflectRAG is Phase 5.
5. Coordinator routing is rule-based, not LLM triage/plan.
6. `parallel` specialist fan-out is not enabled.
7. Trace lacks explicit tool_call/decision/compaction events (evidence events cover part of it).

## Final verification commands

```bash
.venv/bin/python -m pytest -q
sha256sum -c /home/haoliang26/projects/refs/Cloud-OpsBench-pilot/SHA256SUMS
.venv/bin/python -m svc_pathfinder.eval.runner --experiment-id pilot-v1.0 \
  --dataset-root /home/haoliang26/projects/refs/Cloud-OpsBench-pilot \
  --out eval/results/pilot-v1.0
```
