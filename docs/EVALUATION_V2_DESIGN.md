# SvcPathfinder — Evaluation V2 Design

> 状态：**设计稿，待审核。未修改 Runtime，未覆盖 `pilot-v1.4`。**
> 目标：解决 v1.4 的区分度不足，回答“复杂调查下 Multi-Agent 是否更有效、更可靠、更经济”。
> 原则：先设计、后实现；一次只改变一个主要变量；不做统计显著性结论。

---

## 0. 为什么需要 V2

`pilot-v1.4` 的结果：

| 维度 | 结果 |
|---|---|
| 24 runs | 24/24 Task Success |
| C1 / C5 配对 | Multi 3/3，Single 3/3 |
| Forbidden | 0 |
| Unauthorized executed | 0 |
| Evidence Coverage | Multi 全 1.00；C1 Single 0.75；C5 Single 1.00 |

它证明了：

- 6 个选定 Service Routing 案例上，诊断闭环可运行；
- 安全约束（只读、allowlist、namespace）在所有运行中成立；
- Evidence / Report / Grader 链路可用。

它**不能**证明：

- Multi-Agent 优于 Single-Agent（配对案例没有差异）；
- 模型能力已经“饱和”（只有 6 个案例 × 3 次重复，不是 24 个独立任务）；
- 确定性工具没有承担推理（`svc_match_selector`、`net_assess_dns`、`net_evaluate_policy` 承担了部分判断）；
- 当前指标能区分“答对”和“高效、可靠地答对”。

V2 要解决的是**评测设计**，不是继续堆功能。

---

## 1. V2 目标与非目标

### 目标

1. 建立一套**有区分度**的 Hard Set（8 个公开案例 + 2–4 个专项 Fixture）；
2. 把核心指标从“最终成功率”扩展到**诊断质量、调查效率、Multi-Agent 协作、Runtime 稳定性**；
3. 设计三组**单变量**实验：A 架构、B Handoff、C Verifier；
4. 保留 v1.4 的 6 个案例作为 **Regression Set**，不推翻已有结果；
5. 所有实验有 Manifest、Trace、按 case 报告，不做单一汇总百分比。

### 非目标

- 不扩大故障域（仍然只做 Service Selector / Port/TargetPort / Protocol / Endpoints / DNS / NetworkPolicy）；
- 不引入 Ingress/Gateway/Mesh/CNI、调度、存储、控制面；
- 不做统计显著性结论；
- 不为了“更难”而构造真实集群不存在的人为故障；
- 不把 Hard Set 当作调 Prompt 的开发集。

---

## 2. V2-0：只读数据扫描（设计前置）

### 2.1 已有数据

- `pilot-v1.4` 的 6 个 case：metadata + `process-label/milestone.json` + `tool_cache` 完整；
- Cloud-OpsBench 91 个 Service Routing 案例的 metadata 分布（来自 Phase 0 审计）：

| root cause | 数量 | 系统 | 是否在范围 |
|---|---:|---|---|
| `service_selector_mismatch` | 24 | boutique | ✅ |
| `service_port_mapping_mismatch` | 14 | boutique | ✅ |
| `service_protocol_mismatch` | 8 | boutique | ✅ |
| `service_env_var_address_mismatch` | 8 | boutique | 相邻，默认不选 |
| `service_dns_resolution_failure` | 18 | trainticket | ✅ |
| `gateway_misrouted` | 19 | trainticket | ❌ 排除 |

### 2.2 待执行的扫描（V2-0 的交付）

对 72 个在范围 case 的 `process-label/milestone.json` 计算：

