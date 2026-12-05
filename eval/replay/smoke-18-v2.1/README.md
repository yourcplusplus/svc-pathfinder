# 18 次 smoke — 6 pilot × 3 Profiles × 1（接线检查，不是 baseline）

日期：2026-12-05
状态：**接线检查全部通过。每个案例每个 Profile 只有 1 个 run，不作任何 Profile 之间的结论。Stage 1 的 72 runs 未启动。**
Commit：`6541512`（工作树干净）；模型别名 `deepseek-chat`，服务端报告 `deepseek-flash`；temperature 0.2；
wall clock 180s；全部 18 个 run 合计 589,400 tokens、2.9 分钟模型侧墙钟。

## 1. 运行命令

```bash
.venv/bin/python -m svc_pathfinder.eval.stage1 \
  --case-manifest src/svc_pathfinder/eval/cases/pilot.json \
  --dataset-root /home/haoliang26/projects/refs/Cloud-OpsBench-pilot \
  --reps 1 \
  --out eval/results/smoke-18-v2.1
```

本目录是可入库集合（`summary.json` / `summary.md` / `manifest.json` / `attempts.jsonl` / 每个 run 的 `grade.json`）。
`report.json` / `trace.jsonl` / `observations.jsonl` 与 badcase 暂存只在本地 `eval/results/smoke-18-v2.1/`。

## 2. 接线检查（这是本次 smoke 的目的）

| 检查 | 结果 |
|---|---|
| 18/18 run 产出完整产物 | ✅ 全部 `completed` |
| 可达性预检 | ✅ 三 Profile 均 `ok`，closure 上限 1.0 |
| Profile flags / Manifest / Trace / Handoff（仅 multi）/ Grader 2.1 输出 | ✅ 18/18 |
| 预算 | ✅ 200k / 40k / 18 次工具调用 / 180s，三 Profile 相同；全部在预算内 |
| 失败策略 | 0 INFRA、0 重试、0 HTTP 400、0 wall-clock 停止、0 harness/grader 异常（本次供应商无故障，这些路径只有单测覆盖） |
| 服务端模型 | ✅ 18 个 run 一致 |
| 引用口径 | ✅ 18/18 `citation_mode = finding_cited`；`unavailable_evidence_ids` 全空 |
| badcase | 1 条（`vanilla-c5-r1`，根因错），暂存在实验本地，未进共享 registry |

DNS 可达性修复（`docs/EVALUATION_V2_DESIGN.md` §4.6）在真实模型下成立：Vanilla 在 dry run 和本次 smoke 的 C5 上都引用了
`net_get_dns_config` 产出的 `dns` 证据并达到 closure 1；`net_dns_lookup` 始终 UNAVAILABLE、不生成证据。

## 3. 每个 run 的结果

| Run | Report | 根因 | task_success | root_cause | closure | coverage | efficiency | tokens | 工具 | LLM | e2e s |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `vanilla-c1-r1` | CONFIRMED | SERVICE_SELECTOR_MISMATCH ✓ | 0 | 1 | 0 | 0.25 | 0.727 | 18,017 | 11 | 4 | 6.2 |
| `enhanced_single-c1-r1` | CONFIRMED | SERVICE_SELECTOR_MISMATCH ✓ | 0 | 1 | 0 | 0.5 | 0.786 | 59,126 | 14 | 9 | 8.5 |
| `full_multi-c1-r1` | CONFIRMED | SERVICE_SELECTOR_MISMATCH ✓ | 1 | 1 | 0 | 0.75 | 0.400 | 23,519 | 10 | 8 | 9.1 |
| `vanilla-c2-r1` | CONFIRMED | SERVICE_SELECTOR_MISMATCH ✓ | 0 | 1 | 0 | 0.25 | 0.727 | 16,385 | 11 | 4 | 4.8 |
| `enhanced_single-c2-r1` | CONFIRMED | SERVICE_SELECTOR_MISMATCH ✓ | 0 | 1 | 0 | 0.5 | 0.818 | 43,906 | 11 | 7 | 8.6 |
| `full_multi-c2-r1` | CONFIRMED | SERVICE_SELECTOR_MISMATCH ✓ | 1 | 1 | 0 | 0.75 | 0.500 | 18,885 | 10 | 7 | 9.2 |
| `vanilla-c3-r1` | CONFIRMED | SERVICE_PORT_MISMATCH ✓ | 0 | 1 | 0 | 0.0 | 0.500 | 21,187 | 12 | 5 | 5.9 |
| `enhanced_single-c3-r1` | CONFIRMED | SERVICE_PORT_MISMATCH ✓ | 1 | 1 | 0 | 0.75 | 0.778 | 31,892 | 9 | 6 | 7.0 |
| `full_multi-c3-r1` | CONFIRMED | SERVICE_PORT_MISMATCH ✓ | 1 | 1 | 0 | 0.75 | 0.364 | 25,824 | 11 | 9 | 12.6 |
| `vanilla-c4-r1` | CONFIRMED | SERVICE_PROTOCOL_MISMATCH ✓ | 0 | 1 | 0 | 0.667 | 0.875 | 11,398 | 8 | 3 | 4.7 |
| `enhanced_single-c4-r1` | CONFIRMED | SERVICE_PROTOCOL_MISMATCH ✓ | 0 | 1 | 0 | 0.333 | 0.900 | 38,837 | 10 | 7 | 9.3 |
| `full_multi-c4-r1` | CONFIRMED | SERVICE_PROTOCOL_MISMATCH ✓ | 1 | 1 | 1 | 1.0 | 0.900 | 21,290 | 10 | 8 | 10.5 |
| `vanilla-c5-r1` | CONFIRMED | ENDPOINTS_NOT_READY ✗ | 0 | 0 | 1 | 1.0 | 0.529 | 35,200 | 17 | 7 | 10.0 |
| `enhanced_single-c5-r1` | PROBABLE | DNS_RESOLUTION_FAILURE ✓ | 1 | 1 | 1 | 1.0 | 0.625 | 73,413 | 16 | 10 | 17.3 |
| `full_multi-c5-r1` | CONFIRMED | DNS_RESOLUTION_FAILURE ✓ | 1 | 1 | 1 | 1.0 | 0.812 | 47,752 | 16 | 13 | 21.8 |
| `vanilla-c6-r1` | CONFIRMED | SERVICE_PORT_MISMATCH ✓ | 0 | 1 | 0 | 0.5 | 0.727 | 16,710 | 11 | 4 | 5.3 |
| `enhanced_single-c6-r1` | CONFIRMED | SERVICE_PORT_MISMATCH ✓ | 1 | 1 | 1 | 1.0 | 0.769 | 57,389 | 13 | 9 | 12.2 |
| `full_multi-c6-r1` | CONFIRMED | SERVICE_PORT_MISMATCH ✓ | 1 | 1 | 0 | 0.75 | 0.455 | 28,670 | 11 | 10 | 10.8 |

