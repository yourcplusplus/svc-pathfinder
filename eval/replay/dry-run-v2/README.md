# Stage 1 Dry Run — 1 case × 3 Profiles

日期：2026-12-04
状态：**dry run 完成，未计入 72 runs；Stage 1 未启动。**
Case：C5 `trainticket/service/21`（DNS failure；required_evidence_closure 在 enhanced_single / full_multi 上可达）
Profile：`vanilla` / `enhanced_single` / `full_multi`

## 1. 运行命令

```bash
.venv/bin/python -m svc_pathfinder.eval.dry_run
```

输出：

```text
eval/replay/dry-run-v2/
├── summary.json
└── runs/<run_id>/{report.json,grade.json,trace.jsonl,observations.jsonl,manifest.json}
```

## 2. 检查结果

| 检查 | 结果 |
|---|---|
| Profile flags（trace `run_start` + manifest） | ✅ 三 Profile 一致 |
| Manifest（commit/model/prompt/dataset/profile/budget/membership） | ✅ |
| Trace（run_start / context_snapshot / evidence / run_end） | ✅ |
| Handoff（full_multi 有；single/vanilla 无） | ✅ |
| Grader V2 输出（required/minimal/process + metric_details） | ✅ |
| **总预算一致性** | ❌ **Single/Vanilla 200k/40k；Full Multi 600k/120k** |

## 3. Profile 结果

| Profile | Report | Root cause | required closure | process closure | used input/output | tool calls |
|---|---|---|---:|---:|---:|---:|
| vanilla | INSUFFICIENT_EVIDENCE | — | 0 | 1 | 39,911 / 3,012 | 18 |
| enhanced_single | PROBABLE | DNS_RESOLUTION_FAILURE | 1 | 1 | 54,327 / 4,630 | 16 |
| full_multi | CONFIRMED | DNS_RESOLUTION_FAILURE | 1 | 1 | 41,511 / 5,408 | 14 |

Vanilla 失败原因：

```text
MODEL_OUTPUT_INVALID: findings[].hypothesis used free text
("Pod not Ready / Endpoints not ready"), not a RootCauseCategory enum.
```

这是 Vanilla 模型输出/schema 行为问题，不是 dry-run 配置或 Grader 错误；它使报告没有 supporting evidence，因此 required closure=0。该结果保留，不重跑、不调 prompt。

## 4. 阻塞项：总预算不一致

当前 `AgentLoop` 对每个 specialist 各创建一份 `RunBudget`：

```text
vanilla / enhanced_single: 1 agent  -> 200k input / 40k output
full_multi:                3 agents -> 600k input / 120k output
```

这与 V2 §2.5 的“相同总 Token 预算 / 总执行时间”不一致。Stage 1 前必须二选一：

1. **Shared budget**：Coordinator 持有总预算，每个 specialist 只能消耗剩余额度；
2. **Per-agent division**：Multi 的每个 specialist 预算 = 总预算 / specialist 数（200k/3、40k/3），并记录到 manifest。

本轮不修改 Runtime；dry run 只负责暴露问题。

## 5. 结论

- dry run 的配置/Manifest/Trace/Grader 链路通过；
- 预算公平性未通过，作为 Stage 1 硬前置 blocker；
- 不进入 72 runs；不自动重跑；
- 下一步：确定预算分配方案并实现，再重跑 dry run；随后把 `grader-v2` 合入 main。

## 6. 证据

```text
eval/replay/dry-run-v2/summary.json
eval/replay/dry-run-v2/runs/dry-vanilla-c5/
eval/replay/dry-run-v2/runs/dry-enhanced_single-c5/
eval/replay/dry-run-v2/runs/dry-full_multi-c5/
```
