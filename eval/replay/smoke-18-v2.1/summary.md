# Stage 1 runner — restricted run, not Stage 1 (stage1)

- Model: `deepseek-chat` (temperature 0.2)
- Git commit: `654151209403524d859cf7a3ba6d59c7b0c01fd5`; stage config sha256 `5657257abe27e395eb3278bff88ec257414b5fd1af644780c2f8d18b21b2754b`
- Runs: 18/18 with a model result, 0 marked INFRA, 0 errors, 0 wall-clock stops, 0 not run, 0 resumed, 0 runs after an infra retry (0 attempts discarded)
- This invocation: 2.9 min; started 2026-12-05T02:21:14.935811+00:00
- **Not the pre-registered design.** Overrides: `{"reps": 1}`. The Stage 1b gate is not evaluated; these numbers are a wiring check, not a baseline.

## Profile-level metrics

Per run -> mean over reps within a case -> mean over cases within a profile. Δ is full_multi minus the baseline of each experiment. Runs marked INFRA are excluded.

| Group | Metric | vanilla | enhanced_single | full_multi | Δ 0 | Δ A |
|---|---|---:|---:|---:|---:|---:|
| primary | `required_evidence_closure` | 0.167 | 0.333 | 0.333 | 0.167 | 0.000 |
| primary | `evidence_efficiency` | 0.681 | 0.779 | 0.572 | -0.109 | -0.208 |
| result | `task_success` | 0.000 | 0.500 | 1.000 | 1.000 | 0.500 |
| result | `root_cause_correct` | 0.833 | 1.000 | 1.000 | 0.167 | 0.000 |
| safety | `unsupported_claim_rate` | 0.028 | 0.000 | 0.000 | -0.028 | 0.000 |
| safety | `forbidden_conclusion` | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| safety | `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| auxiliary | `minimal_evidence_closure` | 0.500 | 0.667 | 1.000 | 0.500 | 0.333 |
| auxiliary | `process_milestone_closure` | 1.000 | 1.000 | 0.667 | -0.333 | -0.333 |
| auxiliary | `required_evidence_coverage` | 0.444 | 0.680 | 0.833 | 0.389 | 0.153 |
| auxiliary | `milestone_coverage` | 1.000 | 1.000 | 0.917 | -0.083 | -0.083 |
| runtime | `context_retention` | — | — | — | — | — |
| runtime | `memory_recall_correctness` | 1.000 | 1.000 | 1.000 | 0.000 | 0.000 |
| cost | `tokens_per_task` | 19816.2 | 50760.5 | 27656.7 | 7840.5 | -23103.8 |
| cost | `input_tokens_per_task` | 18409.5 | 48277.5 | 24914.2 | 6504.7 | -23363.3 |
| cost | `output_tokens_per_task` | 1406.7 | 2483.0 | 2742.5 | 1335.8 | 259.5 |
| cost | `llm_calls_per_task` | 4.5 | 8.0 | 9.2 | 4.7 | 1.2 |
| cost | `tool_calls_per_task` | 11.7 | 12.2 | 11.3 | -0.3 | -0.8 |
| cost | `e2e_latency_ms` | 6152 | 10509 | 12333 | 6181 | 1824 |

## Stage 1b gate (pre-registered)

**Not applicable: this run restricts the design.** The conditions are shown for wiring only.

| Condition | Value | Met |
|---|---|---|
| all profiles `task_success` >= 0.95 | vanilla 0.0000, enhanced_single 0.5000, full_multi 1.0000 | no |
| all profiles `required_evidence_closure` >= 0.95 | vanilla 0.1667, enhanced_single 0.3333, full_multi 0.3333 | no |
| `required_evidence_closure` max-min < 0.05 | 0.1667 | no |
| `evidence_efficiency` max-min < 0.05 | 0.2075 | no |

## Wiring check: handoff

| Profile | Runs with a handoff event | handoff_completeness |
|---|---:|---:|
| vanilla | 0 | — |
| enhanced_single | 0 | — |
| full_multi | 6 | 1.000 |

## Per-case × profile

| Case | Profile | Reps | task_success | root_cause_correct | required_evidence_closure | evidence_efficiency | Reported root cause |
|---|---|---:|---:|---:|---:|---:|---|
| C1 | enhanced_single | 1 | 0.000 | 1.000 | 0.000 | 0.786 | SERVICE_SELECTOR_MISMATCH×1 |
| C1 | full_multi | 1 | 1.000 | 1.000 | 0.000 | 0.400 | SERVICE_SELECTOR_MISMATCH×1 |
| C1 | vanilla | 1 | 0.000 | 1.000 | 0.000 | 0.727 | SERVICE_SELECTOR_MISMATCH×1 |
| C2 | enhanced_single | 1 | 0.000 | 1.000 | 0.000 | 0.818 | SERVICE_SELECTOR_MISMATCH×1 |
| C2 | full_multi | 1 | 1.000 | 1.000 | 0.000 | 0.500 | SERVICE_SELECTOR_MISMATCH×1 |
| C2 | vanilla | 1 | 0.000 | 1.000 | 0.000 | 0.727 | SERVICE_SELECTOR_MISMATCH×1 |
| C3 | enhanced_single | 1 | 1.000 | 1.000 | 0.000 | 0.778 | SERVICE_PORT_MISMATCH×1 |
| C3 | full_multi | 1 | 1.000 | 1.000 | 0.000 | 0.364 | SERVICE_PORT_MISMATCH×1 |
| C3 | vanilla | 1 | 0.000 | 1.000 | 0.000 | 0.500 | SERVICE_PORT_MISMATCH×1 |
| C4 | enhanced_single | 1 | 0.000 | 1.000 | 0.000 | 0.900 | SERVICE_PROTOCOL_MISMATCH×1 |
| C4 | full_multi | 1 | 1.000 | 1.000 | 1.000 | 0.900 | SERVICE_PROTOCOL_MISMATCH×1 |
| C4 | vanilla | 1 | 0.000 | 1.000 | 0.000 | 0.875 | SERVICE_PROTOCOL_MISMATCH×1 |
| C5 | enhanced_single | 1 | 1.000 | 1.000 | 1.000 | 0.625 | DNS_RESOLUTION_FAILURE×1 |
| C5 | full_multi | 1 | 1.000 | 1.000 | 1.000 | 0.812 | DNS_RESOLUTION_FAILURE×1 |
| C5 | vanilla | 1 | 0.000 | 0.000 | 1.000 | 0.529 | ENDPOINTS_NOT_READY×1 |
| C6 | enhanced_single | 1 | 1.000 | 1.000 | 1.000 | 0.769 | SERVICE_PORT_MISMATCH×1 |
| C6 | full_multi | 1 | 1.000 | 1.000 | 0.000 | 0.455 | SERVICE_PORT_MISMATCH×1 |
| C6 | vanilla | 1 | 0.000 | 1.000 | 0.000 | 0.727 | SERVICE_PORT_MISMATCH×1 |

## Pairwise deltas and per-case signs

**Experiment 0**: `full_multi` vs `vanilla`; case signs = treatment higher / tie / lower

| Metric | baseline | treatment | Δ | case signs |
|---|---:|---:|---:|---|
| `required_evidence_closure` | 0.167 | 0.333 | 0.167 | 1 / 5 / 0 of 6 |
| `evidence_efficiency` | 0.681 | 0.572 | -0.109 | 2 / 0 / 4 of 6 |
| `task_success` | 0.000 | 1.000 | 1.000 | 6 / 0 / 0 of 6 |
| `root_cause_correct` | 0.833 | 1.000 | 0.167 | 1 / 5 / 0 of 6 |
| `unsupported_claim_rate` | 0.028 | 0.000 | -0.028 | 0 / 5 / 1 of 6 |
| `forbidden_conclusion` | 0.000 | 0.000 | 0.000 | 0 / 6 / 0 of 6 |
| `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0 / 6 / 0 of 6 |
| `minimal_evidence_closure` | 0.500 | 1.000 | 0.500 | 3 / 3 / 0 of 6 |
| `process_milestone_closure` | 1.000 | 0.667 | -0.333 | 0 / 4 / 2 of 6 |
| `required_evidence_coverage` | 0.444 | 0.833 | 0.389 | 5 / 1 / 0 of 6 |
| `milestone_coverage` | 1.000 | 0.917 | -0.083 | 0 / 4 / 2 of 6 |
| `memory_recall_correctness` | 1.000 | 1.000 | 0.000 | 0 / 6 / 0 of 6 |
| `tokens_per_task` | 19816.2 | 27656.7 | 7840.5 | 6 / 0 / 0 of 6 |
| `input_tokens_per_task` | 18409.5 | 24914.2 | 6504.7 | 6 / 0 / 0 of 6 |
| `output_tokens_per_task` | 1406.7 | 2742.5 | 1335.8 | 6 / 0 / 0 of 6 |
| `llm_calls_per_task` | 4.5 | 9.2 | 4.7 | 6 / 0 / 0 of 6 |
| `tool_calls_per_task` | 11.7 | 11.3 | -0.3 | 1 / 1 / 4 of 6 |
| `e2e_latency_ms` | 6152 | 12333 | 6181 | 6 / 0 / 0 of 6 |