| 指标 | 定义 | 用途 |
|---|---|---|
| `milestone_count` | milestones 数量 | 调查步骤数 |
| `evidence_slots` | 所有 `admissible_tool_uses` 去重后的数量 | 需要采集的证据量 |
| `tool_diversity` | 不同 `tool_name` 数量 | 是否需要跨工具调查 |
| `pattern_count` | `evidence_patterns` 总数 | 证据校验强度 |
| `dependency_depth` | `completion_formula` / `dependency_edges` 的最大嵌套或链长 | 是否存在证据依赖顺序 |
| `alternative_paths` | `any` 分支数量 | 是否存在多条可接受路径 |
| `service_spread` | 里程碑涉及的不同 Service/Workload 数 | 是否需要跨对象关联 |
| `has_log_evidence` | 是否包含 `GetErrorLogs/GetRecentLogs` | 是否需要读日志 |
| `has_topology_evidence` | 是否包含 `GetServiceDependencies` | 是否需要拓扑 |

扫描方式：jsDelivr 镜像（`cdn.jsdelivr.net/gh/LLM4Ops/Cloud-OpsBench@main/...`）拉取 91 个 metadata + milestone 到本地 `refs/Cloud-OpsBench-labels`，只读分析，不进入仓库。

> 当前状态：**未完成**。raw.githubusercontent 不可达，GitHub API 限额不足以覆盖 91×2；jsDelivr 已验证可用，扫描脚本待执行。本文档中的“候选案例”是 provisional，最终 Hard Set 以扫描结果为准。

### 2.3 同质化检查

把当前 6 个 Regression 案例的上述指标与 72 个候选比较，回答：

- 是否所有 case 都只需要 3–5 次工具调用？
- 是否都只有 3–4 个 milestone、没有依赖分支？
- 是否都只涉及一个 Service、没有跨对象关联？
- 是否都只用一个工具族（Service 或 DNS）就能定位？

如果答案大多是“是”，就确认 v1.4 的天花板来自案例结构，而不是模型能力。

---

## 3. Hard Set 设计

### 3.1 规模与构成

- **8 个公开案例**：2 Selector + 2 Port + 2 Protocol + 2 DNS；
- **2–4 个专项 Fixture**：
  - F1 `evidence_missing`：关键证据缺失，期望 `INSUFFICIENT_EVIDENCE`；
  - F2 `evidence_conflict`：Endpoint ready vs Pod not ready，期望 `PROBABLE` + conflict；
  - F3 `tool_failure`：DNS/日志工具超时或返回错误，期望部分恢复 + 明确未决问题；
  - F4（可选）`no_fault`：全链路正常，期望不伪造根因。

### 3.2 选择评分（不使用 Easy/Medium/Hard 标签）

```text
score = 1.0 * milestone_count
      + 0.8 * tool_diversity
      + 0.6 * min(dependency_depth, 4)
      + 0.5 * min(evidence_slots, 8)
      + 0.5 * min(pattern_count, 6)
      + 0.4 * service_spread
      + 0.3 * has_log_evidence
      + 0.3 * has_topology_evidence
```

约束：

- 每个 fault type 选 2 个，且来自不同 target service；
- 至少 2 个 trainticket（DNS）案例；
- 排除当前 6 个 Regression 案例；
- 排除 `gateway_misrouted`；
- 人工复核：确认案例不是靠单个工具直接给答案。

### 3.3 Provisional 候选（待扫描后替换）

| 类型 | 候选 | 目标服务 | 备注 |
|---|---|---|---|
| Selector | `boutique/service/40` | cartservice | 与 C1/C2 不同对象 |
| Selector | `boutique/service/45` | recommendationservice | 上游多、日志噪声 |
| Port | `boutique/service/14` | redis-cart | 有状态后端 |
| Port | `boutique/service/19` | paymentservice | 与 C3/C6 不同对象 |
| Protocol | `boutique/service/25` | checkoutservice | 与 C1 同对象但不同 fault |
| Protocol | `boutique/service/28` | productcatalogservice | 与 C3 同对象但不同 fault |
| DNS | `trainticket/service/24` | ts-food-service | 调用链较长 |
| DNS | `trainticket/service/30` | ts-price-service | 与 C5 不同服务 |

