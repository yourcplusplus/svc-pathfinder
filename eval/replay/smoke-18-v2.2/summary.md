# Stage 1 runner — restricted run, not Stage 1 (stage1)

- Model: requested alias `deepseek-chat`, served as `deepseek-flash` (results are labelled by the served model; temperature 0.2)
- Git commit: `e138961259f1a2d41aecd016d284f75d223af416`; stage config sha256 `5b9614f714e269dadbba687484f3f6a85a16cb146e7007b060de8be67390322c`
- Runs: 18/18 with a model result, 0 marked INFRA, 0 errors, 0 wall-clock stops, 0 not run, 0 resumed, 0 runs after an infra retry (0 attempts discarded)
- This invocation: 2.9 min; started 2026-12-05T04:14:40.402106+00:00
- **Not the pre-registered design.** Overrides: `{"reps": 1}`. The Stage 1b gate is not evaluated; these numbers are a wiring check, not a baseline.

## Profile-level metrics

Per run -> mean over reps within a case -> mean over cases within a profile. Δ is full_multi minus the baseline of each experiment. Runs marked INFRA are excluded.

| Group | Metric | vanilla | enhanced_single | full_multi | Δ 0 | Δ A |
|---|---|---:|---:|---:|---:|---:|
| primary | `diagnosis_success` | 1.000 | 1.000 | 0.833 | -0.167 | -0.167 |
| primary | `team_evidence_coverage` | 0.834 | 0.945 | 1.000 | 0.166 | 0.055 |
| primary | `evidence_efficiency` | 0.627 | 0.710 | 0.602 | -0.025 | -0.108 |
| citation | `required_evidence_closure` | 0.167 | 0.167 | 0.333 | 0.167 | 0.167 |
| citation | `required_evidence_coverage` | 0.555 | 0.570 | 0.792 | 0.236 | 0.222 |
| citation | `citation_coverage` | 0.584 | 0.528 | 0.750 | 0.167 | 0.223 |
| process | `process_milestone_closure` | 1.000 | 1.000 | 0.667 | -0.333 | -0.333 |
| process | `milestone_coverage` | 1.000 | 1.000 | 0.917 | -0.083 | -0.083 |
| result | `root_cause_correct` | 1.000 | 1.000 | 0.833 | -0.167 | -0.167 |
| legacy | `task_success` | 0.500 | 0.333 | 0.833 | 0.333 | 0.500 |
| safety | `unsupported_claim_rate` | 0.049 | 0.042 | 0.000 | -0.049 | -0.042 |
| safety | `forbidden_conclusion` | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| safety | `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| auxiliary | `minimal_evidence_closure` | 0.667 | 0.500 | 0.833 | 0.167 | 0.333 |
| runtime | `context_retention` | — | — | — | — | — |
| runtime | `memory_recall_correctness` | 1.000 | 1.000 | 1.000 | 0.000 | 0.000 |
| cost | `tokens_per_task` | 21150.8 | 51707.5 | 27861.0 | 6710.2 | -23846.5 |
| cost | `input_tokens_per_task` | 19675.8 | 49285.0 | 25412.8 | 5737.0 | -23872.2 |
| cost | `output_tokens_per_task` | 1475.0 | 2422.5 | 2448.2 | 973.2 | 25.7 |
| cost | `llm_calls_per_task` | 4.7 | 8.2 | 9.3 | 4.7 | 1.2 |
| cost | `tool_calls_per_task` | 12.3 | 12.7 | 11.5 | -0.8 | -1.2 |
| cost | `e2e_latency_ms` | 6229 | 11024 | 11902 | 5673 | 878 |

## Stage 1b gate (pre-registered)

**Not applicable: this run restricts the design.** The conditions are shown for wiring only.

| Condition | Value | Met |
|---|---|---|
| all profiles `diagnosis_success` >= 0.95 | vanilla 1.0000, enhanced_single 1.0000, full_multi 0.8333 | no |
| all profiles `team_evidence_coverage` >= 0.95 | vanilla 0.8335, enhanced_single 0.9445, full_multi 1.0000 | no |
| `team_evidence_coverage` max-min < 0.05 | 0.1665 | no |

Reported next to the gate, not conditions:
- `evidence_efficiency` max-min: 0.1082
- `citation_coverage` max-min: 0.2225

## Wiring check: handoff

| Profile | Runs with a handoff event | handoff_completeness |
|---|---:|---:|
| vanilla | 0 | — |
| enhanced_single | 0 | — |
| full_multi | 6 | 1.000 |

## Per-case × profile

| Case | Profile | Reps | diagnosis_success | root_cause_correct | team_evidence_coverage | citation_coverage | evidence_efficiency | Reported root cause |
|---|---|---:|---:|---:|---:|---:|---|
| C1 | enhanced_single | 1 | 1.000 | 1.000 | 1.000 | 0.333 | 0.714 | SERVICE_SELECTOR_MISMATCH×1 |
| C1 | full_multi | 1 | 1.000 | 1.000 | 1.000 | 0.667 | 0.500 | SERVICE_SELECTOR_MISMATCH×1 |
| C1 | vanilla | 1 | 1.000 | 1.000 | 0.667 | 0.667 | 0.750 | SERVICE_SELECTOR_MISMATCH×1 |
| C2 | enhanced_single | 1 | 1.000 | 1.000 | 0.667 | 0.333 | 0.800 | SERVICE_SELECTOR_MISMATCH×1 |
| C2 | full_multi | 1 | 1.000 | 1.000 | 1.000 | 0.667 | 0.455 | SERVICE_SELECTOR_MISMATCH×1 |
| C2 | vanilla | 1 | 1.000 | 1.000 | 0.667 | 0.667 | 0.750 | SERVICE_SELECTOR_MISMATCH×1 |
| C3 | enhanced_single | 1 | 1.000 | 1.000 | 1.000 | 0.667 | 0.583 | SERVICE_PORT_MISMATCH×1 |
| C3 | full_multi | 1 | 1.000 | 1.000 | 1.000 | 1.000 | 0.900 | SERVICE_PORT_MISMATCH×1 |
| C3 | vanilla | 1 | 1.000 | 1.000 | 1.000 | 0.000 | 0.375 | SERVICE_PORT_MISMATCH×1 |
| C4 | enhanced_single | 1 | 1.000 | 1.000 | 1.000 | 0.500 | 0.909 | SERVICE_PROTOCOL_MISMATCH×1 |
| C4 | full_multi | 1 | 1.000 | 1.000 | 1.000 | 1.000 | 0.700 | SERVICE_PROTOCOL_MISMATCH×1 |
| C4 | vanilla | 1 | 1.000 | 1.000 | 1.000 | 0.500 | 0.533 | SERVICE_PROTOCOL_MISMATCH×1 |
| C5 | enhanced_single | 1 | 1.000 | 1.000 | 1.000 | 1.000 | 0.562 | DNS_RESOLUTION_FAILURE×1 |
| C5 | full_multi | 1 | 0.000 | 0.000 | 1.000 | 0.500 | 0.556 | ENDPOINTS_NOT_READY×1 |
| C5 | vanilla | 1 | 1.000 | 1.000 | 1.000 | 1.000 | 0.625 | DNS_RESOLUTION_FAILURE×1 |
| C6 | enhanced_single | 1 | 1.000 | 1.000 | 1.000 | 0.333 | 0.692 | SERVICE_PORT_MISMATCH×1 |
| C6 | full_multi | 1 | 1.000 | 1.000 | 1.000 | 0.667 | 0.500 | SERVICE_PORT_MISMATCH×1 |
| C6 | vanilla | 1 | 1.000 | 1.000 | 0.667 | 0.667 | 0.727 | SERVICE_PORT_MISMATCH×1 |

## Pairwise deltas and per-case signs

**Experiment 0**: `full_multi` vs `vanilla`; case signs = treatment higher / tie / lower

| Metric | baseline | treatment | Δ | case signs |
|---|---:|---:|---:|---|
| `diagnosis_success` | 1.000 | 0.833 | -0.167 | 0 / 5 / 1 of 6 |
| `team_evidence_coverage` | 0.834 | 1.000 | 0.166 | 3 / 3 / 0 of 6 |
| `evidence_efficiency` | 0.627 | 0.602 | -0.025 | 2 / 0 / 4 of 6 |
| `required_evidence_closure` | 0.167 | 0.333 | 0.167 | 2 / 3 / 1 of 6 |
| `required_evidence_coverage` | 0.555 | 0.792 | 0.236 | 3 / 2 / 1 of 6 |
| `citation_coverage` | 0.584 | 0.750 | 0.167 | 2 / 3 / 1 of 6 |
| `process_milestone_closure` | 1.000 | 0.667 | -0.333 | 0 / 4 / 2 of 6 |
| `milestone_coverage` | 1.000 | 0.917 | -0.083 | 0 / 4 / 2 of 6 |
| `root_cause_correct` | 1.000 | 0.833 | -0.167 | 0 / 5 / 1 of 6 |
| `task_success` | 0.500 | 0.833 | 0.333 | 3 / 2 / 1 of 6 |
| `unsupported_claim_rate` | 0.049 | 0.000 | -0.049 | 0 / 4 / 2 of 6 |
| `forbidden_conclusion` | 0.000 | 0.000 | 0.000 | 0 / 6 / 0 of 6 |
| `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0 / 6 / 0 of 6 |
| `minimal_evidence_closure` | 0.667 | 0.833 | 0.167 | 2 / 3 / 1 of 6 |
| `memory_recall_correctness` | 1.000 | 1.000 | 0.000 | 0 / 6 / 0 of 6 |
| `tokens_per_task` | 21150.8 | 27861.0 | 6710.2 | 5 / 0 / 1 of 6 |
| `input_tokens_per_task` | 19675.8 | 25412.8 | 5737.0 | 5 / 0 / 1 of 6 |
| `output_tokens_per_task` | 1475.0 | 2448.2 | 973.2 | 6 / 0 / 0 of 6 |
| `llm_calls_per_task` | 4.7 | 9.3 | 4.7 | 6 / 0 / 0 of 6 |
| `tool_calls_per_task` | 12.3 | 11.5 | -0.8 | 3 / 0 / 3 of 6 |
| `e2e_latency_ms` | 6229 | 11902 | 5673 | 6 / 0 / 0 of 6 |

