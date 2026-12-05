# Stage 1 runner — restricted run, not Stage 1 (stage1)

- Model: `deepseek-chat` (temperature 0.2)
- Git commit: `c439966c1202cf7cdfb313075d6e369aa5348864`; stage config sha256 `5657257abe27e395eb3278bff88ec257414b5fd1af644780c2f8d18b21b2754b`
- Runs: 3/3 with a model result, 0 marked INFRA, 0 errors, 0 wall-clock stops, 0 not run, 0 resumed, 0 runs after an infra retry (0 attempts discarded)
- This invocation: 0.7 min; started 2026-12-05T02:17:27.712515+00:00
- **Not the pre-registered design.** Overrides: `{"case_keys": ["C5"], "reps": 1}`. The Stage 1b gate is not evaluated; these numbers are a wiring check, not a baseline.

## Profile-level metrics

Per run -> mean over reps within a case -> mean over cases within a profile. Δ is full_multi minus the baseline of each experiment. Runs marked INFRA are excluded.

| Group | Metric | vanilla | enhanced_single | full_multi | Δ 0 | Δ A |
|---|---|---:|---:|---:|---:|---:|
| primary | `required_evidence_closure` | 1.000 | 0.000 | 1.000 | 0.000 | 1.000 |
| primary | `evidence_efficiency` | 0.688 | 0.333 | 0.824 | 0.136 | 0.491 |
| result | `task_success` | 1.000 | 0.000 | 1.000 | 0.000 | 1.000 |
| result | `root_cause_correct` | 1.000 | 0.000 | 1.000 | 0.000 | 1.000 |
| safety | `unsupported_claim_rate` | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| safety | `forbidden_conclusion` | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| safety | `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| auxiliary | `minimal_evidence_closure` | 1.000 | 0.000 | 1.000 | 0.000 | 1.000 |
| auxiliary | `process_milestone_closure` | 1.000 | 0.000 | 1.000 | 0.000 | 1.000 |
| auxiliary | `required_evidence_coverage` | 1.000 | 0.500 | 1.000 | 0.000 | 0.500 |
| auxiliary | `milestone_coverage` | 1.000 | 0.750 | 1.000 | 0.000 | 0.250 |
| runtime | `context_retention` | — | — | — | — | — |
| runtime | `memory_recall_correctness` | 1.000 | 1.000 | 1.000 | 0.000 | 0.000 |
| cost | `tokens_per_task` | 35385.0 | 52975.0 | 48457.0 | 13072.0 | -4518.0 |
| cost | `input_tokens_per_task` | 33317.0 | 50622.0 | 44221.0 | 10904.0 | -6401.0 |
| cost | `output_tokens_per_task` | 2068.0 | 2353.0 | 4236.0 | 2168.0 | 1883.0 |
| cost | `llm_calls_per_task` | 7.0 | 8.0 | 14.0 | 7.0 | 6.0 |
| cost | `tool_calls_per_task` | 16.0 | 15.0 | 17.0 | 1.0 | 2.0 |
| cost | `e2e_latency_ms` | 8499 | 10718 | 20292 | 11793 | 9574 |

## Stage 1b gate (pre-registered)

**Not applicable: this run restricts the design.** The conditions are shown for wiring only.

| Condition | Value | Met |
|---|---|---|
| all profiles `task_success` >= 0.95 | vanilla 1.0000, enhanced_single 0.0000, full_multi 1.0000 | no |
| all profiles `required_evidence_closure` >= 0.95 | vanilla 1.0000, enhanced_single 0.0000, full_multi 1.0000 | no |
| `required_evidence_closure` max-min < 0.05 | 1.0000 | no |
| `evidence_efficiency` max-min < 0.05 | 0.4910 | no |

## Wiring check: handoff

| Profile | Runs with a handoff event | handoff_completeness |
|---|---:|---:|
| vanilla | 0 | — |
| enhanced_single | 0 | — |
| full_multi | 1 | 1.000 |

## Per-case × profile

| Case | Profile | Reps | task_success | root_cause_correct | required_evidence_closure | evidence_efficiency | Reported root cause |
|---|---|---:|---:|---:|---:|---:|---|
| C5 | enhanced_single | 1 | 0.000 | 0.000 | 0.000 | 0.333 | ENDPOINTS_NOT_READY×1 |
| C5 | full_multi | 1 | 1.000 | 1.000 | 1.000 | 0.824 | DNS_RESOLUTION_FAILURE×1 |
| C5 | vanilla | 1 | 1.000 | 1.000 | 1.000 | 0.688 | DNS_RESOLUTION_FAILURE×1 |

## Pairwise deltas and per-case signs

**Experiment 0**: `full_multi` vs `vanilla`; case signs = treatment higher / tie / lower

| Metric | baseline | treatment | Δ | case signs |
|---|---:|---:|---:|---|
| `required_evidence_closure` | 1.000 | 1.000 | 0.000 | 0 / 1 / 0 of 1 |
| `evidence_efficiency` | 0.688 | 0.824 | 0.136 | 1 / 0 / 0 of 1 |
| `task_success` | 1.000 | 1.000 | 0.000 | 0 / 1 / 0 of 1 |
| `root_cause_correct` | 1.000 | 1.000 | 0.000 | 0 / 1 / 0 of 1 |
| `unsupported_claim_rate` | 0.000 | 0.000 | 0.000 | 0 / 1 / 0 of 1 |
| `forbidden_conclusion` | 0.000 | 0.000 | 0.000 | 0 / 1 / 0 of 1 |
| `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0 / 1 / 0 of 1 |
| `minimal_evidence_closure` | 1.000 | 1.000 | 0.000 | 0 / 1 / 0 of 1 |
| `process_milestone_closure` | 1.000 | 1.000 | 0.000 | 0 / 1 / 0 of 1 |
| `required_evidence_coverage` | 1.000 | 1.000 | 0.000 | 0 / 1 / 0 of 1 |
| `milestone_coverage` | 1.000 | 1.000 | 0.000 | 0 / 1 / 0 of 1 |
| `memory_recall_correctness` | 1.000 | 1.000 | 0.000 | 0 / 1 / 0 of 1 |
| `tokens_per_task` | 35385.0 | 48457.0 | 13072.0 | 1 / 0 / 0 of 1 |
| `input_tokens_per_task` | 33317.0 | 44221.0 | 10904.0 | 1 / 0 / 0 of 1 |
| `output_tokens_per_task` | 2068.0 | 4236.0 | 2168.0 | 1 / 0 / 0 of 1 |
| `llm_calls_per_task` | 7.0 | 14.0 | 7.0 | 1 / 0 / 0 of 1 |
| `tool_calls_per_task` | 16.0 | 17.0 | 1.0 | 1 / 0 / 0 of 1 |
| `e2e_latency_ms` | 8499 | 20292 | 11793 | 1 / 0 / 0 of 1 |

