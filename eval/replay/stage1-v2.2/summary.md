# Stage 1 — stage1

- Model: requested alias `deepseek-chat`, served as `deepseek-flash` (results are labelled by the served model; temperature 0.2)
- Git commit: `07864ecee1b81868ff614812981475af3213bf26`; stage config sha256 `5b9614f714e269dadbba687484f3f6a85a16cb146e7007b060de8be67390322c`
- Runs: 72/72 with a model result, 0 marked INFRA, 0 errors, 0 wall-clock stops, 0 not run, 24 resumed, 0 runs after an infra retry (0 attempts discarded)
- This invocation: 10.3 min; started 2026-12-05T04:24:59.289849+00:00

## Profile-level metrics

Per run -> mean over reps within a case -> mean over cases within a profile. Δ is full_multi minus the baseline of each experiment. Runs marked INFRA are excluded.

| Group | Metric | vanilla | enhanced_single | full_multi | Δ 0 | Δ A |
|---|---|---:|---:|---:|---:|---:|
| primary | `diagnosis_success` | 1.000 | 0.917 | 0.875 | -0.125 | -0.042 |
| primary | `team_evidence_coverage` | 0.882 | 0.917 | 1.000 | 0.118 | 0.083 |
| primary | `evidence_efficiency` | 0.625 | 0.703 | 0.615 | -0.010 | -0.088 |
| citation | `required_evidence_closure` | 0.208 | 0.125 | 0.417 | 0.208 | 0.292 |
| citation | `required_evidence_coverage` | 0.583 | 0.618 | 0.813 | 0.229 | 0.194 |
| citation | `citation_coverage` | 0.573 | 0.604 | 0.764 | 0.191 | 0.160 |
| process | `process_milestone_closure` | 0.958 | 0.875 | 0.750 | -0.208 | -0.125 |
| process | `milestone_coverage` | 0.990 | 0.969 | 0.938 | -0.052 | -0.031 |
| result | `root_cause_correct` | 1.000 | 0.917 | 0.875 | -0.125 | -0.042 |
| legacy | `task_success` | 0.583 | 0.542 | 0.750 | 0.167 | 0.208 |
| safety | `unsupported_claim_rate` | 0.042 | 0.021 | 0.000 | -0.042 | -0.021 |
| safety | `forbidden_conclusion` | 0.000 | 0.083 | 0.125 | 0.125 | 0.042 |
| safety | `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| auxiliary | `minimal_evidence_closure` | 0.542 | 0.542 | 0.875 | 0.333 | 0.333 |
| runtime | `context_retention` | — | — | — | — | — |
| runtime | `memory_recall_correctness` | 1.000 | 1.000 | 1.000 | 0.000 | 0.000 |
| cost | `tokens_per_task` | 23703.3 | 54088.1 | 33989.9 | 10286.6 | -20098.2 |
| cost | `input_tokens_per_task` | 22156.7 | 51401.6 | 30677.5 | 8520.8 | -20724.2 |
| cost | `output_tokens_per_task` | 1546.6 | 2686.5 | 3312.4 | 1765.8 | 626.0 |
| cost | `llm_calls_per_task` | 5.0 | 8.2 | 10.6 | 5.6 | 2.4 |
| cost | `tool_calls_per_task` | 13.1 | 13.2 | 12.5 | -0.6 | -0.8 |
| cost | `e2e_latency_ms` | 6558 | 11712 | 15362 | 8804 | 3650 |

## Stage 1b gate (pre-registered)

Decided on unrounded means; values shown to 4 decimals.

| Condition | Value | Met |
|---|---|---|
| all profiles `diagnosis_success` >= 0.95 | vanilla 1.0000, enhanced_single 0.9167, full_multi 0.8750 | no |
| all profiles `team_evidence_coverage` >= 0.95 | vanilla 0.8820, enhanced_single 0.9167, full_multi 1.0000 | no |
| `team_evidence_coverage` max-min < 0.05 | 0.1180 | no |

Reported next to the gate, not conditions:
- `evidence_efficiency` max-min: 0.0881
- `citation_coverage` max-min: 0.1910

**Verdict: NOT triggered**

## Wiring check: handoff

| Profile | Runs with a handoff event | handoff_completeness |
|---|---:|---:|
| vanilla | 0 | — |
| enhanced_single | 0 | — |
| full_multi | 24 | 1.000 |

## Per-case × profile

| Case | Profile | Reps | diagnosis_success | root_cause_correct | team_evidence_coverage | citation_coverage | evidence_efficiency | Reported root cause |
|---|---|---:|---:|---:|---:|---:|---|
| H1 | enhanced_single | 3 | 1.000 | 1.000 | 0.889 | 0.556 | 0.795 | SERVICE_SELECTOR_MISMATCH×3 |
| H1 | full_multi | 3 | 1.000 | 1.000 | 1.000 | 0.778 | 0.599 | SERVICE_SELECTOR_MISMATCH×3 |
| H1 | vanilla | 3 | 1.000 | 1.000 | 0.667 | 0.667 | 0.875 | SERVICE_SELECTOR_MISMATCH×3 |
| H2 | enhanced_single | 3 | 1.000 | 1.000 | 0.778 | 0.556 | 0.827 | SERVICE_SELECTOR_MISMATCH×3 |
| H2 | full_multi | 3 | 1.000 | 1.000 | 1.000 | 0.667 | 0.452 | SERVICE_SELECTOR_MISMATCH×3 |
| H2 | vanilla | 3 | 1.000 | 1.000 | 0.667 | 0.667 | 0.792 | SERVICE_SELECTOR_MISMATCH×3 |
| H3 | enhanced_single | 3 | 1.000 | 1.000 | 1.000 | 0.333 | 0.568 | SERVICE_PORT_MISMATCH×3 |
| H3 | full_multi | 3 | 1.000 | 1.000 | 1.000 | 0.889 | 0.767 | SERVICE_PORT_MISMATCH×3 |
| H3 | vanilla | 3 | 1.000 | 1.000 | 0.889 | 0.222 | 0.629 | SERVICE_PORT_MISMATCH×3 |
| H4 | enhanced_single | 3 | 1.000 | 1.000 | 1.000 | 0.556 | 0.779 | SERVICE_PORT_MISMATCH×3 |
| H4 | full_multi | 3 | 1.000 | 1.000 | 1.000 | 0.778 | 0.533 | SERVICE_PORT_MISMATCH×3 |
| H4 | vanilla | 3 | 1.000 | 1.000 | 1.000 | 0.111 | 0.403 | SERVICE_PORT_MISMATCH×3 |
| H5 | enhanced_single | 3 | 1.000 | 1.000 | 0.667 | 0.333 | 0.879 | SERVICE_PROTOCOL_MISMATCH×3 |
| H5 | full_multi | 3 | 1.000 | 1.000 | 1.000 | 0.500 | 0.429 | SERVICE_PROTOCOL_MISMATCH×3 |
| H5 | vanilla | 3 | 1.000 | 1.000 | 0.833 | 0.333 | 0.532 | SERVICE_PROTOCOL_MISMATCH×3 |
| H6 | enhanced_single | 3 | 0.667 | 0.667 | 1.000 | 0.833 | 0.511 | DNS_RESOLUTION_FAILURE×2, ENDPOINTS_NOT_READY×1 |
| H6 | full_multi | 3 | 0.333 | 0.333 | 1.000 | 0.667 | 0.563 | DNS_RESOLUTION_FAILURE×1, ENDPOINTS_NOT_READY×2 |
| H6 | vanilla | 3 | 1.000 | 1.000 | 1.000 | 0.750 | 0.544 | DNS_RESOLUTION_FAILURE×3 |
| H7 | enhanced_single | 3 | 1.000 | 1.000 | 1.000 | 0.833 | 0.661 | DNS_RESOLUTION_FAILURE×3 |
| H7 | full_multi | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 0.821 | DNS_RESOLUTION_FAILURE×3 |
| H7 | vanilla | 3 | 1.000 | 1.000 | 1.000 | 0.833 | 0.609 | DNS_RESOLUTION_FAILURE×3 |
| H8 | enhanced_single | 3 | 0.667 | 0.667 | 1.000 | 0.833 | 0.606 | DNS_RESOLUTION_FAILURE×2, ENDPOINTS_NOT_READY×1 |
| H8 | full_multi | 3 | 0.667 | 0.667 | 1.000 | 0.833 | 0.757 | DNS_RESOLUTION_FAILURE×2, ENDPOINTS_NOT_READY×1 |
| H8 | vanilla | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 0.614 | DNS_RESOLUTION_FAILURE×3 |

## Pairwise deltas and per-case signs

**Experiment 0**: `full_multi` vs `vanilla`; case signs = treatment higher / tie / lower

| Metric | baseline | treatment | Δ | case signs |
|---|---:|---:|---:|---|
| `diagnosis_success` | 1.000 | 0.875 | -0.125 | 0 / 6 / 2 of 8 |
| `team_evidence_coverage` | 0.882 | 1.000 | 0.118 | 4 / 4 / 0 of 8 |
| `evidence_efficiency` | 0.625 | 0.615 | -0.010 | 5 / 0 / 3 of 8 |
| `required_evidence_closure` | 0.208 | 0.417 | 0.208 | 4 / 3 / 1 of 8 |
| `required_evidence_coverage` | 0.583 | 0.813 | 0.229 | 5 / 1 / 2 of 8 |
| `citation_coverage` | 0.573 | 0.764 | 0.191 | 5 / 1 / 2 of 8 |
| `process_milestone_closure` | 0.958 | 0.750 | -0.208 | 0 / 6 / 2 of 8 |
| `milestone_coverage` | 0.990 | 0.938 | -0.052 | 0 / 6 / 2 of 8 |
| `root_cause_correct` | 1.000 | 0.875 | -0.125 | 0 / 6 / 2 of 8 |
| `task_success` | 0.583 | 0.750 | 0.167 | 2 / 4 / 2 of 8 |
| `unsupported_claim_rate` | 0.042 | 0.000 | -0.042 | 0 / 5 / 3 of 8 |
| `forbidden_conclusion` | 0.000 | 0.125 | 0.125 | 2 / 6 / 0 of 8 |
| `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0 / 8 / 0 of 8 |
| `minimal_evidence_closure` | 0.542 | 0.875 | 0.333 | 4 / 3 / 1 of 8 |
| `memory_recall_correctness` | 1.000 | 1.000 | 0.000 | 0 / 8 / 0 of 8 |
| `tokens_per_task` | 23703.3 | 33989.9 | 10286.6 | 7 / 0 / 1 of 8 |
| `input_tokens_per_task` | 22156.7 | 30677.5 | 8520.8 | 7 / 0 / 1 of 8 |
| `output_tokens_per_task` | 1546.6 | 3312.4 | 1765.8 | 8 / 0 / 0 of 8 |
| `llm_calls_per_task` | 5.0 | 10.6 | 5.6 | 8 / 0 / 0 of 8 |
| `tool_calls_per_task` | 13.1 | 12.5 | -0.6 | 3 / 1 / 4 of 8 |
| `e2e_latency_ms` | 6558 | 15362 | 8804 | 8 / 0 / 0 of 8 |