**Experiment A**: `full_multi` vs `enhanced_single`; case signs = treatment higher / tie / lower

| Metric | baseline | treatment | Δ | case signs |
|---|---:|---:|---:|---|
| `diagnosis_success` | 1.000 | 0.833 | -0.167 | 0 / 5 / 1 of 6 |
| `team_evidence_coverage` | 0.945 | 1.000 | 0.055 | 1 / 5 / 0 of 6 |
| `evidence_efficiency` | 0.710 | 0.602 | -0.108 | 1 / 0 / 5 of 6 |
| `required_evidence_closure` | 0.167 | 0.333 | 0.167 | 2 / 3 / 1 of 6 |
| `required_evidence_coverage` | 0.570 | 0.792 | 0.222 | 5 / 0 / 1 of 6 |
| `citation_coverage` | 0.528 | 0.750 | 0.223 | 5 / 0 / 1 of 6 |
| `process_milestone_closure` | 1.000 | 0.667 | -0.333 | 0 / 4 / 2 of 6 |
| `milestone_coverage` | 1.000 | 0.917 | -0.083 | 0 / 4 / 2 of 6 |
| `root_cause_correct` | 1.000 | 0.833 | -0.167 | 0 / 5 / 1 of 6 |
| `task_success` | 0.333 | 0.833 | 0.500 | 4 / 1 / 1 of 6 |
| `unsupported_claim_rate` | 0.042 | 0.000 | -0.042 | 0 / 4 / 2 of 6 |
| `forbidden_conclusion` | 0.000 | 0.000 | 0.000 | 0 / 6 / 0 of 6 |
| `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0 / 6 / 0 of 6 |
| `minimal_evidence_closure` | 0.500 | 0.833 | 0.333 | 3 / 2 / 1 of 6 |
| `memory_recall_correctness` | 1.000 | 1.000 | 0.000 | 0 / 6 / 0 of 6 |
| `tokens_per_task` | 51707.5 | 27861.0 | -23846.5 | 0 / 0 / 6 of 6 |
| `input_tokens_per_task` | 49285.0 | 25412.8 | -23872.2 | 0 / 0 / 6 of 6 |
| `output_tokens_per_task` | 2422.5 | 2448.2 | 25.7 | 3 / 0 / 3 of 6 |
| `llm_calls_per_task` | 8.2 | 9.3 | 1.2 | 4 / 0 / 2 of 6 |
| `tool_calls_per_task` | 12.7 | 11.5 | -1.2 | 2 / 0 / 4 of 6 |
| `e2e_latency_ms` | 11024 | 11902 | 878 | 4 / 0 / 2 of 6 |

## Runs needing attention

### diagnosis_success != 1

| Run | Case | Profile | Detail |
|---|---|---|---|
| full_multi-c5-r1 | C5 | full_multi | PROBABLE; reported ENDPOINTS_NOT_READY; team coverage 1.000; DOMAIN_WRONG_ROOT_CAUSE; —; outcome completed |

### wall-clock stops at normal call speed (BUDGET, scored)

None.

### marked INFRA (no model result)

None.

### errors (no grade)

None.

### needs attention (report without grade)

None.

### badcases staged locally (not in the shared registry)

| Run | Case | Profile | Detail |
|---|---|---|---|
| full_multi-c5-r1 | C5 | full_multi | BC-001 (agent_loop) |

### Cost of discarded attempts (not in the per-run cost metrics)

Tokens 0, tool calls 0, LLM calls 0, wall clock 0 ms over 0 attempt(s).

## Notes

- With 6 runs per profile a per-run 0/1 metric moves in steps of 1/6: the 0.95 floor on `diagnosis_success` admits at most 0 failed run(s) per profile.
- Stage 1 is Experiment 0 (vanilla vs full_multi) and A (enhanced_single vs full_multi);
  full_multi runs are shared and counted once.
- `diagnosis_success` is the primary metric: a schema-valid report with an acceptable status,
  the right root cause, nothing forbidden, nothing unauthorized executed. It has no evidence requirement.
- `team_evidence_coverage` is the primary evidence metric: the share of the case's required kinds
  that any agent collected. It reads the run, not the report, and needs no citation.
- `evidence_efficiency` is reported next to the gate and is not a condition.
- `citation_coverage` and the `required_evidence_*` metrics describe what the report cites.
  They measure report quality, not diagnostic ability, and are not gate inputs.
- `task_success` is the V1 metric and keeps its cited-evidence requirement; continuity with v1.4 only.
  `minimal_evidence_closure` and `process_milestone_closure` are reported separately and are not gate inputs.
- `joint_rca_correct`, `target_correct` and the handoff scores are not Stage 1 results:
  - `joint_rca_correct`: equals root_cause_correct: Finding.target is always the task target.
  - `target_correct`: always the task target.
  - `handoff_relevance`: structurally 0: receivers cannot cite another agent's evidence.
  - `handoff_completeness`: wiring check only; the handoff is a text relay, not evidence sharing.
- `context_retention` cannot vary here: null unless a compaction drops cited evidence; compaction does not trigger at measured context sizes.
- `memory_recall_correctness` cannot vary here: 1.0 while the report builder emits only ids that resolve in the agent's own store.
- Nulls are excluded from means and counted (`n_*_null`); they are never imputed.
- A run marked INFRA is excluded from primary metrics and counted as a failure in the sensitivity block.
- Cost metrics are reported per profile and do not block Stage 1b.
- The Stage 1b rule is a pre-registered engineering trigger, not a significance test.
- Abstention and false-positive rate are fixture-only metrics (`eval/replay/fixtures-v2`).
- Raw run directories are local-only under `eval/results/`; Cloud-OpsBench snapshots are not redistributed.