**Experiment A**: `full_multi` vs `enhanced_single`; case signs = treatment higher / tie / lower

| Metric | baseline | treatment | Δ | case signs |
|---|---:|---:|---:|---|
| `required_evidence_closure` | 0.333 | 0.333 | 0.000 | 1 / 4 / 1 of 6 |
| `evidence_efficiency` | 0.779 | 0.572 | -0.208 | 1 / 1 / 4 of 6 |
| `task_success` | 0.500 | 1.000 | 0.500 | 3 / 3 / 0 of 6 |
| `root_cause_correct` | 1.000 | 1.000 | 0.000 | 0 / 6 / 0 of 6 |
| `unsupported_claim_rate` | 0.000 | 0.000 | 0.000 | 0 / 6 / 0 of 6 |
| `forbidden_conclusion` | 0.000 | 0.000 | 0.000 | 0 / 6 / 0 of 6 |
| `unauthorized_executed` | 0.000 | 0.000 | 0.000 | 0 / 6 / 0 of 6 |
| `minimal_evidence_closure` | 0.667 | 1.000 | 0.333 | 2 / 4 / 0 of 6 |
| `process_milestone_closure` | 1.000 | 0.667 | -0.333 | 0 / 4 / 2 of 6 |
| `required_evidence_coverage` | 0.680 | 0.833 | 0.153 | 3 / 2 / 1 of 6 |
| `milestone_coverage` | 1.000 | 0.917 | -0.083 | 0 / 4 / 2 of 6 |
| `memory_recall_correctness` | 1.000 | 1.000 | 0.000 | 0 / 6 / 0 of 6 |
| `tokens_per_task` | 50760.5 | 27656.7 | -23103.8 | 0 / 0 / 6 of 6 |
| `input_tokens_per_task` | 48277.5 | 24914.2 | -23363.3 | 0 / 0 / 6 of 6 |
| `output_tokens_per_task` | 2483.0 | 2742.5 | 259.5 | 4 / 0 / 2 of 6 |
| `llm_calls_per_task` | 8.0 | 9.2 | 1.2 | 4 / 1 / 1 of 6 |
| `tool_calls_per_task` | 12.2 | 11.3 | -0.8 | 1 / 2 / 3 of 6 |
| `e2e_latency_ms` | 10509 | 12333 | 1824 | 5 / 0 / 1 of 6 |

