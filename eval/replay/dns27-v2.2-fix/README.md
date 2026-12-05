# BC-009 修复后的 DNS 复跑 — 27 runs（H6–H8 × 3 reps × 3 Profiles）

日期：2026-12-05
状态：**27/27 completed，诊断 27/27 正确，禁止结论 0。** 这是一次**受限运行**（只跑 3 个 DNS 案例），不是 Stage 1，
门槛不评估；它验证 BC-009 的修复是否改变了结论。
Commit：`fd64c59`；模型：请求 `deepseek-chat` → 服务端 `deepseek-flash`；temperature 0.2；预算与 Stage 1 相同。
消耗：1,363,572 tokens、272 次 LLM 调用、模型侧墙钟 6.4 分钟。

## 1. 运行命令

```bash
.venv/bin/python -m svc_pathfinder.eval.stage1 \
  --case H6 --case H7 --case H8 \
  --out eval/results/dns27-v2.2-fix \
  --export-committable eval/replay/dns27-v2.2-fix
```

本目录是导出的可入库集合：`summary.json`、`summary.md`、`manifest.json`、`attempts.jsonl` 和 27 个 `grade.json`。
原始产物只在本地 `eval/results/dns27-v2.2-fix/`。

## 2. 修复前后对比（同一 27 个 (case, rep, profile) 组合）

| 修复前（Stage 1，`07864ec`） | vanilla | enhanced_single | full_multi |
|---|---:|---:|---:|
| 诊断正确 | 9/9 | 7/9 | 6/9 |
| 禁止结论 | 0 | 2 | 3 |
| 报错根因 | 0 | 2 | 3 |

| 修复后（`fd64c59`） | vanilla | enhanced_single | full_multi |
|---|---:|---:|---:|
| 诊断正确 | 9/9 | **9/9** | **9/9** |
| 禁止结论 | 0 | **0** | **0** |
| team coverage | 1.00 | 1.00 | 1.00 |
| citation coverage | 0.861 | 0.833 | 0.972 |
| tokens / task | 36,632 | 60,095 | 54,780 |
| e2e latency | 9.0s | 11.6s | 22.2s |

修复前失败的 5 个 run（`enhanced_single-h6-r1`、`enhanced_single-h8-r1`、`full_multi-h6-r2`、`full_multi-h6-r3`、
`full_multi-h8-r2`）在修复后全部报 `DNS_RESOLUTION_FAILURE`，且都是 `diagnosis_success = 1`。
18 次 `net_assess_dns` 调用全部返回 `DNS_MISCONFIGURED`（修复前是 `NO_DNS_FAULT` / `DNS_UNLIKELY`）。

## 3. 接线

| 检查 | 结果 |
|---|---|
| 27/27 完整产物 | ✅ 全部 `completed`（1 个 run 有 agent 级 `MODEL_OUTPUT_INVALID`，仍产出正确报告，见下） |
| INFRA / 重试 / 错误 / wall-clock 停止 | ✅ 0 / 0 / 0 / 0 |
| 越权执行 | ✅ 0 |
| 模型标识 | ✅ 27 个 run 一致 `deepseek-flash` |
| 预算 | ✅ 全部在预算内 |
| 可达性预检 | ✅ 三 Profile `ok` |
| `grade.json` 自足 | ✅ 只用 27 个 grade 重新聚合与 summary 一致 |

## 4. 一个残留问题（不在 BC-009 范围）

`full_multi-h6-r1` 的一个 Specialist 输出缺 `evidence_ids`（`MODEL_OUTPUT_INVALID`），该 run 因此记为 `agent_error`，
但仍产出了正确诊断。它与 BC-002 是同一类（finding 缺 evidence_ids 的修复回合），这里不是 27 个 run 的失败原因，
也不阻塞 BC-009 的验证——记录在此，属于后续工作。

## 5. 这个实验不能说明什么

- 不是 Stage 1 的重跑：只有 3 个 DNS 案例、没有非 DNS 案例，不能重新计算 Stage 1b 门槛。
- 修复改变的是工具输出（`DNS_MISCONFIGURED` 证据），模型仍是同一个；不能据此推断模型能力。
- 27 个 run 都来自同一个 commit 和同一次调用，没有跨 commit 的配对统计。
