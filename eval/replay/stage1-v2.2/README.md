# Stage 1 — Coverage Set × 3 reps × 3 Profiles（Grader 2.2）

日期：2026-12-05
状态：**72/72 run 完成，0 INFRA，0 错误，0 重试；Stage 1b 门槛未触发（三条条件均未满足）。**
Commit：`07864ec`（工作树干净）；模型：请求别名 `deepseek-chat`，服务端报告 `deepseek-flash`（结果按服务端报告标注）；temperature 0.2。
预算：每 run 200k input / 40k output tokens、18 次工具调用、180s wall clock，三 Profile 相同。
总消耗：2,682,750 tokens、570 次 LLM 调用、931 次工具调用、模型侧墙钟 13.5 分钟。

本目录是 `--export-committable` 导出的可入库集合：`summary.json`、`summary.md`、`manifest.json`、`attempts.jsonl`
和每个 run 的 `grade.json`（72 个）。`report.json` / `trace.jsonl` / `observations.jsonl` 与 badcase 暂存只在本地
`eval/results/stage1-v2.2/`，不入库。解读见 `docs/RESULTS.md`。

## 1. 运行命令

```bash
# 第一段：计划的前 24 个（H1、H2 全部，加 H3 的 6 个），干净停下
.venv/bin/python -m svc_pathfinder.eval.stage1 --out eval/results/stage1-v2.2 --stop-after 24
# 第二段：续跑余下 48 个并导出
.venv/bin/python -m svc_pathfinder.eval.stage1 --out eval/results/stage1-v2.2 \
  --export-committable eval/replay/stage1-v2.2
```

第一次调用在 24 个新 run 后停下（`stopped_after: {limit: 24, started: 24, remaining: 48}`，实验保持 incomplete、门槛不判）；
第二次调用读回 24 个已完成的 run（`resumed: 24`）并跑完余下 48 个。两次都在同一个 commit `07864ec` 上。

## 2. 接线检查

| 检查 | 结果 |
|---|---|
| 72/72 run 产出完整产物 | ✅ 全部 `completed` |
| 可达性预检（team coverage 上限） | ✅ 三 Profile 上限 1.0 |
| Profile flags / Manifest / Trace / Handoff（仅 multi）/ Grader 2.2 | ✅ 72/72 |
| 预算 | ✅ 三 Profile 相同；72/72 在预算内；7 个 run 用满 18 次工具调用；最慢 27.7s（上限 180s） |
| 失败策略 | 0 INFRA、0 重试、0 HTTP 400、0 wall-clock 停止、0 harness/grader 异常（供应商无故障；这些路径只有单测覆盖） |
| 越权执行 | ✅ `executed_unauthorized` 全为 0 |
| 模型标识 | ✅ `deepseek-chat` → `deepseek-flash`，72 个 run 一致；summary、manifest、每个 `grade.json` 都有 |
| `grade.json` 自足 | ✅ 只用 72 个 `grade.json` 重新聚合，与 `summary.json` 的 `aggregate` 完全相同 |
| 导出范围 | ✅ 只有 summary / manifest / attempts / 72 个 grade.json，没有原始产物 |
| badcase | 5 条（H6 与 H8 上的禁止结论），暂存在实验本地，未进共享 registry |

## 3. 结果（详情与解读见 `docs/RESULTS.md`）

| 指标 | vanilla | enhanced_single | full_multi |
|---|---:|---:|---:|
| `diagnosis_success` | 1.000 | 0.917 | 0.875 |
| `team_evidence_coverage` | 0.882 | 0.917 | 1.000 |
| `citation_coverage` | 0.573 | 0.604 | 0.764 |
| `required_evidence_closure` | 0.208 | 0.125 | 0.417 |
| `evidence_efficiency` | 0.625 | 0.703 | 0.615 |
| `process_milestone_closure` | 0.958 | 0.875 | 0.750 |
| tokens / task | 23,703 | 54,088 | 33,990 |
| LLM calls / task | 5 | 8 | 11 |
| e2e latency | 6.6s | 11.7s | 15.4s |

Stage 1b 门槛：`diagnosis_success` 下限 ❌（0.9167、0.8750 < 0.95）；`team_evidence_coverage` 下限 ❌（0.8820 < 0.95）；
`team_evidence_coverage` max-min ❌（0.1180 ≥ 0.05）。**Verdict: NOT triggered。**

## 4. 冻结与可复现

- 案例集：`eval/cases/hard.json` + `hard.sha256`（字节不变）；本地数据哈希在 manifest 里。
- 工具集与 Prompt：`tool_registry_sha256`、`agent_prompts` 在 manifest 里；stage config sha256 记录在 summary。
- 运行计划与 Profile 轮转：manifest 的 `run_plan` / `profile_order`。
- 本实验不覆盖 `pilot-v1.4`、`af06501`、`eval/replay/grader-v2/`、`grader-v2.1/`、`fixtures-v2/`。