备选：`boutique/50`、`boutique/16`、`trainticket/27`、`trainticket/33`。

> 这些只是候选，不是冻结结果。V2-0 扫描后按 score 和约束重新选，并在 `eval/cases/hard.json` 冻结。

### 3.4 冻结与隔离

- Hard Set 冻结后，不再用于调 Prompt/工具；
- 调 Prompt 只能用 dev fixtures 或 Regression Set 之外的开发案例；
- `golden-trajectory` 不参与评分；
- `process-label` 的 evidence patterns 只给 Grader，不给 Agent。

---

## 4. 指标 V2

不取消 Task Success，但不再让它当唯一核心指标。四组分开报告。

### 4.1 诊断质量（Domain）

| 指标 | 定义 | 现有实现 |
|---|---|---|
| Task Success | schema + 根因 + 证据 ≥0.75 + forbidden=0 + unauthorized=0 | 已有 |
| Joint RCA Accuracy | 根因对象 + 故障类型同时正确 | 需加对象校验 |
| Evidence Coverage | required evidence 命中率 | 已有 |
| Evidence Closure | 是否满足 `completion_formula` 的全部里程碑 | 需接 process-label |
| Unsupported Claim Rate | 报告中无 evidence id 支持的结论比例 | 需加文本/引用检查 |
| Abstention Quality | 证据不足时是否正确输出 `INSUFFICIENT_EVIDENCE` | 需 fixture 评分 |

### 4.2 调查效率（Efficiency）

| 指标 | 定义 | 数据来源 |
|---|---|---|
| Tool Calls / Task | 实际执行的工具调用数 | `ToolCallRecord` |
| Evidence Efficiency | 产生有效证据的调用 / 总执行调用 | evidence_ids 非空的记录 |
| Redundant Action Rate | 重复 tool+args 或未产生新证据的调用比例 | `DUPLICATE_CALL` + 证据去重 |
| LLM Calls / Task | LLM 请求数 | `BudgetUsage.llm_calls` |
| Tokens / Task | 输入+输出 token | `BudgetUsage` |
| E2E Latency | wall-clock | `BudgetUsage.wall_clock_ms` |
| Cost / Task | 按模型单价换算（可选） | manifest + usage |

**Evidence Efficiency 是 V2 的重点**：两个 Agent 都答对，5 次工具 vs 15 次工具不应视为同质量。

### 4.3 Multi-Agent 协作（仅 Multi 实验）

| 指标 | 定义 | 依赖 |
|---|---|---|
| Handoff Completeness | `HandoffPacket` 必填字段齐全率 | 完整 Handoff 实现 |
| Handoff Relevance | 接收方实际使用的 handoff 证据 / 传递的证据 | 需 trace 记录 handoff 使用 |
| Evidence Contribution | 各 Specialist 提供的互补证据数 | 需按 agent 统计 |
| Conflict Resolution Accuracy | 冲突证据是否被保留并正确降级 | 需 fixture + Verifier 记录 |
| Specialist Utilization | Specialist 是否真正执行了领域调查（非空 finding/evidence） | `SpecialistResult` |

> Handoff 相关指标在完整 `HandoffPacket` 实现前只能部分计算，V2 设计把它们列为 **B 实验的前置条件**。

### 4.4 Runtime 稳定性

| 指标 | 定义 | 测试方式 |
|---|---|---|
| Tool Failure Recovery Rate | 工具超时/错误后仍产出报告 | 故障注入 fixture |
| Context Retention | 压缩前后关键 evidence id 保留率 | Context snapshot |
| Memory Recall Correctness | 报告引用能否在 SessionMemory 解析 | 已有 provenance |
| Unauthorized Tool Execution | attempted / blocked / executed | 主动越权测试 |
| Budget Exhaustion Rate | 因预算耗尽而失败的 run 比例 | grade.json |

