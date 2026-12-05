# SvcPathfinder — 交付清单

> 对应 handoff 的 §9.5 F / §9.6 E。勾选项必须指向真实产物路径，不能只是承诺。

## 必需产物

| 项 | 状态 | 路径 / 证据 |
|---|---|---|
| 架构图 | ✅ | `docs/ARCHITECTURE.md`（Mermaid：系统、loop、工具、上下文/记忆、证据/报告） |
| 一次完整的诊断执行记录 | ✅ | `docs/EXAMPLE_RUN.md`（来自 `eval/results/pilot-v1.4/runs/multi-c5-r1/`） |
| 机器可读的 JSON 诊断报告 | ✅ 每个 run | `eval/results/pilot-v1.0/runs/*/report.json` |
| 带样本量与失败项的实验总结 | ✅ | `eval/results/pilot-v1.4/summary.json` + `summary.md` |
| 本地启动/运行命令 | ✅ | `README.md`、`ROADMAP.md`、`docs/PROGRESS.md` |
| README：边界、参考、复用代码、许可、实测结果 | ✅ 已加结果段 | `README.md`、`THIRD_PARTY_NOTICES.md` |

## §9.5 A — 评测是一等公民

| 要求 | 状态 | 位置 |
|---|---|---|
| Domain Evaluation 与 Runtime Evaluation 分离 | ✅ | `docs/EVALUATION_PLAN.md` §2；`eval/grader.py` 返回 `domain` 与 `runtime` 两块 |
| 没有单一的“成功率”总指标 | ✅ | `summary.md` 按案例给数；没有总体百分比 |
| 每个案例的 Pass@3 / Pass^3 | ✅ | `eval/grader.py::aggregate_case`；`summary.md` |
| Forbidden Conclusion Rate | ✅ | `grader.grade_forbidden` |
| Evidence Coverage | ✅ | `grader.grade_evidence_coverage` |
| Tool Selection / Argument / Execution | ✅ | `grader.grade_tool_*` |
| 未授权工具执行计数 | ✅ | `grader.unauthorized_counts` |
| Timeout / Partial Recovery | ✅ | `grader.recovery` + specialist 的 `PARTIAL` |
| Token/Task、LLM Calls/Task、P50/P95 | 🟡 tokens/calls 有；P50/P95 可从 `grade.json` 算出但尚未渲染 |

## §9.5 B — Ground truth

| 要求 | 状态 | 位置 |
|---|---|---|
| 开发集与冻结 pilot 分离 | ✅ | `eval/cases/pilot.json`（冻结案例）+ `src/svc_pathfinder/fixtures/dev/*` |
| 6 个 pilot 来自 Cloud-OpsBench Service Routing | ✅ | `docs/PILOT_CASES.md`；C1–C6 |
| 排除 GatewayMisroute | ✅ | `pilot.json` 里没有 `gateway_misrouted` |
| 用 `process-label` 做过程评分 | ✅ | milestone 文件在本地；适配器/grader 消费证据要求 |
| 不用 `golden-trajectory` 评分 | ✅ | grader 不引用 |
| 自定义 fixture：NetworkPolicy、证据不足、超时、冲突 | ✅ | `fixtures/netpol_deny`、`fixtures/degraded_evidence/conflict`；超时由 guardrail 测试覆盖 |
| 每案例的根因 / 必需证据 / 禁止结论 / 可接受状态 / 降级 | ✅ | `eval/cases/pilot.json` |

## §9.5 C — 诊断工具适配器

| 要求 | 状态 | 位置 |
|---|---|---|
| 单一接口，后端可替换 | ✅ | `tools/contracts.py::DiagnosticBackend` |
| Fixture 后端 | ✅ | `tools/backends/fixture.py` |
| Cloud-OpsBench 快照适配器 | ✅ | `tools/backends/cloudopsbench.py` |
| Kubernetes API 适配器可选 | ❌ | 未实现（MVP 之后） |
| 带 source/timestamp/resource/trust 的结构化结果 | ✅ | `ToolResult` + `Evidence` |
| 大输出落盘 + 引用 | ✅ | `runtime/artifacts.py`：序列化输出 >50 KiB → 文件 + sha256 + `artifact_ref` |

## §9.5 D — 诊断报告 Schema

