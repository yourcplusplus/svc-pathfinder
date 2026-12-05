# Stage 1 Dry Run（新口径）— 1 case × 3 Profiles

日期：2026-12-05
状态：**dry run 完成，接线检查全部通过；未计入 72 runs；不是 baseline；Stage 1 未启动。**
Case：C5 `trainticket/service/21`（DNS failure，`required_evidence` = `dns` / `pod_state` / `connectivity` / `log`）
Profile：`vanilla` / `enhanced_single` / `full_multi`
Commit：`c439966`（工作树干净）；模型别名 `deepseek-chat`，服务端报告 `deepseek-flash`；temperature 0.2

## 1. 运行命令

用 Stage 1 runner，与正式运行同一套预检、180s wall clock、失败策略和 manifest：

```bash
.venv/bin/python -m svc_pathfinder.eval.stage1 \
  --case-manifest src/svc_pathfinder/eval/cases/pilot.json \
  --dataset-root /home/haoliang26/projects/refs/Cloud-OpsBench-pilot \
  --reps 1 --case C5 \
  --out eval/results/dry-run-v2.1 \
  --export-committable eval/replay/dry-run-v2.1
```

本目录是 `--export-committable` 导出的可入库集合：`summary.json`、`summary.md`、`manifest.json`、`attempts.jsonl`
和每个 run 的 `grade.json`。`report.json` / `trace.jsonl` / `observations.jsonl` 与 badcase 暂存只在本地
`eval/results/dry-run-v2.1/`，不入库。

与 `eval/replay/dry-run-v2/`（2026-12-04）的关系：不覆盖它；那次是旧的自动引用口径和 90s wall clock，
数字不可直接比较。

## 2. 接线检查

| 检查 | 结果 |
|---|---|
| 可达性预检（required kinds × 可产出工具） | ✅ 三个 Profile 都是 `ok`，closure 上限 1.0 |
| 脏树 | ✅ 干净 |
| Profile flags（trace + manifest） | ✅ |
| Manifest（budget / hard-set / label / prompt / dataset 哈希） | ✅ |
| Trace（run_start / context_snapshot / evidence / run_end） | ✅ |
| Handoff（仅 multi） | ✅ |
| Grader 2.1 输出 | ✅ 三个 run 都是 `citation_mode = finding_cited` |
| 预算 | ✅ 200k / 40k / 18 次工具调用 / 180s，三 Profile 相同；实际消耗在预算内 |
| 失败策略 | 3/3 `completed`；0 INFRA、0 重试、0 错误、0 wall-clock 停止 |
| 服务端模型 | 三个 run 一致：`deepseek-flash` |
| badcase | 1 条（enhanced_single），暂存在实验本地，未进共享 registry |

## 3. Profile 结果（每个 Profile 只有 1 个 run，不作结论）

| Profile | Report status | 根因 | task_success | required closure | efficiency | tokens | 工具调用 | LLM 调用 | e2e |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| vanilla | CONFIRMED | DNS_RESOLUTION_FAILURE | 1 | 1 | 0.688 | 35,385 | 16 | 7 | 8.5 s |
| enhanced_single | PROBABLE | ENDPOINTS_NOT_READY | 0 | 0（coverage 0.5） | 0.333 | 52,975 | 15 | 8 | 10.7 s |
| full_multi | PROBABLE | DNS_RESOLUTION_FAILURE | 1 | 1 | 0.824 | 48,457 | 17 | 14 | 20.3 s |

## 4. 这次 dry run 验证了什么

- **Vanilla 在 DNS 案例上可以闭合**（`docs/EVALUATION_V2_DESIGN.md` §4.6）。它的 `dns` 证据来自
  `net_get_dns_config`（`ev-vanilla_agent-010`），`pod_state` 来自 `wl_check_readiness` 和 `wl_get_pod`。
  第一批之前这条路径不存在：Vanilla 的 closure 上限是 5/8。
- **`UNAVAILABLE` 不产生证据**。`net_dns_lookup` 在三个 Profile 里共被调用 4 次、`wl_get_events` 3 次，
  全部返回 UNAVAILABLE，没有生成任何 Evidence；`unavailable_evidence_ids` 在三个 run 里都是空。
- **严格引用生效**。`supporting_evidence` 只含 finding 引用的 id；enhanced_single 收集了 13 条证据
  （包括 `net_assess_dns`、`net_check_tcp` 的成功结果），但它的 finding 只引用了 service / pod / log 证据，
  所以 `connectivity` 和 `dns` 缺失、closure 为 0。这是模型行为，如实计分。
- **Multi 这次三个 Specialist 都有 finding**，各引用自己的证据，closure 为 1。旧 dry run 里两位 Specialist
  没有 finding、什么也没引用；两种情况都会发生，由 Stage 1 的 3 次重复测量。

## 5. 没有验证的

- 任何 Profile 之间的高低：每个 Profile 只有 1 个 run。
- INFRA 路径（重试、标记、熔断）：这次供应商没有故障，只有单测覆盖。
- 墙钟判据：最慢的 run 是 20.3 s，远低于 180s。