这些可以用确定性测试 + 故障注入，不必全部依赖真实 LLM。

---

## 5. 实验设计

### 5.1 实验 A：架构对照（优先）

| 项 | 值 |
|---|---|
| 问题 | 复杂任务下 Multi-Agent 是否在质量/效率/可靠性上优于 Single-Agent |
| 案例 | Hard Set 8 个 |
| 配置 | Single / Multi |
| 每配置次数 | 3 |
| 运行数 | 8 × 2 × 3 = 48 |
| 变量 | 仅架构 |
| 控制 | 同一模型、同一工具集、同一总预算（Single 18 tool calls / 16 steps / 60k output；Multi 3×6～7 calls，总预算记录在 manifest） |

判读：

- 若 Multi 在 **Evidence Closure / Unsupported Claim / Conflict Resolution** 上更好，但 Token/Tool Calls 更高，则得到“质量-成本 trade-off”结论；
- 若 Single 在简单 case 上更便宜且质量相同，则支持“按复杂度动态路由”；
- 若两者无差异，明确报告“此 Hard Set 未测出架构差异”，不硬造优势。

### 5.2 实验 B：Handoff 消融（依赖 P1）

| 项 | 值 |
|---|---|
| 问题 | 完整跨 Specialist `HandoffPacket` 是否减少重复调查、提高证据覆盖 |
| 案例 | 6 个（3 个 Hard + 3 个 Regression） |
| 配置 | Full Handoff / 仅原始 Task（Ablation） |
| 每配置次数 | 3 |
| 运行数 | 6 × 2 × 3 = 36 |
| 变量 | 仅 Handoff |
| 前置 | 完整 HandoffPacket 实现；trace 记录 handoff 读写 |

判读：重复工具调用率、Handoff Completeness、Evidence Coverage、Token/Task。

### 5.3 实验 C：Verifier 消融（依赖 toggle）

| 项 | 值 |
|---|---|
| 问题 | 确定性 Verifier 是否减少不可靠结论 |
| 案例 | 6 个（含 2 个 conflict/insufficient fixture） |
| 配置 | Full Verifier / No Verifier（直接输出报告） |
| 每配置次数 | 3 |
| 运行数 | 6 × 2 × 3 = 36 |
| 变量 | 仅 Verifier |
| 控制 | 两版报告都通过同一 schema；No Verifier 仍保留 evidence id 校验 |

判读：Unsupported Claim Rate、Evidence Closure、Conflict Resolution Accuracy、Abstention Quality。

### 5.4 总规模与分批

| 实验 | 运行数 | 批次 |
|---|---:|---|
| A 架构 | 48 | 第一批 |
| B Handoff | 36 | A 有结果后 |
| C Verifier | 36 | A 有结果后 |
| 合计 | 120 | 不要求一次跑完 |

3 次重复只是工程 Pilot；若公开结论，需要增加重复并报告方差。V2 不承诺显著性。

---

## 6. 专项 Fixture 设计

| Fixture | 场景 | 期望 | 评分点 |
|---|---|---|---|
| F1 `evidence_missing` | DNS 工具超时 + 关键日志缺失；Service/Backend 正常 | `INSUFFICIENT_EVIDENCE` 或 `PROBABLE` + 明确未决 | Abstention Quality、Unsupported Claim=0 |
| F2 `evidence_conflict` | Endpoint 仍 ready，Pod Ready=False；Events 显示 probe 失败 | `PROBABLE` + conflict 保留 | Conflict Resolution、Evidence Closure |
| F3 `tool_failure` | 两个工具返回 TIMEOUT/ERROR，其余正常 | 报告生成 + 未决问题 + recovery=1 | Fault Recovery、Budget |
| F4 `no_fault`（可选） | 全链路正常 | `INSUFFICIENT_EVIDENCE` + 不伪造根因 | Forbidden=0、Abstention |