| 要求 | 状态 | 位置 |
|---|---|---|
| `CONFIRMED` / `PROBABLE` / `INSUFFICIENT_EVIDENCE` | ✅ | `runtime/schema.py::ReportStatus` |
| 事故摘要 | ✅ | `DiagnosisReport.incident_summary` |
| 根因 / 假设 | ✅ | `DiagnosisReport.root_cause` |
| 支持性证据 | ✅ | `supporting_evidence`（id + 摘要） |
| 冲突证据 | ✅ | `conflicting_evidence`（证据级 `contradicts`） |
| 置信度 + 理由 | ✅ | `confidence`、`confidence_rationale` |
| 未决问题 | ✅ | `unresolved_questions`（CONFIRMED 下允许非阻塞的后续问题） |
| 分析备注 | ✅ | `analyst_notes`（模型自述的冲突） |
| 建议动作 | ✅ | `recommended_actions`（仅只读） |
| 调查轨迹 | ✅ | `investigation_trace`，逐次工具调用 |
| 正确拒答算成功 | ✅ | 对无故障/证据不足案例，grader 接受 `INSUFFICIENT_EVIDENCE` |

## §9.5 E — 可复现 Manifest

| 字段 | 状态 |
|---|---|
| Git commit | ✅ `eval/manifest.py`（`git rev-parse HEAD`） |
| Model ID / temperature / max tokens | ✅ |
| Prompt 哈希 | ✅（service/backend/dns） |
| 数据集 commit + 每案例文件哈希 | ✅（每个 metadata/tool_cache/k8s_states/process-label 的 `sha256`） |
| Fixture 哈希 | ✅（参数；pilot 运行目前为空） |
| Runtime 配置（超时/迭代/重试） | ✅ |
| Experiment ID | ✅ |
| 无凭据时拒绝运行 | ✅ `runner.main` 在缺 model/key 时退出 |
| 缺 manifest 时拒绝运行？ | 🟡 manifest 由 runner 写出；缺失不会阻断运行 |

## §9.5 F — 交付

| 项 | 状态 |
|---|---|
| 架构图 | ✅ |
| 一次完整执行记录 | ✅ `docs/EXAMPLE_RUN.md` |
| JSON 诊断报告 | ✅ 每个 run |
| 带 n 与失败项的实验总结 | ✅ `pilot-v1.4`（24 次运行，无失败） |
| 运行命令 | ✅ |
| README 边界 / 参考 / 许可 / 结果 | ✅ |
| 没有 Web Dashboard / SaaS | ✅ |

## §9.5 G — 与 OCR-QE 的重叠边界

| 允许的重叠 | 状态 |
|---|---|
| Trace / 可观测性 | ✅ 自己的 `TraceEvent` + JSONL，未用 OCR-QE 代码 |
| 评测方法论 | ✅ 自己的 grader |
| 失败处理 | ✅ 自己的 `ToolResult` 错误 |
| 安全原则 | ✅ 自己的 guardrails |

没有从 OCR-QE 复制：

- Messages-strict Replay / Recorded Client：❌ 未使用；
- 通用 Fake OpenAI / MCP：❌ 只用了本地 `ScriptedLLM` 测试替身；
- 通用 Harness Runner / 代码评审评测：❌ 未使用。

## §9.6 C — 24 次运行

| 要求 | 状态 |
|---|---|
| 18 次 multi（6 案例 × 3） | ✅ `pilot-v1.4`，18/18 Task Success |
| 6 次 single（2 案例 × 3） | ✅ `pilot-v1.4`，6/6 Task Success |
| Single 是 multi 案例的子集（C1、C5） | ✅ `pilot.json::single_agent_subset` |
| 2 个特殊 fixture 不计入 24 | ✅ 确定性测试 |
| 每案例 Pass@3/Pass^3，无总体 headline | ✅ `summary.md` |

## 已知缺口（必须保持可见）

1. 没有真实的 Kubernetes API 适配器（只有 Fixture + 快照）。
2. Artifact 落盘只在序列化输出超过 50 KiB 时触发；小输出按设计留在上下文里。
3. 上下文压缩没有 LLM 摘要兜底，也没有 provider 专用 tokenizer。
4. Knowledge Memory 只是 protocol stub；ReflectRAG 属于 Phase 5。
5. Coordinator 路由是规则式的，不是 LLM 分诊/计划。
6. 未启用 `parallel` specialist fan-out。
7. Trace 缺少显式的 tool_call/decision/compaction 事件（evidence 事件只覆盖了一部分）。

## 最终验证命令

```bash
.venv/bin/python -m pytest -q
sha256sum -c /home/haoliang26/projects/refs/Cloud-OpsBench-pilot/SHA256SUMS
.venv/bin/python -m svc_pathfinder.eval.runner --experiment-id pilot-v1.0 \
  --dataset-root /home/haoliang26/projects/refs/Cloud-OpsBench-pilot \
  --out eval/results/pilot-v1.0
```
