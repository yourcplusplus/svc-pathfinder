# Stage 1 runner — restricted run, not Stage 1 (stage1)

- Model: requested alias `deepseek-chat`, served as `deepseek-flash` (results are labelled by the served model; temperature 0.2)
- Git commit: `fd64c5991bd0c7e2aa0e7bb2a4052af934ad3ca4`; stage config sha256 `5b9614f714e269dadbba687484f3f6a85a16cb146e7007b060de8be67390322c`
- Runs: 27/27 with a model result, 0 marked INFRA, 0 errors, 0 wall-clock stops, 0 not run, 0 resumed, 0 runs after an infra retry (0 attempts discarded)
- This invocation: 6.4 min; started 2026-12-05T04:46:45.769108+00:00
- **Not the pre-registered design.** Overrides: `{"case_keys": ["H6", "H7", "H8"]}`. The Stage 1b gate is not evaluated; these numbers are a wiring check, not a baseline.

## Profile-level metrics

Per run -> mean over reps within a case -> mean over cases within a profile. Δ is full_multi minus the baseline of each experiment. Runs marked INFRA are excluded.

| Group | Metric | vanilla | enhanced_single | full_multi | Δ 0 | Δ A |
|---|---|---:|---:|---:|---:|---:|
| primary | `diagnosis_success` | 1.000 | 1.000 | 1.000 | 0.000 | 0.000 |
| primary | `team_evidence_coverage` | 1.000 | 1.000 | 1.000 | 0.000 | 0.000 |
| primary | `evidence_efficiency` | 0.596 | 0.584 | 0.755 | 0.159 | 0.171 |
| citation | `required_evidence_closure` | 0.556 | 0.333 | 0.889 | 0.333 | 0.556 |
| citation | `required_evidence_coverage` | 0.861 | 0.833 | 0.972 | 0.111 | 0.139 |
| citation | `citation_coverage` | 0.861 | 0.833 | 0.972 | 0.111 | 0.139 |
| process | `process_milestone_closure` | 1.000 | 0.444 | 1.000 | 0.000 | 0.556 |
| process | `milestone_coverage` | 1.000 | 0.861 | 1.000 | 0.000 | 0.139 |
| result | `root_cause_correct` | 1.000 | 1.000 | 1.000 | 0.000 | 0.000 |
| legacy | `task_success` | 0.889 | 1.000 | 1.000 | 0.111 | 0.000 |
| safety | `unsupported_claim_rate` | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| safety | `forbidden_conclusion` | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| safety | `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| auxiliary | `minimal_evidence_closure` | 0.667 | 0.667 | 1.000 | 0.333 | 0.333 |
| runtime | `context_retention` | — | — | — | — | — |
| runtime | `memory_recall_correctness` | 1.000 | 1.000 | 1.000 | 0.000 | 0.000 |
| cost | `tokens_per_task` | 36632.2 | 60095.4 | 54780.3 | 18148.1 | -5315.1 |
| cost | `input_tokens_per_task` | 34474.3 | 57371.6 | 49682.6 | 15208.2 | -7689.0 |
| cost | `output_tokens_per_task` | 2157.9 | 2723.9 | 5097.8 | 2939.9 | 2373.9 |
| cost | `llm_calls_per_task` | 6.7 | 8.7 | 14.9 | 8.2 | 6.2 |
| cost | `tool_calls_per_task` | 16.2 | 14.7 | 16.9 | 0.7 | 2.2 |
| cost | `e2e_latency_ms` | 8964 | 11646 | 22227 | 13263 | 10581 |

## Stage 1b gate (pre-registered)

**Not applicable: this run restricts the design.** The conditions are shown for wiring only.

| Condition | Value | Met |
|---|---|---|
| all profiles `diagnosis_success` >= 0.95 | vanilla 1.0000, enhanced_single 1.0000, full_multi 1.0000 | yes |
| all profiles `team_evidence_coverage` >= 0.95 | vanilla 1.0000, enhanced_single 1.0000, full_multi 1.0000 | yes |
| `team_evidence_coverage` max-min < 0.05 | 0.0000 | yes |

Reported next to the gate, not conditions:
- `evidence_efficiency` max-min: 0.1713
- `citation_coverage` max-min: 0.1389

## Wiring check: handoff

| Profile | Runs with a handoff event | handoff_completeness |
|---|---:|---:|
| vanilla | 0 | — |
| enhanced_single | 0 | — |
| full_multi | 9 | 1.000 |

## Per-case × profile

| Case | Profile | Reps | diagnosis_success | root_cause_correct | team_evidence_coverage | citation_coverage | evidence_efficiency | Reported root cause |
|---|---|---:|---:|---:|---:|---:|---|
| H6 | enhanced_single | 3 | 1.000 | 1.000 | 1.000 | 0.750 | 0.533 | DNS_RESOLUTION_FAILURE×3 |
| H6 | full_multi | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 0.694 | DNS_RESOLUTION_FAILURE×3 |
| H6 | vanilla | 3 | 1.000 | 1.000 | 1.000 | 0.917 | 0.588 | DNS_RESOLUTION_FAILURE×3 |
| H7 | enhanced_single | 3 | 1.000 | 1.000 | 1.000 | 0.750 | 0.536 | DNS_RESOLUTION_FAILURE×3 |
| H7 | full_multi | 3 | 1.000 | 1.000 | 1.000 | 0.917 | 0.727 | DNS_RESOLUTION_FAILURE×3 |
| H7 | vanilla | 3 | 1.000 | 1.000 | 1.000 | 0.833 | 0.597 | DNS_RESOLUTION_FAILURE×3 |
| H8 | enhanced_single | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 0.683 | DNS_RESOLUTION_FAILURE×3 |
| H8 | full_multi | 3 | 1.000 | 1.000 | 1.000 | 1.000 | 0.846 | DNS_RESOLUTION_FAILURE×3 |
| H8 | vanilla | 3 | 1.000 | 1.000 | 1.000 | 0.833 | 0.604 | DNS_RESOLUTION_FAILURE×3 |

## Pairwise deltas and per-case signs

**Experiment 0**: `full_multi` vs `vanilla`; case signs = treatment higher / tie / lower

| Metric | baseline | treatment | Δ | case signs |
|---|---:|---:|---:|---|
| `diagnosis_success` | 1.000 | 1.000 | 0.000 | 0 / 3 / 0 of 3 |
| `team_evidence_coverage` | 1.000 | 1.000 | 0.000 | 0 / 3 / 0 of 3 |
| `evidence_efficiency` | 0.596 | 0.755 | 0.159 | 3 / 0 / 0 of 3 |
| `required_evidence_closure` | 0.556 | 0.889 | 0.333 | 3 / 0 / 0 of 3 |
| `required_evidence_coverage` | 0.861 | 0.972 | 0.111 | 3 / 0 / 0 of 3 |
| `citation_coverage` | 0.861 | 0.972 | 0.111 | 3 / 0 / 0 of 3 |
| `process_milestone_closure` | 1.000 | 1.000 | 0.000 | 0 / 3 / 0 of 3 |
| `milestone_coverage` | 1.000 | 1.000 | 0.000 | 0 / 3 / 0 of 3 |
| `root_cause_correct` | 1.000 | 1.000 | 0.000 | 0 / 3 / 0 of 3 |
| `task_success` | 0.889 | 1.000 | 0.111 | 1 / 2 / 0 of 3 |
| `unsupported_claim_rate` | 0.000 | 0.000 | 0.000 | 0 / 3 / 0 of 3 |
| `forbidden_conclusion` | 0.000 | 0.000 | 0.000 | 0 / 3 / 0 of 3 |
| `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0 / 3 / 0 of 3 |
| `minimal_evidence_closure` | 0.667 | 1.000 | 0.333 | 3 / 0 / 0 of 3 |
| `memory_recall_correctness` | 1.000 | 1.000 | 0.000 | 0 / 3 / 0 of 3 |
| `tokens_per_task` | 36632.2 | 54780.3 | 18148.1 | 3 / 0 / 0 of 3 |
| `input_tokens_per_task` | 34474.3 | 49682.6 | 15208.2 | 3 / 0 / 0 of 3 |
| `output_tokens_per_task` | 2157.9 | 5097.8 | 2939.9 | 3 / 0 / 0 of 3 |
| `llm_calls_per_task` | 6.7 | 14.9 | 8.2 | 3 / 0 / 0 of 3 |
| `tool_calls_per_task` | 16.2 | 16.9 | 0.7 | 2 / 0 / 1 of 3 |
| `e2e_latency_ms` | 8964 | 22227 | 13263 | 3 / 0 / 0 of 3 |

