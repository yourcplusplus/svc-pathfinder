# Stage 1 Dry Run — 1 case × 3 Profiles

日期：2026-12-04
状态：**dry run 完成，配置/预算/Manifest/Trace/Grader 检查通过；未计入 72 runs；Stage 1 未启动。**
Case：C5 `trainticket/service/21`（DNS failure）
Profile：`vanilla` / `enhanced_single` / `full_multi`

## 1. 运行命令

```bash
.venv/bin/python -m svc_pathfinder.eval.dry_run
```

输出：

```text
eval/replay/dry-run-v2/
├── summary.json
├── comparison_before_after.json
└── runs/<run_id>/{report.json,grade.json,trace.jsonl,observations.jsonl,manifest.json}
```

Before 证据在 commit `e39a42f`；本次 after 覆盖当前目录。

## 2. 检查结果

| 检查 | before | after |
|---|---|---|
| Profile flags（trace + manifest） | ✅ | ✅ |
| Manifest | ✅ | ✅ |
| Trace（run_start/context_snapshot/evidence/run_end） | ✅ | ✅ |
| Handoff（仅 multi） | ✅ | ✅ |
| Grader V2 输出 | ✅ | ✅ |
| 总预算一致 | ❌ 200k/200k/600k | ✅ 200k/200k/200k |
| 实际消耗 ≤ 预算 | — | ✅ |
| `budget_scope=task` + 总消耗记录 | ❌ | ✅ |

## 3. Profile 结果

| Profile | before | after | required closure | process closure |
|---|---|---|---|---:|---:|
| vanilla | INSUFFICIENT / required 0 | **CONFIRMED / DNS_RESOLUTION_FAILURE** | 1 | 1 |
| enhanced_single | PROBABLE / DNS | **CONFIRMED / DNS_RESOLUTION_FAILURE** | 1 | 1 |
| full_multi | CONFIRMED / DNS | **CONFIRMED / ENDPOINTS_NOT_READY（GT 是 DNS，joint RCA=0）** | 1 | 1 |

### 实际预算消耗（after）

| Profile | input | output | tool calls | within budget |
|---|---:|---:|---:|---|
| vanilla | 31,574 | 2,335 | 18 / 18 | ✅ |
| enhanced_single | 59,458 | 4,355 | 17 / 18 | ✅ |
| full_multi | 37,659 | 3,709 | 16 / 18 | ✅ |

配置预算：三 Profile 均为 **200k input / 40k output / 18 tool calls / 90s**；manifest 记录 `budget_scope=task` 和 per-run `budget_used`。

## 4. 观察 / 解释

1. **预算公平性已修复**：Coordinator 持有唯一 `RunBudget`；Specialist 只保留自己的 `max_steps`，token/tool 从共享预算扣。Manifest 不再出现 multi 3× 预算。
2. **Vanilla prompt 修复生效**：`hypothesis` 枚举精确匹配后，Vanilla 从 INSUFFICIENT 变为 CONFIRMED/DNS；这是 dry run 的预期改进。
3. **full_multi 本轮根因错误**：Service Agent 产出 ENDPOINTS_NOT_READY，DNS Agent 没有产出 finding，verifier 选择前者。该 run 只用 16/18 tool calls、37.7k/200k input，**不是预算耗尽**；属于模型行为波动。配置检查通过不等于诊断正确；Stage 1 应如实统计 joint RCA。
4. 未重跑 cherry-pick；保留本次结果。

## 5. 结论

- dry run 的配置/预算/Manifest/Trace/Grader 目标达到；
- 不进入 72 runs；
- 按指示把 `grader-v2` 合入 main；
- Stage 1 72 runs 仍需另行讨论/批准。

## 6. 证据

```text
eval/replay/dry-run-v2/summary.json
eval/replay/dry-run-v2/comparison_before_after.json
eval/replay/dry-run-v2/runs/dry-*/{grade,manifest}
```

2026-12-05 起本目录只保留以上文件。`runs/dry-*/` 下的 `report.json` / `trace.jsonl` / `observations.jsonl`
含 benchmark 快照的原始输出，按用户指示用 `git rm` 移出仓库（git 历史未重写）。需要重算时用本地的
`eval/results/dry-run-v2-raw-backup/`（git-ignored）。依赖这三个原始文件的重算结果见
`docs/CLOSURE_CALIBRATION.md` §10.1 与 `docs/GRADER_V2_DESIGN.md` §18.1，表中数字是移除前算出的。