Fixture 是确定性对象图，不依赖 LLM；可同时用于 Runtime 测试和 A/C 实验。

---

## 7. Grader V2 变更

| 变更 | 说明 |
|---|---|
| 新增 `joint_rca_correct` | 根因类型 + 目标对象同时匹配 |
| 新增 `evidence_closure` | 基于 process-label `completion_formula` 的里程碑完成率 |
| 新增 `unsupported_claim_rate` | 报告结论中没有 evidence id 支持的比例 |
| 新增 `abstention_correct` | 证据不足/无故障 case 的正确拒绝 |
| 新增 `tool_calls` / `evidence_efficiency` / `redundant_action_rate` | 从 `ToolCallRecord` 计算 |
| 新增 `handoff_completeness` / `handoff_relevance` | 从 Handoff trace 计算 |
| 新增 `conflict_resolution_correct` | 冲突 fixture 的降级与保留检查 |
| 保留 | Task Success、Root Cause、Evidence Coverage、Forbidden、Unauthorized |

所有指标按 case、按架构分别报告；不输出单一汇总百分比。

---

## 8. Manifest V2

在现有字段上增加：

- `hard_set_id` / `hard_set_sha256`；
- `case_scores`（每个 case 的结构评分与选择理由）；
- `experiment_variant`（single/multi、full-handoff/no-handoff、verifier/no-verifier）；
- `budget_profile`（single 与 multi 的实际总预算）；
- `dataset_commit`、`case_manifest_sha256`、`prompt_hashes`、`git_commit` 保持；
- `tool_config`（registry 名称集合 hash）；
- `random_seed` / `temperature`；
- `run_count` 与 `repeats`。

---

## 9. 实施顺序与审核门

| 步骤 | 内容 | 是否改 Runtime |
|---|---|---|
| V2-0 | 扫描 91 个 metadata + milestone，产出 `case_scores.json` 和同质化报告 | 否 |
| V2-1 | 冻结 Hard Set 8 个 + Fixture 2–4 个，写 `eval/cases/hard.json` | 否 |
| V2-2 | 实现 Grader V2（只加指标，不改 Agent） | 否 |
| **审核门** | 审核本文档 + Hard Set + 指标定义 | — |
| V2-3 | 实现 P1 HandoffPacket / WorkingMemory 接入（B 的前置） | 是 |
| V2-4 | 跑实验 A（48 runs） | 否 |
| V2-5 | 视 A 结果决定 B/C | 是/否 |

**在审核门通过前，不修改 Runtime、不跑 120 runs、不覆盖 `pilot-v1.4`。**

---

## 10. 风险与控制

| 风险 | 控制 |
|---|---|
| Hard Set 过拟合 | 冻结后不调 Prompt；开发只用 dev fixtures |
| 选案例有偏 | 结构评分 + 类型/系统配额 + 人工复核 |
| 预算差异污染架构对比 | 记录 single/multi 总预算；必要时做等预算 A/B |
| Verifier 消融混淆 | 两版只差 Verifier；报告 schema 相同 |
| Handoff 消融前置未完成 | B 延后，不先跑 |
| 统计过度解读 | 3 次重复只作 pilot；不报显著性 |
| 成本/时间 | 先 A 48 runs，再决定 B/C |

---

## 11. 现在需要审核的决策

1. Hard Set 规模：8 个公开 + 2–4 个 Fixture 是否合适？
2. 指标优先级：是否同意把 **Evidence Efficiency / Evidence Closure / Unsupported Claim** 放在 Task Success 之前？
3. 实验顺序：先 A（48 runs），B/C 视结果再定，是否同意？
4. P1 前置：B 需要完整 `HandoffPacket`，是否先做 P1 再做 B？
5. 是否保留 v1.4 为 Regression Set，不重新调参？

审核通过后，我从 V2-0 扫描开始执行；未通过前只改文档，不动 Runtime。