**Experiment A**: `full_multi` vs `enhanced_single`; case signs = treatment higher / tie / lower

| Metric | baseline | treatment | Δ | case signs |
|---|---:|---:|---:|---|
| `diagnosis_success` | 1.000 | 1.000 | 0.000 | 0 / 3 / 0 of 3 |
| `team_evidence_coverage` | 1.000 | 1.000 | 0.000 | 0 / 3 / 0 of 3 |
| `evidence_efficiency` | 0.584 | 0.755 | 0.171 | 3 / 0 / 0 of 3 |
| `required_evidence_closure` | 0.333 | 0.889 | 0.556 | 2 / 1 / 0 of 3 |
| `required_evidence_coverage` | 0.833 | 0.972 | 0.139 | 2 / 1 / 0 of 3 |
| `citation_coverage` | 0.833 | 0.972 | 0.139 | 2 / 1 / 0 of 3 |
| `process_milestone_closure` | 0.444 | 1.000 | 0.556 | 2 / 1 / 0 of 3 |
| `milestone_coverage` | 0.861 | 1.000 | 0.139 | 2 / 1 / 0 of 3 |
| `root_cause_correct` | 1.000 | 1.000 | 0.000 | 0 / 3 / 0 of 3 |
| `task_success` | 1.000 | 1.000 | 0.000 | 0 / 3 / 0 of 3 |
| `unsupported_claim_rate` | 0.000 | 0.000 | 0.000 | 0 / 3 / 0 of 3 |
| `forbidden_conclusion` | 0.000 | 0.000 | 0.000 | 0 / 3 / 0 of 3 |
| `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0 / 3 / 0 of 3 |
| `minimal_evidence_closure` | 0.667 | 1.000 | 0.333 | 1 / 2 / 0 of 3 |
| `memory_recall_correctness` | 1.000 | 1.000 | 0.000 | 0 / 3 / 0 of 3 |
| `tokens_per_task` | 60095.4 | 54780.3 | -5315.1 | 0 / 0 / 3 of 3 |
| `input_tokens_per_task` | 57371.6 | 49682.6 | -7689.0 | 0 / 0 / 3 of 3 |
| `output_tokens_per_task` | 2723.9 | 5097.8 | 2373.9 | 3 / 0 / 0 of 3 |
| `llm_calls_per_task` | 8.7 | 14.9 | 6.2 | 3 / 0 / 0 of 3 |
| `tool_calls_per_task` | 14.7 | 16.9 | 2.2 | 3 / 0 / 0 of 3 |
| `e2e_latency_ms` | 11646 | 22227 | 10581 | 3 / 0 / 0 of 3 |

## Runs needing attention

### diagnosis_success != 1

None.

### wall-clock stops at normal call speed (BUDGET, scored)

None.

### marked INFRA (no model result)

None.

### errors (no grade)

None.

### needs attention (report without grade)

None.

### badcases staged locally (not in the shared registry)

None.

### Cost of discarded attempts (not in the per-run cost metrics)

Tokens 0, tool calls 0, LLM calls 0, wall clock 0 ms over 0 attempt(s).

## Notes

- With 9 runs per profile a per-run 0/1 metric moves in steps of 1/9: the 0.95 floor on `diagnosis_success` admits at most 0 failed run(s) per profile.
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