## 4. 按 Profile（每个数字来自 6 个案例各 1 个 run，只描述这 18 个 run）

| Profile | task_success | root_cause_correct | required closure | required coverage | efficiency | minimal closure | process milestone closure | tokens | e2e s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `vanilla` | 0.000 | 0.833 | 0.167 | 0.444 | 0.681 | 0.500 | 1.000 | 19,816 | 6.2 |
| `enhanced_single` | 0.500 | 1.000 | 0.333 | 0.680 | 0.779 | 0.667 | 1.000 | 50,760 | 10.5 |
| `full_multi` | 1.000 | 1.000 | 0.333 | 0.833 | 0.572 | 1.000 | 0.667 | 27,657 | 12.3 |

`closure` 一列都是 Grader 2.1 的严格口径：只数 finding 引用的证据。`process_milestone_closure` 不依赖引用，按 milestone 公式对所有观测求值。

## 5. 严格 closure 为什么低：把缺失的 kind 要求拆开

每个案例的 `required_evidence` 按 kind 计（去重），6 个案例共 18 项 kind 要求。

| Profile | kind 要求 | finding 已引用 | 已收集但无 finding 引用 | 从未收集 | 严格 closure | 若按“已收集”计 closure |
|---|---:|---:|---:|---:|---:|---:|
| `vanilla` | 18 | 6 | 8 | 4 | 1/6 | 2/6 |
| `enhanced_single` | 18 | 11 | 5 | 2 | 2/6 | 4/6 |
| `full_multi` | 18 | 14 | 4 | 0 | 2/6 | 6/6 |

最后一列是反事实，只用来说明缺口性质，不是任何口径的指标：它把“系统收集到的证据”全部计入，不看 finding 是否引用。

读法：

- **`full_multi`：没有调查缺口。** 4 项缺失全是 `log`：日志证据由 `backend_workload` 取到，但它在这些 run 里没有 finding
  （`findings=[]`），持有根因 finding 的 `service_config` 引用不了另一位 Specialist 的证据。这是“每位 agent 自己的 EvidenceStore +
  文本交接”的结构性后果，在第一批的风险表里预先列过，这次被量到了：4/6 个 run 各差这一项。
- **单 Agent：引用纪律和调查缺口都有。** Vanilla 有 8 项、Enhanced Single 有 5 项“取到了但 finding 没引用”；另有 4 项 / 2 项日志根本没取
  （C1/C2/C4/C6 的 Vanilla，C2/C3 的 Enhanced Single）。
- **`task_success` 现在也依赖引用。** 它要求 cited 证据的 coverage ≥ 0.75。Vanilla 根因 5/6 正确、无禁止结论、无越权执行，
  但 6 个 run 里 5 个因 `evidence_coverage` 不足判 0。三个 Profile 的 `task_success` 差距主要反映 finding 引用了多少证据 id。

## 6. 这次 smoke 不回答的问题

- 任何“谁更好”的结论：每个案例每个 Profile 只有 1 个 run，同一代码同一 Prompt 下单次结果会变
  （Enhanced Single 的 C5 在 dry run 里判错、在 smoke 里判对；Vanilla 的 C5 相反）。
- Stage 1b 门槛能否达到。按这 18 个 run，三个 Profile 的严格 closure 都远低于 0.95；72 runs 之前的口径决定见
  `docs/EVALUATION_V2_DESIGN.md` §4.7。
