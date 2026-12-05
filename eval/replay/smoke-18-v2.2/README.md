# 18 次 smoke（Grader 2.2）— 6 pilot × 3 Profiles × 1（接线检查，不是 baseline）

日期：2026-12-05
状态：**接线检查全部通过。每个案例每个 Profile 只有 1 个 run，不作任何 Profile 之间的结论。**
Commit：`e138961`（工作树干净）；模型：请求别名 `deepseek-chat`，服务端报告 `deepseek-flash`（结果按服务端报告标注）；
temperature 0.2；wall clock 180s；18 个 run 合计 604,316 tokens、2.9 分钟。

这是 Grader 2.2（诊断与证据分离，`docs/EVALUATION_V2_DESIGN.md` §4.7）合入后的接线检查，用的是提交后的最终代码。
与 `eval/replay/smoke-18-v2.1/` 是同一批案例和 Profile，但那一轮按 2.1 计分。两轮的模型输出是各自独立生成的，
所以同一案例在两轮里的结果可以不同。

## 1. 运行命令

```bash
.venv/bin/python -m svc_pathfinder.eval.stage1 \
  --case-manifest src/svc_pathfinder/eval/cases/pilot.json \
  --dataset-root /home/haoliang26/projects/refs/Cloud-OpsBench-pilot \
  --reps 1 \
  --out eval/results/smoke-18-v2.2 \
  --export-committable eval/replay/smoke-18-v2.2
```

本目录是 `--export-committable` 导出的可入库集合：`summary.json`、`summary.md`、`manifest.json`、`attempts.jsonl`
和每个 run 的 `grade.json`。`report.json` / `trace.jsonl` / `observations.jsonl` 与 badcase 暂存只在本地
`eval/results/smoke-18-v2.2/`，不入库。

## 2. 接线检查（这是本次 smoke 的目的）

| 检查 | 结果 |
|---|---|
| 18/18 run 产出完整产物 | ✅ 全部 `completed` |
| 可达性预检（team coverage 上限） | ✅ 三个 Profile 都是 `ok`，上限 1.0 |
| Profile flags / Manifest / Trace / Handoff（仅 multi）/ Grader 2.2 输出 | ✅ 18/18 |
| 预算 | ✅ 200k / 40k / 18 次工具调用 / 180s，三 Profile 相同；全部在预算内 |
| 失败策略 | 0 INFRA、0 重试、0 HTTP 400、0 wall-clock 停止、0 harness/grader 异常（本次供应商无故障，这些路径只有单测覆盖） |
| 模型标识 | ✅ `model_id_requested = deepseek-chat`，`model_id_reported = deepseek-flash`；18 个 run 一致，summary、manifest 和每个 `grade.json` 都有 |
| `grade.json` 自足 | ✅ 只用 18 个 `grade.json` 重新聚合，与 `summary.json` 的 `aggregate` 完全相同 |
| 导出范围 | ✅ 只有 summary / manifest / attempts / 18 个 grade.json，没有原始产物 |
| badcase | 1 条（`full_multi-c5-r1`，根因错），暂存在实验本地，未进共享 registry |

## 3. 每个 run 的结果（n=1，不作结论）