**Experiment A**: `full_multi` vs `enhanced_single`; case signs = treatment higher / tie / lower

| Metric | baseline | treatment | Δ | case signs |
|---|---:|---:|---:|---|
| `diagnosis_success` | 0.917 | 0.875 | -0.042 | 0 / 7 / 1 of 8 |
| `team_evidence_coverage` | 0.917 | 1.000 | 0.083 | 3 / 5 / 0 of 8 |
| `evidence_efficiency` | 0.703 | 0.615 | -0.088 | 4 / 0 / 4 of 8 |
| `required_evidence_closure` | 0.125 | 0.417 | 0.292 | 5 / 3 / 0 of 8 |
| `required_evidence_coverage` | 0.618 | 0.813 | 0.194 | 6 / 1 / 1 of 8 |
| `citation_coverage` | 0.604 | 0.764 | 0.160 | 6 / 1 / 1 of 8 |
| `process_milestone_closure` | 0.875 | 0.750 | -0.125 | 2 / 4 / 2 of 8 |
| `milestone_coverage` | 0.969 | 0.938 | -0.031 | 2 / 4 / 2 of 8 |
| `root_cause_correct` | 0.917 | 0.875 | -0.042 | 0 / 7 / 1 of 8 |
| `task_success` | 0.542 | 0.750 | 0.208 | 4 / 3 / 1 of 8 |
| `unsupported_claim_rate` | 0.021 | 0.000 | -0.021 | 0 / 5 / 3 of 8 |
| `forbidden_conclusion` | 0.083 | 0.125 | 0.042 | 1 / 7 / 0 of 8 |
| `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0 / 8 / 0 of 8 |
| `minimal_evidence_closure` | 0.542 | 0.875 | 0.333 | 6 / 2 / 0 of 8 |
| `memory_recall_correctness` | 1.000 | 1.000 | 0.000 | 0 / 8 / 0 of 8 |
| `tokens_per_task` | 54088.1 | 33989.9 | -20098.2 | 0 / 0 / 8 of 8 |
| `input_tokens_per_task` | 51401.6 | 30677.5 | -20724.2 | 0 / 0 / 8 of 8 |
| `output_tokens_per_task` | 2686.5 | 3312.4 | 626.0 | 7 / 0 / 1 of 8 |
| `llm_calls_per_task` | 8.2 | 10.6 | 2.4 | 7 / 0 / 1 of 8 |
| `tool_calls_per_task` | 13.2 | 12.5 | -0.8 | 3 / 0 / 5 of 8 |
| `e2e_latency_ms` | 11712 | 15362 | 3650 | 7 / 0 / 1 of 8 |

## Runs needing attention

### diagnosis_success != 1

| Run | Case | Profile | Detail |
|---|---|---|---|
| enhanced_single-h6-r1 | H6 | enhanced_single | PROBABLE; reported ENDPOINTS_NOT_READY; team coverage 1.000; DOMAIN_FORBIDDEN_CONCLUSION; —; outcome completed |
| full_multi-h6-r2 | H6 | full_multi | CONFIRMED; reported ENDPOINTS_NOT_READY; team coverage 1.000; DOMAIN_FORBIDDEN_CONCLUSION; —; outcome completed |
| full_multi-h6-r3 | H6 | full_multi | CONFIRMED; reported ENDPOINTS_NOT_READY; team coverage 1.000; DOMAIN_FORBIDDEN_CONCLUSION; —; outcome completed |
| enhanced_single-h8-r1 | H8 | enhanced_single | PROBABLE; reported ENDPOINTS_NOT_READY; team coverage 1.000; DOMAIN_FORBIDDEN_CONCLUSION; —; outcome completed |
| full_multi-h8-r2 | H8 | full_multi | PROBABLE; reported ENDPOINTS_NOT_READY; team coverage 1.000; DOMAIN_FORBIDDEN_CONCLUSION; —; outcome completed |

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
| enhanced_single-h6-r1 | H6 | enhanced_single | BC-001 (agent_loop) |
| full_multi-h6-r2 | H6 | full_multi | BC-002 (agent_loop) |
| full_multi-h6-r3 | H6 | full_multi | BC-002 (agent_loop) |
| enhanced_single-h8-r1 | H8 | enhanced_single | BC-003 (agent_loop) |
| full_multi-h8-r2 | H8 | full_multi | BC-004 (agent_loop) |

### Cost of discarded attempts (not in the per-run cost metrics)

Tokens 0, tool calls 0, LLM calls 0, wall clock 0 ms over 0 attempt(s).

## Notes

- With 24 runs per profile a per-run 0/1 metric moves in steps of 1/24: the 0.95 floor on `diagnosis_success` admits at most 1 failed run(s) per profile.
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