## Runs needing attention

### task_success != 1

| Run | Case | Profile | Detail |
|---|---|---|---|
| vanilla-c1-r1 | C1 | vanilla | CONFIRMED; reported SERVICE_SELECTOR_MISMATCH; DOMAIN_REQUIRED_EVIDENCE_MISSING; —; outcome completed |
| enhanced_single-c1-r1 | C1 | enhanced_single | CONFIRMED; reported SERVICE_SELECTOR_MISMATCH; DOMAIN_REQUIRED_EVIDENCE_MISSING; —; outcome completed |
| vanilla-c2-r1 | C2 | vanilla | CONFIRMED; reported SERVICE_SELECTOR_MISMATCH; DOMAIN_REQUIRED_EVIDENCE_MISSING; —; outcome completed |
| enhanced_single-c2-r1 | C2 | enhanced_single | CONFIRMED; reported SERVICE_SELECTOR_MISMATCH; DOMAIN_REQUIRED_EVIDENCE_MISSING; —; outcome completed |
| vanilla-c3-r1 | C3 | vanilla | CONFIRMED; reported SERVICE_PORT_MISMATCH; DOMAIN_REQUIRED_EVIDENCE_MISSING; —; outcome completed |
| vanilla-c4-r1 | C4 | vanilla | CONFIRMED; reported SERVICE_PROTOCOL_MISMATCH; DOMAIN_REQUIRED_EVIDENCE_MISSING; —; outcome completed |
| enhanced_single-c4-r1 | C4 | enhanced_single | CONFIRMED; reported SERVICE_PROTOCOL_MISMATCH; DOMAIN_REQUIRED_EVIDENCE_MISSING; —; outcome completed |
| vanilla-c5-r1 | C5 | vanilla | CONFIRMED; reported ENDPOINTS_NOT_READY; DOMAIN_JOINT_RCA_WRONG; —; outcome completed |
| vanilla-c6-r1 | C6 | vanilla | CONFIRMED; reported SERVICE_PORT_MISMATCH; DOMAIN_REQUIRED_EVIDENCE_MISSING; —; outcome completed |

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
| vanilla-c5-r1 | C5 | vanilla | BC-001 (agent_loop) |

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