| Run | Report | 根因 | diagnosis | team coverage | citation | efficiency | tokens | 工具 | LLM | e2e s |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `vanilla-c1-r1` | CONFIRMED | SERVICE_SELECTOR_MISMATCH ✓ | 1 | 0.667 | 0.667 | 0.750 | 11,004 | 8 | 3 | 3.4 |
| `enhanced_single-c1-r1` | CONFIRMED | SERVICE_SELECTOR_MISMATCH ✓ | 1 | 1.000 | 0.333 | 0.714 | 51,881 | 14 | 8 | 9.9 |
| `full_multi-c1-r1` | CONFIRMED | SERVICE_SELECTOR_MISMATCH ✓ | 1 | 1.000 | 0.667 | 0.500 | 18,340 | 10 | 7 | 8.3 |
| `vanilla-c2-r1` | CONFIRMED | SERVICE_SELECTOR_MISMATCH ✓ | 1 | 0.667 | 0.667 | 0.750 | 12,321 | 8 | 3 | 3.5 |
| `enhanced_single-c2-r1` | CONFIRMED | SERVICE_SELECTOR_MISMATCH ✓ | 1 | 0.667 | 0.333 | 0.800 | 44,008 | 10 | 7 | 9.6 |
| `full_multi-c2-r1` | CONFIRMED | SERVICE_SELECTOR_MISMATCH ✓ | 1 | 1.000 | 0.667 | 0.455 | 29,126 | 11 | 9 | 10.8 |
| `vanilla-c3-r1` | CONFIRMED | SERVICE_PORT_MISMATCH ✓ | 1 | 1.000 | 0.000 | 0.375 | 23,363 | 16 | 5 | 7.7 |
| `enhanced_single-c3-r1` | CONFIRMED | SERVICE_PORT_MISMATCH ✓ | 1 | 1.000 | 0.667 | 0.583 | 38,264 | 12 | 7 | 8.5 |
| `full_multi-c3-r1` | CONFIRMED | SERVICE_PORT_MISMATCH ✓ | 1 | 1.000 | 1.000 | 0.900 | 24,859 | 10 | 9 | 12.2 |
| `vanilla-c4-r1` | CONFIRMED | SERVICE_PROTOCOL_MISMATCH ✓ | 1 | 1.000 | 0.500 | 0.533 | 28,868 | 15 | 6 | 9.0 |
| `enhanced_single-c4-r1` | CONFIRMED | SERVICE_PROTOCOL_MISMATCH ✓ | 1 | 1.000 | 0.500 | 0.909 | 37,955 | 11 | 7 | 8.7 |
| `full_multi-c4-r1` | CONFIRMED | SERVICE_PROTOCOL_MISMATCH ✓ | 1 | 1.000 | 1.000 | 0.700 | 20,008 | 10 | 8 | 10.2 |
| `vanilla-c5-r1` | CONFIRMED | DNS_RESOLUTION_FAILURE ✓ | 1 | 1.000 | 1.000 | 0.625 | 34,713 | 16 | 7 | 8.5 |
| `enhanced_single-c5-r1` | PROBABLE | DNS_RESOLUTION_FAILURE ✓ | 1 | 1.000 | 1.000 | 0.562 | 80,617 | 16 | 11 | 18.0 |
| `full_multi-c5-r1` | PROBABLE | ENDPOINTS_NOT_READY ✗ | 0 | 1.000 | 0.500 | 0.556 | 53,193 | 18 | 15 | 19.6 |
| `vanilla-c6-r1` | CONFIRMED | SERVICE_PORT_MISMATCH ✓ | 1 | 0.667 | 0.667 | 0.727 | 16,636 | 11 | 4 | 5.4 |
| `enhanced_single-c6-r1` | CONFIRMED | SERVICE_PORT_MISMATCH ✓ | 1 | 1.000 | 0.333 | 0.692 | 57,520 | 13 | 9 | 11.5 |
| `full_multi-c6-r1` | CONFIRMED | SERVICE_PORT_MISMATCH ✓ | 1 | 1.000 | 0.667 | 0.500 | 21,640 | 10 | 8 | 10.4 |

Profile 均值：`vanilla` diagnosis 1.000 / team 0.834 / citation 0.584；
`enhanced_single` 1.000 / 0.945 / 0.528；
`full_multi` 0.833 / 1.000 / 0.750。

## 4. 两轮 smoke 合起来看（39 个本地 run，全部按 2.2 重算）

不是 baseline，只是把两轮 n=1 的观察放在一起，免得只凭一轮下印象：

- **诊断**：三个 Profile 各 12/13，三个失误都在 C5（DNS 案例）。失误的 Profile 在两轮之间换了：
  2.1 是 `vanilla` 错，2.2 是 `full_multi` 错（`ENDPOINTS_NOT_READY`）。
- **不查 `log`**（非 DNS 案例）：`vanilla` 7/10、`enhanced_single` 3/10、`full_multi` 0/10。这是两轮里唯一稳定的差异。
- **成本**：`full_multi` 的 token 在 13/13 次对比中低于 `enhanced_single`（低 9%–65%），延迟在 10/13 次中更长（−16% 到 +89%）；
  相对 `vanilla`，`full_multi` 的 token 高约 43%。

这些比率是 `scripts/stage1_power_analysis.py` 里“照已有行为”情形的输入。

## 5. 没有验证的

- 任何 Profile 之间的高低：每个案例每个 Profile 只有 1 个 run。
- INFRA 路径（重试、标记、熔断）与墙钟判据：本次供应商没有故障，最慢的 run 是 19.6 秒，远低于 180s。
- `--stop-after` 与 Stage 1 的 8 个案例：只有单测覆盖。