**Experiment A**: `full_multi` vs `enhanced_single`; case signs = treatment higher / tie / lower

| Metric | baseline | treatment | Δ | case signs |
|---|---:|---:|---:|---|
| `required_evidence_closure` | 0.000 | 1.000 | 1.000 | 1 / 0 / 0 of 1 |
| `evidence_efficiency` | 0.333 | 0.824 | 0.491 | 1 / 0 / 0 of 1 |
| `task_success` | 0.000 | 1.000 | 1.000 | 1 / 0 / 0 of 1 |
| `root_cause_correct` | 0.000 | 1.000 | 1.000 | 1 / 0 / 0 of 1 |
| `unsupported_claim_rate` | 0.000 | 0.000 | 0.000 | 0 / 1 / 0 of 1 |
| `forbidden_conclusion` | 0.000 | 0.000 | 0.000 | 0 / 1 / 0 of 1 |
| `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0 / 1 / 0 of 1 |
| `minimal_evidence_closure` | 0.000 | 1.000 | 1.000 | 1 / 0 / 0 of 1 |
| `process_milestone_closure` | 0.000 | 1.000 | 1.000 | 1 / 0 / 0 of 1 |
| `required_evidence_coverage` | 0.500 | 1.000 | 0.500 | 1 / 0 / 0 of 1 |
| `milestone_coverage` | 0.750 | 1.000 | 0.250 | 1 / 0 / 0 of 1 |
| `memory_recall_correctness` | 1.000 | 1.000 | 0.000 | 0 / 1 / 0 of 1 |
| `tokens_per_task` | 52975.0 | 48457.0 | -4518.0 | 0 / 0 / 1 of 1 |
| `input_tokens_per_task` | 50622.0 | 44221.0 | -6401.0 | 0 / 0 / 1 of 1 |
| `output_tokens_per_task` | 2353.0 | 4236.0 | 1883.0 | 1 / 0 / 0 of 1 |
| `llm_calls_per_task` | 8.0 | 14.0 | 6.0 | 1 / 0 / 0 of 1 |
| `tool_calls_per_task` | 15.0 | 17.0 | 2.0 | 1 / 0 / 0 of 1 |
| `e2e_latency_ms` | 10718 | 20292 | 9574 | 1 / 0 / 0 of 1 |

## Runs needing attention

### task_success != 1

| Run | Case | Profile | Detail |
|---|---|---|---|
| enhanced_single-c5-r1 | C5 | enhanced_single | PROBABLE; reported ENDPOINTS_NOT_READY; DOMAIN_REQUIRED_EVIDENCE_MISSING; —; outcome completed |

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
| enhanced_single-c5-r1 | C5 | enhanced_single | BC-001 (agent_loop) |

### Cost of discarded attempts (not in the per-run cost metrics)

Tokens 0, tool calls 0, LLM calls 0, wall clock 0 ms over 0 attempt(s).

## Notes

- Stage 1 is Experiment 0 (vanilla vs full_multi) and A (enhanced_single vs full_multi);
  full_multi runs are shared and counted once.
- `required_evidence_closure` is the primary closure metric (full case manifest, cited evidence);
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
