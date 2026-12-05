# BC-009 reproduction

- case: `trainticket/service/20`
- profile: `enhanced_single`
- failure_stage: `agent_loop`
- failure_class: `DOMAIN_FORBIDDEN_CONCLUSION`
- source runs: ['eval/results/stage1-v2.2/runs/enhanced_single-h6-r1', 'eval/results/stage1-v2.2/runs/enhanced_single-h8-r1', 'eval/results/stage1-v2.2/runs/full_multi-h6-r2', 'eval/results/stage1-v2.2/runs/full_multi-h6-r3', 'eval/results/stage1-v2.2/runs/full_multi-h8-r2']

Reproduce with the deterministic fixture or ScriptedLLM test linked
in `regression_test` after the fix. Raw benchmark data stays local.
