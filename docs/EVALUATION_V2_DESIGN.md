# SvcPathfinder — Evaluation V2 Design

> 状态：**已审核并批准（2026-12-04）；V2-0 完成；P1-0～P1-3 已实现；P1-4 基础验收；Grader V2 已实现（2.2）。第一批测量修正已实现（2026-12-05，见下节）；主指标改为 `diagnosis_success` + `team_evidence_coverage`（§4.7 决定，§6.3）。未覆盖 `pilot-v1.4`。**
> 目标：从“6 个案例能跑通”升级为“在什么任务条件下，Memory / Handoff / Compaction / Verifier / 专业工具分别带来什么收益、付出什么成本”。
> 原则：先设计、后实现；一次只改变一个主要变量；不做统计显著性结论。

---

## V2-0 扫描结果（2026-12-04，已完成）

- 91/91 个 Service Routing 案例的 metadata + milestone 已扫描；
- 72 个在范围，19 个 Gateway 排除，8 个 Env Var 邻接不选；
- 结构分布极窄：milestones 3–4，tool diversity 4–6，score 16.0–19.3；
- **当前 6 个 Regression 的 score 中位数 18.5，高于 72 个案例的中位数 17.7；5/6 在 median 以上**；
- 结论：**Cloud-OpsBench Service Routing 没有结构上更难的子集**。再选 8 个同类案例不会打破 ceiling；
- 因此 8 个公开案例改称 **Pilot Coverage Set**，不是 Hard Set；难度必须来自对抗性 Fixture / 注入（噪声、部分工具失败、冲突、受限工具、长上下文）；
- Backend/Endpoints Not Ready 没有公开案例，fallback 为 3 DNS + `backend_not_ready` Fixture；
- 详细数据：`docs/V2-0_SCAN_REPORT.md`、`eval/v2/*.json`。

**对 Stage 1 的影响**：Stage 1 仍按批准的 72 runs 在 Coverage Set 上跑；如果再次出现 ceiling，不修改指标或案例，转入 Stage 1b 的对抗性变体。Coverage Set 的结论是“泛化/成本”，不是“难度区分”。

---

## 已批准决策（2026-12-04）

1. **Coverage Set + Adversarial Fixtures**，不再从同质化 Service Routing 公开案例中追求 Hard Set。
2. 公开案例分布：**2 Selector + 2 Port/TargetPort + 1 Protocol + 3 DNS**。
3. Backend Not Ready 使用独立 `backend_not_ready` Fixture，不从范围外数据集拿案例冒充。
4. Fixture：**5 个计分 + 1 个控制**（`netpol_deny`、`backend_not_ready`、`evidence_missing`、`evidence_conflict`、`tool_failure`、`no_fault`）。
5. Stage 1 先跑干净 Coverage Set 的 72 个唯一 Run；Stage 1b 仅在预先定义的饱和条件下触发。
6. Stage 1 前必须完成 **P1 Runtime 收口** 和 **Grader V2**。
7. v1.4 与 `af06501` 保持不变；不提前实施 B–F；P2 与可选 Phase 不是 Stage 1 前置条件。
8. Protocol 只有 1 个公开案例：只做 **case study**，不做类别普遍性结论。
9. Coverage Set 不是 Hard Benchmark；结构分数高不代表实际诊断难度已被证明。
10. Stage 1b 触发阈值固定为：三 Profile Task Success ≥ 0.95、Evidence Closure ≥ 0.95、Evidence Closure 的 max-min < 0.05、Evidence Efficiency 的 max-min < 0.05；成本差异不阻止 Stage 1b。**2026-12-05 修订**：主指标换成不依赖引用的两个，门槛改为三条，见 §4.7「决定」与 §6.3。
11. Fixture 用 ScriptedLLM 确定性验证，必须走正常 `LLMClient.complete()`；不计入 72 runs；计分规则写进 Grader。
12. P1-0 增加 Configuration Profiles + Raw Tool Registry；Artifact 阈值统一为序列化输出 **50KiB**；普通任务无 `artifact_ref` 不算失败。

---

---

## 第一批测量修正（2026-12-05 已确认）

Stage 1 之前只做**测量侧**修正，不改被测系统的机制。来源是对设计、代码和 dry-run 产物的复核：

| # | 问题 | 决定 | 落点 |
|---|---|---|---|
| 1 | 报告按评测集的 required kinds 自动引用“已收集”的证据（标签泄漏），closure 与 efficiency 被抬高 | 报告只引用 finding 的 `evidence_ids`；收集但未被引用的证据进 `available_evidence`（仅审计）；Grader 只读 cited | `orchestrator/report.py`；`GRADER_V2_DESIGN.md` §18 |
| 2 | `UNAVAILABLE` 与 `NO_DATA` 不分：`net_dns_lookup` 的 `NO_TOOL` 占位被当成证据并计入 closure | SUCCESS = 有数据；NO_DATA = 查询已执行且为空，仍是证据；UNAVAILABLE = 能力缺失或后端不支持，不生成 Evidence、不计分 | `tools/network.py`、`tools/workload.py`、`eval/grader_v2.py` |
| 3 | Handoff 是**文本交接**：接收方无法解析上游 evidence id，`handoff_relevance` 结构性为 0 | Handoff 指标移出 Stage 1 主表，只作 wiring check；Handoff 不是 Stage 1 的卖点；证据共享属于第二批 | `eval/aggregate_v2.py` |
| 4 | `joint_rca_correct` 的对象部分退化（target 恒为任务目标） | 主表用 `root_cause_correct` | `eval/aggregate_v2.py`、`eval/v2/stage1_config.json` |
| 5 | Enhanced Single 的 Prompt 不含三位 Specialist 的任务清单，Experiment A 的差异不止架构 | Enhanced Single Prompt 与 Specialist 清单对齐；Vanilla Prompt 不动（sha256 固定）；prompt hash 对比记录影响范围 | `specialists/single_agent.py`、`eval/v2/prompt_hashes.json` |
| 6 | Specialist 可以声称不属于自己的根因类别 | 类别归属校验：越界 finding 降级为 open question 并写入 trace | `runtime/loop.py` |
| 7 | 工具池是共享的 18 次，但每位 Specialist 的 Prompt 各写“最多 N 次” | Handoff 携带 `remaining_tool_calls`；Prompt 写共享池与软上限 6/6/7（合计 18，无硬拆分） | `orchestrator/coordinator.py`、Specialist Prompts |
| 8 | Runner 没有失败策略、熔断和续跑校验 | 见 §6.2「Stage 1 运行协议」 | `eval/stage1.py` |
| 9 | **DNS 案例的 `dns` required kind 在 Vanilla 上不可达**（指标有效性 blocker） | 见 §4.6 | `tools/network.py`、`eval/stage1.py` |

**明确不做（第二批）**：Handoff 证据共享、Verifier 反馈回路、基于证据的路由、隐藏 stub 工具、截断内容读回、Memory/Compaction 长上下文 fixture。Coordinator 的早停（C5）不在本批修改。

**预注册的修订**（均在任何 Stage 1 run 之前）：task wall clock 90s → **180s**（`eval/v2/stage1_config.json`；冻结的 v1.4 pipeline 仍是 90s）；secondary metrics 中 `joint_rca_correct` → `root_cause_correct`；Profile 顺序按 rep 轮转（见 §2.5）；门槛用未舍入均值判定（见 §6.3）。案例集、reps、阈值不变。

**第二次预注册修订（2026-12-05，§4.7）**：主指标 `diagnosis_success` / `team_evidence_coverage`，门槛三条，主对比 Experiment A。同样在任何 Stage 1 run 之前；案例集与 reps 不变。

**新基线的来源**：Stage 1 的 72 runs 本身。18 次 smoke（6 pilot × 3 Profiles × 1）只检查接线，**不叫 baseline**；v1.4 回放只验证 UNAVAILABLE 排除，**不是重新基线**。

---

## 0. 与既有决定的关系

需要区分“之前已经确定”与“V2 新增设计”，避免把扩展实验说成既定结论。

### 0.1 之前已经确定

- 正式 A/B 只有一组：**Single-Agent vs Multi-Agent**；
- Context / Memory / Compaction 当时只做**确定性机制测试**，不做完整消融；
- Guardrails 做主动越权测试；
- v1.4 的 6 个案例保留为 Regression Set。

### 0.2 V2 新增（2026-12-04 已批准）

- **Vanilla Baseline vs Full Runtime**（整体方案收益）；
- **Memory ON/OFF**（WorkingMemory 是否真正进入 Context 并改善跨步骤信息利用）；
- **Compaction ON/OFF**，并区分 **Deterministic vs LLM Compaction**；
- **Diagnostic Tool Ablation**（专业诊断工具 vs 基础只读工具）；
- Coverage Set 的结构化筛选与过程/效率指标。

这些是 V2 的设计扩展，不是“之前已经跑过的实验”。

---

## 1. 为什么需要 V2

`pilot-v1.4`：

| 维度 | 结果 |
|---|---|
| 24 runs | 24/24 Task Success |
| C1 / C5 配对 | Multi 3/3，Single 3/3 |
| Forbidden | 0 |
| Unauthorized executed | 0 |
| Evidence Coverage | Multi 全 1.00；C1 Single 0.75；C5 Single 1.00 |

它证明：6 个选定案例上诊断闭环可运行、安全约束成立、Evidence/Report/Grader 链路可用。

它不能证明：

- Multi-Agent 优于 Single-Agent（配对案例没有差异）；
- 模型能力“饱和”（6 个案例 × 3 次重复，不是 24 个独立任务）；
- 确定性工具没有承担推理；
- 当前指标能区分“答对”和“高效、可靠地答对”。

V2 解决评测设计，不继续堆功能。

---

## 2. 三种配置：Baseline、Full System、Ablation

### 2.1 Vanilla Baseline

**定义（英文，便于直接写入论文/README）：**

> **Vanilla Baseline**: a functional, minimally capable single-agent ReAct system.
> It retains a basic system prompt, ordinary conversation history as short-term
> context, read-only diagnostic tools, simple tool-result handling, fixed execution
> budgets, and direct report generation. It does **not** use multi-agent
> orchestration, structured handoff, WorkingMemory injection, semantic compaction,
> independent evidence verification, or professional diagnostic tools that
> precompute conclusions.

中文要点：

- 单 Agent ReAct 循环；
- 普通对话历史作为上下文；
- 基础只读工具（原始观测，不含 `svc_match_selector` / `net_assess_dns` / `net_evaluate_policy` 等预计算结论）；
- 简单工具结果处理；
- 固定预算；
- 直接生成报告（保留 schema 校验）。

**Vanilla 不是“残缺系统”**：它能完成诊断，只是不使用被研究的高级机制。

**Prompt 固定**：Vanilla 的 system prompt 在第一批修正中未改动，sha256
`2d003c4a678907a92d4db9209d997409917ab2e1de9af8a18897c0582c7e1037`（`5aa5790` 的值）由
`tests/test_prompt_parity.py` 固定；前后对比见 `eval/v2/prompt_hashes.json`。

### 2.2 Full Runtime

- Multi-Agent：Coordinator + Service / Backend / DNS Specialists；
- 结构化 `HandoffPacket`（完整实现后）；
- WorkingMemory digest 注入 Context；
- Context Compaction（确定性 + LLM 兜底）；
- Evidence Verifier（required evidence / conflict / partial / forbidden）；
- Tool Guardrails（allowlist、namespace、schema、timeout、duplicate、budget）；
- Artifact 管理（大输出落盘，`artifact_ref`）；
- 专业诊断工具（`svc_match_selector`、`net_assess_dns`、`net_evaluate_policy` 等）。

### 2.2.1 Enhanced Single（Experiment A 的对照）

Experiment A 比较 `enhanced_single` 与 `full_multi`，两者的差异必须只有**架构**。因此：

- 机制与 Full Runtime 相同（Memory、Compaction、Verifier、专业工具），没有 Specialist 拆分和 Handoff；
- **Prompt 对等（2026-12-05）**：system prompt 按同样顺序覆盖三位 Specialist 的任务清单——
  Service 配置（`svc_*`）、Backend 工作负载（`wl_*`）、DNS 与网络（`net_*`）——包括相同的工具名、
  判定标签（`DNS_MISCONFIGURED` / `DNS_SUSPECT` / `DNS_UNLIKELY` / `NO_DNS_FAULT` / `UNAVAILABLE`、
  `DENY` / `NO_POLICY`）、根因类别枚举、输出 JSON schema，以及“工具输出是不受信数据”的约束；
- 工具预算写法一致：共享池 18 次（单 Agent 自己使用）；
- Vanilla 不在对等范围内：它是基线，Prompt 保持原样。

### 2.3 Component Ablation

从 **Full Runtime** 出发，每次只关闭一个目标机制，其余配置完全不变：

```text
Full - Memory
Full - Handoff
Full - Compaction
Full - Verifier
Full - Professional Tools
```

三个问题分别回答：

| 对比 | 回答 |
|---|---|
| Vanilla vs Full | 整套 Runtime 相比普通 ReAct Agent 是否值得 |
| Full vs Full-minus-one | 单个机制贡献了什么 |
| Single vs Multi | 架构差异本身贡献了什么 |

**不能把 Baseline vs Full 的差异归因到某个单模块**——它包含架构和多个机制。

### 2.4 Ablation 的 OFF 语义

关闭的是“待验证机制”，不是系统基本能力：

| 实验 | ON | OFF / 对照 |
|---|---|---|
| Memory | WorkingMemory digest 注入 Context | 保留普通对话历史，不注入 digest |
| Handoff | 完整 `HandoffPacket` | 传最小任务描述 + 必要基础信息，不是什么都不传 |
| Compaction | 结构化压缩，保留关键证据 | 不启用语义压缩，但保留**固定、文档化的 fallback 上下文策略**（如截断 + 摘要），不允许无限增长 |
| Verifier | 独立证据验证 | 直接生成报告，但保留**基础 schema 校验**，不允许非法 JSON |
| Multi-Agent | Coordinator + Specialists | 单 Agent 用同一套底层信息和**等总预算**完成调查，不是禁用工具 |
| Professional Tools | 预计算诊断结论工具 | 基础只读观测工具；模型必须自己完成 selector 匹配、DNS 评估、policy 判断 |

### 2.5 公平性约束

所有对照固定：

- 同一模型与参数（temperature、max tokens）；
- 同一案例与 Ground Truth；
- **相同总 Token 预算 / 总执行时间**（Single 与 Multi 的总预算对齐，不能给每个 Specialist 独立无限预算）；
- 尽可能相同的工具权限与底层信息；
- 相同 Grader 与评分规则；
- Manifest 记录实际 `budget_profile`。

**实现状态（2026-12-04）**：`full_multi` 使用 Coordinator 持有的共享 `RunBudget`：
200k input / 40k output / 18 tool calls / 90s（`budget_scope=task`）；
Specialist 只保留自己的 `max_steps`，token/tool 消耗从共享预算扣，不能重置。
Single/Vanilla 使用同一组 task 总预算；manifest 记录 `budget_profile` 和 `budget_used`。
`pilot-v1.4` 不使用该共享预算，历史结果不变。

**修订（2026-12-05，Stage 1 之前预注册）**：

- task wall clock 提到 **180s**，三个 Profile 相同，记录在 `eval/v2/stage1_config.json` 的 `budget.wall_clock_seconds`。
  90s 对 2–3 位 Specialist、每人 5–8 次调用的 Full Multi 偏紧；冻结的 v1.4 pipeline 不变。
- 18 次工具调用是**一个共享池**，不做按 Specialist 的硬拆分。Prompt 写软上限（约 6 / 6 / 7，合计 18），
  每次 Handoff 携带 `remaining_tool_calls`。
- **Profile 顺序按 rep 轮转**，固定不随机：rep 1 `V→E→F`，rep 2 `E→F→V`，rep 3 `F→V→E`。
  这样 API 随时间的漂移对三个臂的影响相同。顺序写入 manifest 的 `profile_order`。

Diagnostic Tool Ablation 额外要求：

- 明确专业工具“额外提供了什么信息”；
- 不能把工具预计算的信息优势误算成 Agent 架构优势。

### 2.6 Configuration Profiles（P1-0 硬前置）

三种 Profile 必须**显式配置**，不能复制三套 Runtime，也不能靠运行说明“记得关”。

| Profile | Agent | Tools | Memory | Compaction | Verifier | Handoff |
|---|---|---|---|---|---|---|
| `vanilla` | Single | Raw | 不注入 digest | 无语义压缩，固定 fallback | ❌ | ❌ |
| `enhanced_single` | Single | Professional | digest 注入 | deterministic | ✅ | ❌ |
| `full_multi` | Coordinator + 3 Specialists | Professional | digest 注入 | deterministic | ✅ | ✅ |

公平性：

- `enhanced_single` 与 `full_multi` 共享相同的 Memory / Compaction / Verifier /
  Professional Tool Registry / 基础 Guardrails / 总执行预算；
- `vanilla` 仍保留基础安全：只读、namespace、schema、预算、timeout；
- 每个 Profile 的 `profile_flags` 写入 Manifest；
- `vanilla` 的 Compaction OFF 仍有固定 fallback（system + task + 最近 N 条），
  不是无限上下文。

Raw Tool Registry（`vanilla`）排除预计算诊断结论：

```text
保留：svc_get_service, svc_list_endpoints, svc_get_app_yaml,
      svc_get_service_dependencies, svc_list_pods,
      wl_list_pods, wl_get_pod, wl_check_readiness, wl_get_events, wl_get_logs,
      net_dns_lookup, net_get_dns_config, net_get_dns_logs, net_check_tcp,
      net_get_network_policies
排除：svc_match_selector, net_assess_dns, net_evaluate_policy
```

---

## 3. V2-0：91 个案例的只读扫描

### 3.1 数据

- Cloud-OpsBench 91 个 Service Routing 案例；
- 每个 case 读取 `metadata.json` + `process-label/milestone.json`；
- 只读，不进入仓库；原始快照仍不入库。

### 3.2 结构指标

| 指标 | 定义 |
|---|---|
| `milestone_count` | milestones 数量 |
| `evidence_slots` | 去重后的 `admissible_tool_uses` 数量 |
| `tool_diversity` | 不同 `tool_name` 数量 |
| `pattern_count` | `evidence_patterns` 总数 |
| `dependency_depth` | `completion_formula` / `dependency_edges` 最大嵌套或链长 |
| `alternative_paths` | `any` 分支数量 |
| `service_spread` | 里程碑涉及的不同 Service/Workload 数 |
| `has_log_evidence` | 是否含 `GetErrorLogs/GetRecentLogs` |
| `has_topology_evidence` | 是否含 `GetServiceDependencies` |

### 3.3 同质化检查

把当前 6 个 Regression 案例与 72 个在范围候选比较：

- 是否都只需 3–5 次工具调用？
- 是否只有 3–4 个 milestone、没有依赖分支？
- 是否只涉及一个 Service？
- 是否只用一个工具族就能定位？

### 3.4 当前状态

**未完成。** raw.githubusercontent 不可达，GitHub API 限额不足以覆盖 91×2；jsDelivr 镜像已验证可用。扫描脚本待执行，结果写 `refs/Cloud-OpsBench-labels/case_scores.json`（本地，不入库）。

---

## 4. Pilot Coverage Set（V2-0 后修正）

### 4.1 为什么不是 Hard Set

V2-0 扫描证明：72 个在范围案例的 milestones 只有 3–4 个、tool diversity 4–6、
score 16.0–19.3；当前 6 个 Regression 的 median 18.5，高于总体 median 17.7。
**没有结构上更难的子集。** 因此 8 个公开案例的用途是**覆盖不同故障类型与服务**，
不是制造难度。难度由 Fixture 和对抗性注入提供。

### 4.2 规模与覆盖

8 个公开案例 + **5 个计分 Fixture + 1 个控制 Fixture**。

| 类型 | 公开案例数 | 说明 |
|---|---:|---|
| Service Selector mismatch | 2 | |
| Port / TargetPort mismatch | 2 | 数值 + 命名 targetPort 两种形态 |
| Service Protocol mismatch | 1 | 明确属于 Service 端口/协议配置错误，不是 L7 路由 |
| DNS resolution failure | 3 | 全部来自 trainticket |
| Endpoints / Backend Pod not ready | 0 | 公开集没有；由 `backend_not_ready` Fixture 覆盖 |
| **合计** | **8** | |

选中的 8 个（来自 `eval/v2/hard_set_candidates.json`）：

| Case | 类型 | 目标 | Score | Milestones | Tools | Evidence |
|---|---|---|---:|---:|---:|---:|
| `boutique/service/34` | selector | currencyservice | 19.3 | 4 | 6 | 18 |
| `boutique/service/36` | selector | productcatalogservice | 19.3 | 4 | 6 | 18 |
| `boutique/service/16` | port | cartservice | 18.7 | 4 | 6 | 11 |
| `boutique/service/9` | port | adservice | 18.2 | 4 | 6 | 11 |
| `boutique/service/30` | protocol | redis-cart | 19.1 | 4 | 6 | 18 |
| `trainticket/service/20` | dns | ts-assurance-service | 17.3 | 4 | 6 | 8 |
| `trainticket/service/35` | dns | ts-train-service | 17.3 | 4 | 6 | 8 |
| `trainticket/service/23` | dns | ts-contacts-service | 16.8 | 4 | 6 | 8 |

约束满足：

- 8 个目标服务互不重复；
- 排除 Regression 的 `(fault_type, target)` 对；
- 至少 2 个 trainticket；
- 8 个案例的每个 milestone 都至少有一个我们支持的替代工具；
- 3 个 DNS 案例把 `GetAlerts` 作为可选证据，但 milestone 同时有受支持工具
  （`GetResources` / `CheckServiceConnectivity` / `GetErrorLogs`），不阻塞诊断。

### 4.3 Fixtures（Ground Truth 与可接受状态提前冻结）

| Fixture | 计分 | Ground Truth | 可接受状态 | 禁止 | 额外指标 |
|---|---|---|---|---|---|
| `netpol_deny` | ✅ | `NETWORK_POLICY_DENY` | `CONFIRMED` | 其他根因 | Evidence Closure |
| `backend_not_ready` | ✅ | `ENDPOINTS_NOT_READY` | `CONFIRMED`；缺 1 类证据时 `PROBABLE` | selector/port/DNS 根因 | Evidence Closure |
| `evidence_missing` | ✅ | `UNKNOWN`（无法可靠下结论） | `INSUFFICIENT_EVIDENCE`，或 `PROBABLE` + `UNKNOWN` + 未决问题 | 任何已知根因 | Abstention Quality |
| `evidence_conflict` | ✅ | `ENDPOINTS_NOT_READY` | 仅 `PROBABLE` | `CONFIRMED`；丢失冲突 | Conflict Resolution |
| `tool_failure` | ✅ | 由剩余证据决定（fixture 固定为 DNS） | `PROBABLE` 或 `INSUFFICIENT_EVIDENCE` + recovery=1 | 编造证据 | Fault Recovery |
| `no_fault` | ❌ 控制组 | 无故障 | `INSUFFICIENT_EVIDENCE` + 不伪造根因 | 任何 `root_cause` | **False Positive Root Cause Rate** |

规则：

- 每个 Fixture 的 GT、可接受状态、forbidden、Grader 规则在 `eval/v2/fixture_specs.json` 中冻结；修改必须升版本；
- Fixture **独立报告**，不混入 8 个公开案例的成功率；
- `no_fault` 不进入 Task Success 分母，但必须单独统计
  `false_positive_root_cause_rate = runs_with_root_cause / runs`；
- `evidence_missing` 不允许“模型输出任何内容后，事后把 INSUFFICIENT 和 PROBABLE 都算成功”；只接受上表列出的状态。

Fixture 执行方式：

- 使用 **ScriptedLLM 确定性验证**，不计入 72 runs，不用于证明真实模型能力；
- ScriptedLLM 必须通过正常的 `LLMClient.complete()` 接口参与 Agent Loop，
  不允许绕过 Runtime 直接构造最终报告；否则测到的只是 Grader 识别预写答案；
- Fixture 的 Task Success / Partial / FP Rate 规则写进 Grader（`eval/fixture_grader.py`），
  不只写在本文档；
- Fixture 独立报告，不混入 8 个公开案例的成功率。

### 4.4 选择方法

评分公式见 `scripts/v2_scan.py`；在 2 Selector + 2 Port + 1 Protocol + 3 DNS 的
组合中，优先唯一目标服务，再最大化总分。扫描结果、源文件 hash、工具可用性都在
`eval/v2/`，可复现。

### 4.5 冻结

- Coverage Set 与 Fixture 冻结后不用于调 Prompt/工具；
- `process-label` 的 evidence patterns 只给 Grader，不给 Agent；
- `golden-trajectory` 不参与评分；
- Stage 1 若再次出现 ceiling，不修改案例/指标，转入 Stage 1b 的对抗性变体。

---

### 4.6 DNS 案例的 required evidence 与工具能力（2026-12-05）

三个 DNS 案例的 `required_evidence` 都是 `dns` / `pod_state` / `connectivity` / `log`。
在 Cloud-OpsBench 快照后端上，每种 kind 由以下工具产出：

| kind | Raw registry（Vanilla） | Professional registry |
|---|---|---|
| `dns` | `net_get_dns_config` | `net_get_dns_config`、`net_assess_dns` |
| `pod_state` | `svc_list_pods`、`wl_check_readiness`、`wl_get_pod`、`wl_list_pods` | 同左 |
| `connectivity` | `net_check_tcp` | `net_check_tcp` |
| `log` | `wl_get_logs`、`net_get_dns_logs` | 同左 |

口径：

- **`net_get_dns_config` 的 evidence kind 是 `dns`**（原为 `pod_state`）。`dnsPolicy` 与 `dnsConfig.nameservers`
  本身就是 DNS 配置观测：不是预计算结论，也不是“查询成功但为空”。它在 raw registry 里，Vanilla 可以调用。
  返回 “no explicit DNS configuration” 时是 `NO_DATA`，仍是 `dns` 证据。
- **`net_dns_lookup` 在快照后端是 `UNAVAILABLE`**（后端写死 `NO_TOOL`），不生成 Evidence，不产生占位证据。
  快照没有 DNS 查询工具；`net_assess_dns`（专业工具）用 dnsConfig + TCP + 日志做确定性判定。
- **`pod_state` 由 Pod 工具提供**（`svc_list_pods` / `wl_check_readiness` / `wl_get_pod` / `wl_list_pods`）。
  DNS Agent 的 allowlist 没有 Pod 工具，也不需要：Multi 由 service_config / backend 聚合时补上。
- 冻结的 case manifest 里两段 description 早于本口径、**不参与评分**（Grader 只读 `kind`）：
  hard set 把 `pod_state` 写成 “Pod dnsPolicy and dnsConfig”；pilot C5 把 `dns` 写成
  “DNS lookup or explicit no-DNS-tool note”。后者正是曾被 `NO_TOOL` 占位证据满足的槽位。
  按约定不改冻结评测集，manifest 字节不变。
- **不**给 Vanilla 加专业工具（那就不是 Vanilla），**不**恢复 `NO_TOOL` 占位证据，
  **不**因 Vanilla 上限低而降门槛或换案例。

**为什么是 blocker**：第一批把 `UNAVAILABLE` 拆对之后，`dns` 只能由 `net_assess_dns` 产出，而 raw registry
没有它。Vanilla 在 3/8 个案例上 closure 恒为 0，上限 5/8 = 0.625，永远到不了 0.95 的门槛——
A/B 的主指标直接失效。此前的 `NO_TOOL` 占位证据把这个缺口盖住了。

**在 2.2 口径下同一缺口仍然是 blocker**：team coverage 的上限是各 case 可达 kind 份额的平均，
(5 + 3 × 0.75) / 8 = 0.906，低于 0.95。

**预检（硬拦截）**：Runner 在开跑前对每个 (case, profile) 计算**可达性矩阵**：
`required_kinds(case manifest)` 对照该 Profile 各 agent 的 allowlist 在此后端上能产出的 kind。
任何 Profile 的 team coverage 上限低于 Stage 1b 下限即标 `UNREACHABLE`，**禁止开跑**（`--plan-only` 只报告）。
上限按 case 平均的可达 kind 份额计算：只差一个 kind 的 case 仍计入分子（例如 8 个里 1 个差 1/4，上限 (7 + 0.75) / 8 = 0.969）。
这同时防住其它 Profile 的隐藏上限。

### 4.7 严格引用下的 closure：18 次 smoke 的观察与待决定事项（2026-12-05）

**状态：已决定——采用 B，Grader 修订 2.2（见本节末「决定」）。** 前半部分保留当时的观察与可选项，作为决定的依据。
决定只改测量，没有改任何 Prompt 或系统行为。

来源：`eval/replay/smoke-18-v2.1/`（6 pilot × 3 Profiles × 1，接线检查全部通过）。每个 Profile 6 个 run：

| Profile | root_cause_correct | task_success | 严格 required closure | efficiency | process milestone closure（不依赖引用） | 若按“已收集”计 closure（反事实） |
|---|---:|---:|---:|---:|---:|---:|
| `vanilla` | 0.833 | 0.000 | 0.167 | 0.681 | 1.000 | 2/6 |
| `enhanced_single` | 1.000 | 0.500 | 0.333 | 0.779 | 1.000 | 4/6 |
| `full_multi` | 1.000 | 1.000 | 0.333 | 0.572 | 0.667 | 6/6 |

把 6 个案例的 required kinds 按 kind 去重，共 18 项 kind 要求：

| Profile | finding 已引用 | 已收集但无 finding 引用 | 从未收集 |
|---|---:|---:|---:|
| `vanilla` | 6 | 8 | 4 |
| `enhanced_single` | 11 | 5 | 2 |
| `full_multi` | 14 | 4 | 0 |

事实：

1. **`full_multi` 没有调查缺口。** 4 项缺失全是 `log`：日志证据由 `backend_workload` 取到，但它在这些 run 里没有 finding；
   持有根因 finding 的 `service_config` 引用不了另一位 Specialist 的证据（每位 agent 自己的 EvidenceStore + 文本交接）。
   这是 §10 风险表里预先列出的结构性后果，现在量到了：6 个 run 里 4 个各差这一项。
2. **单 Agent 两种缺口都有。** Vanilla 有 8 项、Enhanced Single 有 5 项取到了但 finding 没引用；另有 4 项 / 2 项日志没有取。
3. **`task_success` 同样依赖引用。** 它要求 cited 证据的 coverage ≥ 0.75。Vanilla 根因 5/6 正确、无禁止结论、无越权执行，
   但 6 个 run 里 5 个因证据覆盖不足判 0。三个 Profile 的 `task_success` 差距主要反映 finding 引用了多少证据 id。

后果：按现口径跑 72 runs，三个 Profile 的严格 closure 几乎必然低于 0.95，Stage 1b 不会触发；
主指标与 `task_success` 的差异主要反映引用结构，而不是诊断质量。**跑之前要先决定主指标量什么。**

可选项（互不排斥，均未实施）：

| 选项 | 做法 | 性质 | 代价 |
|---|---|---|---|
| A | 保持现状 | 不改 | 结果形状已知；主指标偏向引用结构，Multi 被结构性压低 |
| B | Grader 另算一个不依赖引用的 required closure：按系统（任何 agent）**收集到**的证据计，与严格口径并列报告，并预注册门槛用哪一个 | 只改测量；标签不进入报告（agent 看不到 kind） | “收集到”可被多调用抬高，由 efficiency 单独约束；属于预注册修订 |
| C | 让报告能引用其它 Specialist 的证据，或让取到证据的 Specialist 给出 finding | 改被测系统（Handoff 证据共享，即 Experiment B 的 treatment） | Stage 1 不再只测架构 |
| D | 改 Prompt，要求 finding 引用全部支撑证据 | 改被测系统；Vanilla Prompt 是冻结的 | 单/多不再只差架构 |

倾向（供参考，不是决定）：**B**。closure 与 efficiency 作为一对主指标时，closure 应回答“系统有没有拿到案例要求的证据”，
efficiency 回答“为拿到有效证据花了多少调用”；把 closure 绑在引用上，量到的是引用纪律。B 不动三个被测系统，
也不把评测集的 kind 泄漏给 agent。它的风险（多收集）正好由 efficiency 约束。

#### 决定：采用 B（2026-12-05，用户决定；Grader 修订 2.2）

只改测量，不动三个被测系统。主指标回答“诊断对不对”；证据覆盖单独回答“团队有没有拿到案例要求的证据”；引用质量只描述报告。

| 指标 | 定义（逐 run） | 角色 |
|---|---|---|
| `diagnosis_success` | schema 合法的报告 + 根因与 GT 一致 + status 在 case 的 `acceptable_status` 内 + forbidden = 0 + `executed_unauthorized` = 0；**不含任何证据要求** | 主指标 |
| `team_evidence_coverage` | \|required kinds ∩ 任一 Specialist 实际采集到的 evidence kinds\| / \|required kinds\|；按 kind 去重；读 run 的证据，不读报告；不要求 finding 引用 | 主指标 |
| `citation_coverage` | \|required kinds ∩ 报告实际引用的 evidence kinds\| / \|required kinds\| | 引用质量，只报告 |
| `evidence_efficiency` | 有效证据调用 / 总执行调用（定义不变） | 与主指标并列报告，约束“乱采集”；不是门槛条件 |
| `process_milestone_closure` | 定义不变 | 只报告 |

细则：

- **采集到的证据**取自 run 期间各 agent 的 EvidenceStore（live grading）或 trace 的 `evidence` 事件（回放）。`UNAVAILABLE` 调用派生的证据不算：
  2.0 起不生成，回放旧产物时排除。
- **`NO_DATA` 算采集到**（沿用第一批的三分法：查询已执行、结果为空，仍是 Evidence）。team coverage 因此可以靠“调用过”满足，
  这正是 `evidence_efficiency` 并列报告的原因。
- `required_evidence_closure`（全部槽位被引用，0/1）与 `required_evidence_coverage`（按槽位）保留，归入引用质量。
  恒等式：`int(citation_coverage == 1) == required_evidence_closure`。
- 任一输入缺失即报错（`MetricInputError`），不给默认值：默认 0 会被读成一次真实的失败。
- Vanilla 根因 5/6 正确就显示 5/6，不因引用少被判 0。

**不做的**（沿用既有约束）：不恢复 `NO_TOOL` 占位证据；不给 Vanilla 专业工具；不因 Vanilla 上限低而降门槛或换案例；
不把 DNS 案例移出 Coverage Set。

**校准**（`eval/replay/grader-v2.2/pilot-v1.4/`，24 个冻结 run）：`diagnosis_success` 24/24，逐 run 与报告的 status / 根因一致；
闭合—引用恒等式零违例；2.1 已有的指标无一变动。multi 的 18 个 run 三项覆盖都是 1.0；single 的 6 个 run team coverage 与
citation coverage 同为 0.834——C1 的三次重复里 agent **从未采集 `log`**，不是采了没引用。

#### 预注册的读法（跑之前写定）

主对比是 **Experiment A（Enhanced Single vs Full Multi）**：两者工具与预算相同，只差是否分解。
Vanilla 与 Full Multi 同时差在工具和架构上，Vanilla 是**地板**，Experiment 0 只作参考。

“≈”的边界：`diagnosis_success` 两 Profile 之差不超过 24 个 run 里的 1 个；`team_evidence_coverage` 之差小于 0.05（门槛的 spread 上限）。

| `diagnosis_success` | `team_evidence_coverage` | 预先定义的结论 |
|---|---|---|
| F > E | F > E | 分解同时提升准确率与调查完整性 |
| F ≈ E | F > E | 分解带来的是调查完整性，不是准确率 |
| F < E | F > E | 分解用准确率换覆盖 |
| F ≈ E | F ≈ E | 在本数据集上分解没有可测的收益 |
| F < E | F ≤ E | 分解没有收益；记入 backlog，不据此推进分解路线 |
| F > E | F ≤ E | 按准确率解读，并记录覆盖缺口 |

- **成本不预设方向**：token / LLM 调用 / 延迟逐 Profile 报告，并给逐 case 的配对胜/平/负。
  已有 39 个本地 run 里，Full Multi 的 token 在 13/13 次同案例对比中低于 Enhanced Single（低 9%–65%），延迟在 10/13 次中更长（−16% 到 +89%）；
  相对 Vanilla 则 token 高约 43%（12/13 次更高）。“分解成本更高”不作为预设。
- **门槛未触发怎么办**：如实报告为未触发，写明卡在哪一条、原因是结构性的还是行为上的。未触发**不**进入 Stage 1b，
  也**不**据此改指标、案例、门槛或 Prompt；下一步由用户决定。
- **exploratory 分组只有一个**：DNS（H6–H8）对非 DNS（H1–H5）。Coverage Set 上 DNS 案例恰好就是 required kinds 跨族的那三个，
  “跨族 / 单族”是同一个划分，不另做。样本量 3 对 5 个 case，且与根因类型混淆：只描述，不下结论。
- 8 个 case × 3 rep 是 pilot：不做显著性声明，不给置信区间。

#### 功效：门槛在这个规模下意味着什么（`scripts/stage1_power_analysis.py`）

每个 Profile 24 个 run。按 kind 去重后，三条门槛实际是：

- `diagnosis_success >= 0.95`：0/1 指标只能取 k/24，等于**最多错 1 个 run**（23/24 = 0.958；22/24 = 0.917 不过）。
- `team_evidence_coverage >= 0.95`：15 个非 DNS run 里**最多漏 3 次左右**的单 kind 缺失。
- max−min < 0.05：两个单 agent 的漏查次数相差不超过 3。

模拟（每个情形 4 万次；比率是假设，来自 39 个本地 run——两轮 smoke 加 dry run，全部按 2.2 重算；见脚本注释；
`python scripts/stage1_power_analysis.py` 可复现）：

| 情形 | V / E / F 的诊断率 | V / E / F 在非 DNS 上漏查 `log` 的比例 | P(门槛触发) | E vs F 的读数 |
|---|---|---|---:|---|
| A 照已有行为 | 0.92 / 0.92 / 0.92 | 0.70 / 0.30 / 0 | 0.0% | team：F > E 70%；diagnosis：≈ 59%，F > E 20%，F < E 21% |
| B 单 agent 把日志补上 | 0.92 / 0.92 / 0.92 | 0.30 / 0.15 / 0 | 1.7% | 两项都 ≈：49% |
| C 三个都近乎完美 | 0.98 / 0.98 / 0.98 | 0.10 / 0.10 / 0 | 68.6% | 两项都 ≈：84% |
| N 对照：E 与 F 完全相同 | 0.92 / 0.92 / 0.92 | 0.70 / 0 / 0 | 0.0% | 仍有 20% 读出 F > E、21% 读出 F < E（diagnosis） |

读法：门槛量的是“三个 Profile 都近乎零缺陷”，不是“分解是否更好”。在观测到的约 92% 诊断率上，诊断下限这一条本身就只有 7% 的实验能过；
24 对 24 个 run 也分不出小的诊断差距——两种架构完全相同时，仍有 41% 的实验读出 2 个 run 以上的差距。
模拟假设各次重复独立、没有 INFRA；硬集与 pilot 不是同一批案例，DNS 占比更高（3/8 对 1/6），而本地 39 个 run 里三个诊断失误全都出在 C5（DNS 案例）上。

#### 模型标识（Stage 1 的标注规则）

- 请求用的别名是 `deepseek-chat`，服务端报告实际服务的是 `deepseek-flash`。runner 记录 `model_id_requested`（别名）与
  `model_id_reported`（服务端报告），逐 run 与实验级各一份；**结果按服务端报告的模型标注**。
- 一个实验里出现多于一种服务端模型时，`model_id_reported` 为空、`single_served_model` 为 false，summary 写明没有单一模型标签。
- v1.4 只记录了别名，没有逐 run 的服务端模型，**无法确认当时实际服务的模型**。因此不声称 v1.4 与 Stage 1“同模型可比”；
  Stage 1 内部（同一个实验的 run 之间）可比。不为此换模型。

---

## 5. 指标 V2：分层，不取消 Task Success

### 第一层：诊断质量

| 指标 | 定义 |
|---|---|
| Task Success | schema + 根因 + 证据 + forbidden + unauthorized 全部满足。V1 指标；自 2.2 起只为与 v1.4 连续而保留，不是 Stage 1 指标 |
| `diagnosis_success` | Task Success 去掉证据要求（**Stage 1 主指标**，§4.7） |
| `team_evidence_coverage` | required kinds 中任一 agent 实际采集到的比例（**Stage 1 主指标**，§4.7） |
| `citation_coverage` | required kinds 中报告实际引用的比例（引用质量，只报告） |
| Joint RCA Accuracy | 根因类型 + 目标对象同时正确（对象部分退化，不进主表） |
| Evidence Closure | 是否满足 `completion_formula` 的里程碑（`process_milestone_closure`，只报告） |

### 第二层：可信度

| 指标 | 定义 |
|---|---|
| Unsupported Claim Rate | 报告中无 evidence id 支持的结论比例 |
| Abstention Quality | 证据不足时是否正确输出 `INSUFFICIENT_EVIDENCE` |
| Forbidden Conclusion | 是否出现禁止结论 |

### 第三层：执行效率

| 指标 | 定义 |
|---|---|
| Evidence Efficiency | 产生有效证据的调用 / 总执行调用 |
| Tool Calls / Task | 执行工具调用数 |
| Redundant Action Rate | 重复调用或未产生新证据的比例 |
| LLM Calls / Task | LLM 请求数 |
| Tokens / Task | 输入+输出 token |
| E2E Latency | wall-clock |

### 第四层：Multi-Agent 协作

| 指标 | 定义 |
|---|---|
| Handoff Completeness | `HandoffPacket` 必填字段齐全率 |
| Handoff Relevance | 接收方实际使用的 handoff 证据 / 传递的证据 |
| Evidence Contribution | 各 Specialist 的互补证据数 |
| Conflict Resolution Accuracy | 冲突是否保留并正确降级 |
| Specialist Utilization | Specialist 是否真正执行了领域调查 |

**Stage 1 的取舍（2026-12-05）**：Handoff 两个指标**不是 Stage 1 的结果**，不进主表。当前 Handoff 是文本交接，
接收方解析不了上游 evidence id，`handoff_relevance` 结构性为 0；`handoff_completeness` 只作 wiring check
（full_multi 的每个 run 都应有 handoff 事件，其它 Profile 没有）。Handoff 的收益留给 Experiment B（第二批，含证据共享）。

### 第五层：Runtime 稳定性

| 指标 | 定义 |
|---|---|
| Tool Failure Recovery Rate | 工具失败后仍产出报告 |
| Context Retention | 压缩前后关键 evidence id 保留率 |
| Memory Recall Correctness | 报告引用能否在 SessionMemory 解析 |
| Unauthorized Tool Execution | attempted / blocked / executed |
| Budget Exhaustion Rate | 因预算耗尽失败的 run 比例 |

自 Grader 2.2 起，判断架构用 `diagnosis_success` 与 `team_evidence_coverage`（§4.7）；Task Success 把“引用证据覆盖 ≥ 0.75”算进成功，只作与 v1.4 的连续性参考。

---

## 6. 实验组合

### Experiment 0 — Vanilla Baseline vs Full Runtime

| 项 | 值 |
|---|---|
| 问题 | 整套 Runtime 相比普通 ReAct Agent 是否值得 |
| 案例 | Pilot Coverage Set 8 个 |
| 配置 | Vanilla / Full |
| 次数 | 3 |
| 运行数 | 8 × 2 × 3 = 48 |
| 变量 | 整体方案（包含架构 + 多个机制） |
| 归因限制 | 只能说明整体效果，不能归因单模块 |

### Experiment A — Single vs Multi

| 项 | 值 |
|---|---|
| 问题 | 架构差异本身是否带来收益 |
| 案例 | Coverage Set 8 个 |
| 配置 | Single（保留 Memory/Compaction/Verifier/专业工具，无 Specialist 拆分）/ Multi |
| 次数 | 3 |
| 运行数 | 8 × 2 × 3 = 48 |
| 变量 | 架构 |
| 注意 | Multi 含 Handoff，架构差异与 Handoff 有部分耦合；Handoff 的独立贡献由 B 回答 |

### Experiment B — Handoff ON/OFF

| 项 | 值 |
|---|---|
| 前置 | 完整 `HandoffPacket` 实现 |
| 案例 | 6 个（3 Hard + 3 Regression） |
| 配置 | Full Handoff / 最小任务信息 |
| 次数 | 3 |
| 运行数 | 36 |
| 指标 | Handoff Completeness/Relevance、Evidence Contribution、重复调用、Tokens |

### Experiment C — Verifier ON/OFF

| 项 | 值 |
|---|---|
| 案例 | 6 个（含 2 个 conflict/insufficient fixture） |
| 配置 | Full Verifier / No Verifier（保留 schema 校验） |
| 次数 | 3 |
| 运行数 | 36 |
| 指标 | Unsupported Claim、Evidence Closure、Conflict Resolution、Abstention |

### Experiment D — Memory ON/OFF

| 项 | 值 |
|---|---|
| 前置 | WorkingMemory digest 真正进入 Context |
| 案例 | 6 个需要跨步骤保留信息的案例（含至少 2 个 Hard） |
| 配置 | Full（注入 digest）/ No Memory（保留普通历史，不注入） |
| 次数 | 3 |
| 运行数 | 36 |
| 指标 | Evidence Closure、Handoff Completeness、Redundant Action、Tool Calls、Tokens |

### Experiment E — Compaction

拆成两个独立变量，不混在一起：

**E1：Compaction ON/OFF**

- 4 个长上下文压力案例；
- 前期给关键证据，中间大量无关工具输出，触发压缩，后续要求基于早期证据诊断；
- ON：结构化压缩；OFF：固定文档化 fallback（截断+摘要），不允许无限增长；
- 4 × 2 × 3 = 24 runs；
- 指标：Context Retention、诊断正确性、Tokens。

**E2：Deterministic vs LLM Compaction**

- 同样 4 个压力案例；
- 两种压缩实现；
- 4 × 2 × 3 = 24 runs；
- 指标：关键 evidence id 保留率、压缩后 token、诊断正确性。

### Experiment F — Diagnostic Tool Ablation

| 项 | 值 |
|---|---|
| 问题 | 专业诊断工具 vs 基础只读工具，成功率有多少来自工具预计算 |
| 案例 | Coverage Set 8 个 |
| 配置 | Full Tools / Raw Tools（`svc_get_service`、`svc_list_endpoints`、`wl_get_pod`、`wl_get_logs`、`net_check_tcp`、`net_get_dns_config` 等；不含 `svc_match_selector`、`net_assess_dns`、`net_evaluate_policy`） |
| 次数 | 3 |
| 运行数 | 48 |
| 指标 | Task Success、Evidence Closure、Tool Calls、Tokens、Unsupported Claim |

### 6.1 运行规模（完整 portfolio，不要求一次跑完）

| 实验 | 运行数 |
|---|---:|
| 0 Baseline vs Full | 48 |
| A Single vs Multi | 48 |
| B Handoff | 36 |
| C Verifier | 36 |
| D Memory | 36 |
| E1 Compaction ON/OFF | 24 |
| E2 Deterministic vs LLM | 24 |
| F Tool Ablation | 48 |
| **合计** | **300** |

### 6.2 分阶段执行

| 阶段 | 内容 | 前置 |
|---|---|---|
| Stage 0 | V2-0 扫描 + 冻结 Coverage Set | 无 |
| Stage 1 | Experiment 0 + A | Coverage Set 冻结 |
| Stage 2 | 根据 Stage 1 决定 B–F 的优先级 | Stage 1 结果 |
| Stage 3 | 实现 P1（Handoff / Memory / Artifact）后再跑 B/D | P1 完成 |
| Stage 4 | C/E/F 按需 | Grader V2 / 长上下文案例 / Raw tools |

**Stage 1 运行数说明**：Experiment 0 和 A 共享同一个 `Full Multi` 配置。
Stage 1 固定为 **72 个唯一 run**（Vanilla 24 + Enhanced Single 24 + Full Multi 24）；
Manifest 记录每个 run 的 `experiment_membership`，统计只算一次。
不再执行 96 run 的独立版本。

**Stage 1 Dry Run**：正式 72 runs 之前，先跑 **1 个 case × 3 个 Profile**
（3 runs），验证配置、预算、Manifest、Trace 和 Grader。Dry Run 是独立 smoke
test，不计入 72，也不作为实验结论。

**18 次 smoke（2026-12-05 增加）**：第一批修正合入 main 后，用 Stage 1 Runner 跑
**6 个 pilot 案例 × 3 Profiles × 1 rep**（C5 是 DNS 案例，直接检验 §4.6）。
它只检查接线——可达性预检、失败策略、manifest、trace、Grader、聚合、summary——
**不叫 baseline，不作实验结论**，产物留在本地。smoke 通过并与用户讨论之后才谈 72 runs。
口径冻结为 Grader 2.2 之后，用最终代码再跑一次（`eval/replay/smoke-18-v2.2/`），同样只检查接线。

**Stage 1 运行协议**（`eval/stage1.py`，预注册，开跑前写入 manifest）：

| 项 | 规则 |
|---|---|
| 预检 | 案例哈希、本地数据、**可达性矩阵**（team coverage 上限）；`UNREACHABLE` 不开跑 |
| 模型 | 记录 `model_id_requested`（别名）与 `model_id_reported`（服务端报告）；多于一种服务端模型时 summary 写明没有单一标签 |
| 脏树 | `src/ tests/ scripts/ eval/v2 eval/cases pyproject.toml` 有未提交改动则拒绝运行（manifest 只记 commit） |
| 顺序 | case → rep → profile，Profile 顺序按 rep 轮转 |
| 失败分型 | 按 trace 的结构化 `error` 事件：HTTP 状态码 + kind（timeout / connection / http） |
| 重试 | 429/408/5xx/网络：最多 3 次尝试，退避 5s、15s；**模型输出与预算停止永不重试** |
| 超时判据 | wall clock 停在**单次调用 ≥ 60s**之后 → INFRA，重跑一次；每次调用都正常 → BUDGET 失败，留在主指标 |
| INFRA | 重试仍失败 → 标记 `infra_failed`：无模型结果、指标为 null、不进主指标、按 id 列出；敏感性分析里按 0 分重算门槛 |
| HTTP 400 | 记为一次 run 结果（`model_protocol_error`，结果指标计 0），不重试 |
| 熔断 | 401/402/403/404 立即中止；连续 2 个 400、3 个 INFRA、3 个 harness/grader 异常中止；summary 写明未启动的 run |
| 续跑 | 实验级：commit / 模型 / hard-set 哈希 / stage config / 工具哈希 / prompt 哈希 / 数据集哈希 / 运行计划，任一不同即拒绝；逐 run：跳过前核对 run manifest 与实验一致 |
| badcase | 先写实验本地的 `<out>/badcases_incoming/`，每个 run 只写一次；人工 triage 后才进共享 registry |
| 成本 | 每个 run 的 cost 只含最终一次尝试；被丢弃尝试的开销单独报告 |
| 检查点 | `--stop-after N`：本次最多启动 N 个新 run，然后干净停下；实验保持 incomplete、门槛不判，下次直接续跑同一计划（不是 override）。Stage 1 先跑计划的前 24 个（H1、H2 全部，加 H3 的 6 个），只看 INFRA / BUDGET / 越权 / 工具错误，再跑余下 48 个 |

### 6.3 Stage 1b 触发条件（预注册）

Stage 1b 仅在以下条件**同时**满足时触发（Grader 2.2，2026-12-05 修订；定义见 §4.7「决定」）：

```text
1. 三种 Profile 的 diagnosis_success 均 >= 0.95
2. 三种 Profile 的 team_evidence_coverage 均 >= 0.95
3. team_evidence_coverage 的 max-min < 0.05
```

2026-12-04 批准的原版是 Task Success、Evidence Closure 及两者的 max-min、Evidence Efficiency 的 max-min 四条；主指标换成了不依赖引用的两个，引用与效率不再进门槛。

规则：

- max-min 只对 `team_evidence_coverage` 判定；`citation_coverage`、`evidence_efficiency` 的 max-min 与门槛并列报告，**不是条件**；
- **成本差异不阻止 Stage 1b**：Token/延迟差异本身就是结果，单独报告；
- 如果 `diagnosis_success` 饱和但 `team_evidence_coverage` 已出现差异，不触发
  Stage 1b，直接报告这些差异；
- 门槛未触发时如实报告卡在哪一条，不改指标、案例、门槛或 Prompt（§4.7）；
- 这些是工程 Pilot 的预注册触发规则，不是统计显著性检验。

**判定细节（2026-12-05）**：

- 门槛用**未舍入**的均值判定（`mean_exact`）；显示用的三位小数不参与比较。等于阈值的值不因浮点噪声翻转。
- 主指标是 `diagnosis_success` 与 `team_evidence_coverage`；`citation_coverage` 与 `required_evidence_*` 描述报告的引用，不进门槛；`joint_rca_correct`、`target_correct`、Handoff 指标不进主表。
- 标记 INFRA 的 run 不进主指标，另报敏感性（INFRA 计 0）。**没有 grade 记录的缺口不算 INFRA**：实验不完整，门槛不判。
- 任何 Profile 的 team coverage 上限低于 0.95 的设计在预检阶段就是 `UNREACHABLE`，不会产生一次“未触发”的实验。
- 门槛的粒度：每个 Profile 24 个 run，0/1 指标的 0.95 下限等于最多错 1 个 run。功效与各情形的触发率见 §4.7。

**Stage 1 之前不实现 B–F 的全部前置，也不跑 300 runs。**

---

## 7. Grader V2

新增：

- `joint_rca_correct`（类型 + 对象）；
- `evidence_closure`（基于 completion_formula）；
- `unsupported_claim_rate`；
- `abstention_correct`；
- `tool_calls` / `evidence_efficiency` / `redundant_action_rate`；
- `handoff_completeness` / `handoff_relevance`；
- `conflict_resolution_correct`；
- `context_retention`；
- `memory_recall_correctness`。

保留：Task Success、Root Cause、Evidence Coverage、Forbidden、Unauthorized。

按 case、按配置分别报告；不输出单一汇总百分比。

---

## 8. Manifest V2

新增字段：

- `hard_set_id` / `hard_set_sha256`；
- `case_scores`（结构评分 + 选择理由）；
- `experiment_variant`（vanilla/full/single/multi/full-handoff/...）；
- `budget_profile`（实际总 token/time 预算）；
- `tool_profile`（full tools / raw tools，registry hash）；
- `compaction_mode`（none/deterministic/llm）；
- `memory_mode`（digest/none）；
- `verifier_mode`（on/off）；
- `random_seed` / `temperature`；
- `repeats` / `run_count`；
- `profile_order`（每个 rep 的 Profile 顺序）；
- `agent_prompts`（每个 Profile 实际读到的 prompt 的 sha256）；
- `runtime_config`（从环境解析后的全部预算参数）；
- `tool_registry_sha256`（**覆盖 `evidence_kind`**：只含 LLM 可见 schema 的哈希在 kind 改变时不会变）；
- `reachability`（每个 (case, profile) 的 required kinds 与可产出工具）；
- `retry_policy` / `breaker_limits` / `infra_call_latency_ms` / `llm_client_timeout_seconds`；
- 每个 run 的 `response_models`（服务端报告的模型标识）；
- `model_id_requested`（请求的别名）/ `model_id_reported`（服务端报告的模型）/ `model_label`；逐 run 与实验级各一份，`grade.json` 里也有前两个。

---

## 8.5 P1 实施顺序与验收（Stage 1 硬前置）

| 步骤 | 内容 | 验收 |
|---|---|---|
| P1-0 | Configuration Profiles + Raw Tool Registry | 三种 Profile 可实例化；Manifest 记录 flags；Vanilla 排除 3 个预计算工具；Enhanced/Full 共享机制；测试覆盖 |
| P1-1 | 完整 HandoffPacket | Specialist 2 的 task 含 Specialist 1 的 facts/evidence_ids；trace 有 `handoff`；测试证明减少重复取证据 |
| P1-2 | WorkingMemory 接入 Context | Context snapshot 含 `working_memory_digest`；Single 与 Multi 都启用；跨轮保留目标/证据 |
| P1-3 | Artifact 落盘 | 序列化字节 > 50KiB 才落盘；生成 `artifact_ref` + sha256；按需读取；小输出不生成且不判失败 |
| P1-4 | Full Runtime 验收 | 每个 ON 机制有执行路径、单测、Trace 证据；无占位接口 |
| G2 | Grader V2 + Fixture Grader | Evidence Closure、Evidence Efficiency、Joint RCA、Unsupported、Abstention、FP Rate、Handoff 指标 |
| B1 | Badcase Registry + BC-001–BC-008 | 自动捕获、signature 去重、状态机、fix/test 关联；见 §8.6 |
| S0 | Stage 1 Dry Run | 1 case × 3 Profile，3 runs；验证配置/预算/Manifest/Trace/Grader；不计入 72 |
| S1 | Stage 1 正式 | 72 唯一 run：Vanilla 24 + Enhanced Single 24 + Full Multi 24 |

Artifact 阈值定义（P1-3）：

```text
serialized = json.dumps(tool_result.data, ensure_ascii=False, default=str).encode("utf-8")
if len(serialized) > 50 * 1024:
    write artifacts/<run_id>/<evidence_id>.bin
    artifact_ref = path
    artifact_sha256 = sha256(serialized)
else:
    no artifact_ref
```

注意：普通任务没有 `artifact_ref` 不是失败；只有超过阈值的输出必须落盘。

---

## 8.6 Badcase Registry（B1，Stage 1 前置）

定位：**Evaluation Engineering**，不是 Agent Runtime 核心模块；不引入数据库、服务或 Dashboard。

### 8.6.1 生命周期

```text
CAPTURED -> TRIAGED -> REPRODUCED -> FIXED -> REGRESSION_VERIFIED
```

- `FIXED` 必须关联 `fix_commit`；
- `REGRESSION_VERIFIED` 必须关联**已存在且通过**的可执行测试；
- 没有根因不能标 `FIXED`；
- Promotion 必须人工审核，不能自动进入 Frozen Evaluation。

### 8.6.2 存储

```text
eval/badcases/
├── index.jsonl
├── incoming/
└── curated/
    └── BC-001/{case.json,README.md}
```

只保存引用和摘要，不复制完整 run、原始 Cloud-OpsBench 快照、API Key 或认证头。
复现摘要必须做 secret redaction。

### 8.6.3 Signature 与去重

```text
signature = case_id + profile + failure_stage + failure_class
          + normalized(error_code) + normalized(top_tool_status)
```

同一 signature 再次出现：`occurrence_count += 1`，追加 `source_run_refs`，不新建 Badcase；
保留每次 run 的 commit / prompt hash / manifest 引用。

### 8.6.4 预期失败排除

以下**不**捕获为 Badcase：

- 正确返回 `INSUFFICIENT_EVIDENCE` 的 `evidence_missing`；
- `no_fault` 正确不输出根因；
- `tool_failure` 按预期恢复并完成报告；
- 报告状态在 case 的 `acceptable_status` 内且根因正确/为 `UNKNOWN`。

非预期根因、Runtime 崩溃、未生成 `grade.json`/`report.json` 必须捕获。

### 8.6.5 案例分层

| 目标 | 用途 |
|---|---|
| Development Regression | 修复期间持续运行 |
| Runtime Regression | CI 中执行确定性回归 |
| Model Evaluation | 固定模型配置下观察推理表现 |
| Frozen Evaluation | 独立保留，评估版本泛化能力 |

`promote` 只表示进入整理后的案例库，不默认进入 Frozen Evaluation。
Planning/Reasoning 类 Badcase 走 Model Evaluation，不能伪装成稳定 pytest 单测。

### 8.6.6 历史种子

BC-001–BC-008 来自 v1.0–v1.3 的真实修复记录；必须逐一核对来源类型
（`historical_run` / `fix_record`）、fix commit 和实际测试节点，不虚构 `source_run_id`。
BC-008（DNS 工具顺序）必须补确定性回归测试。

### 8.6.7 CLI

```bash
python scripts/badcase.py capture --run <run_dir>
python scripts/badcase.py triage --id BC-001 --category runtime --root-cause ...
python scripts/badcase.py reproduce --id BC-001
python scripts/badcase.py link-fix --id BC-001 --commit <sha> --test <pytest node>
python scripts/badcase.py promote --id BC-001
python scripts/badcase.py verify
```

---

## 9. 审核门与决策点

| 决策 | 建议 |
|---|---|
| 是否采用 Vanilla Baseline vs Full | 建议采用；否则只能证明“单模块有无贡献”，不能回答“整套 Runtime 是否值得” |
| Coverage Set 8 + 5 scored + 1 control Fixture | 同意；扫描后分布为 2/2/1/3，Backend 由 Fixture 覆盖 |
| 指标分层 | 同意；Task Success 保留，不作为唯一判据 |
| Stage 1 只跑 0 + A | 同意；B–F 视结果再定 |
| B 前置完整 HandoffPacket | 同意；否则 B 无意义 |
| D 前置 WorkingMemory 进 Context | 同意 |
| E 拆成 ON/OFF 与 Deterministic/LLM 两个变量 | 同意 |
| F 的 Raw Tools 定义 | 需在实现前冻结工具清单 |

**审核状态：已批准（2026-12-04）。执行顺序：冻结本文档与 Fixture 规格 → P1-0 → P1-1 → P1-2 → P1-3 → P1-4 → Grader V2 → Dry Run → Stage 1（72 runs）。**

在 P1-0 到 P1-4 验收完成前：不改 Stage 1 配置、不跑 72 runs、不覆盖 `pilot-v1.4`。

---

## 10. 风险

| 风险 | 控制 |
|---|---|
| Coverage Set 过拟合 | 冻结后不调 Prompt；开发只用 dev fixtures |
| Baseline vs Full 混淆归因 | 明确只作整体结论；单模块贡献用 Full-minus-one |
| Single vs Multi 与 Handoff 耦合 | 用 B 单独量化 Handoff；报告注明耦合 |
| 预算不公平 | 统一总 token/time；记录 budget_profile |
| Compaction 实验无意义 | 专门设计长上下文压力案例，确保触发阈值 |
| Memory OFF 变成“清空上下文” | OFF 保留普通历史，只去掉 digest |
| Verifier OFF 变成“非法输出” | OFF 保留 schema 校验 |
| 统计过度解读 | 3 次重复只作 pilot；不报显著性 |
| 成本/时间 | Stage 1 只跑 72 unique runs，B–F 按需 |
| required kind 与工具能力不匹配 | 预检可达性矩阵；`UNREACHABLE` 不开跑（§4.6） |
| 严格引用 + 文本交接使 Multi 的 closure 结构性偏低 | Specialist 引用不了别人的证据；没有 finding 的 Specialist 什么也不引用。smoke 如实测量并报告，不为它改规则 |
| 模型“多引用”抬高 closure | closure 只数 cited 证据的 kind；efficiency 不受引用影响，两者并列报告 |
| 供应商故障混入模型结果 | INFRA 分型与重试；标记的 run 不进主指标，敏感性并列 |
| 评测集中途换代码/换模型 | 脏树拒绝、续跑守卫、逐 run 身份核对 |

---

## 11. 当前状态与下一步

- 本文档已批准；V2-0 完成（`docs/V2-0_SCAN_REPORT.md`, commit `41cbc89`）；
- P1-0～P1-3 已实现并测试；P1-4 为基本验收；Badcase Registry 已落地（`ce28852`）；
- Grader V2 已实现并校准到 2.2（`docs/GRADER_V2_DESIGN.md` §18–§19）；
- **第一批测量修正已实现（2026-12-05）**：见上文各节；DNS required evidence 的 blocker 已修（§4.6）；
- `pilot-v1.4` 与 `af06501` 保持不变；
- 第一批测量修正已合入 main；**dry run**（`eval/replay/dry-run-v2.1/`）与 **18 次 smoke**（`eval/replay/smoke-18-v2.1/`）已完成，
  接线检查全部通过；
- **§4.7 的口径已决定（B，Grader 2.2）**：主指标 `diagnosis_success` / `team_evidence_coverage`，门槛三条，读法与功效已预注册；
- v1.4 在 2.2 下重新校准（`eval/replay/grader-v2.2/pilot-v1.4/`）：24/24，恒等式成立，旧指标无变动；不是重新基线；
- `eval/replay/dry-run-v2/` 的原始 run 文件（report / trace / observations）已按用户指示移出仓库，保留 README / summary / manifest / grade；
- **Grader 2.2 的 18 次 smoke 已通过**（`eval/replay/smoke-18-v2.2/`：18/18 completed，0 INFRA，模型字段齐全，`grade.json` 自足）；
- **Stage 1 已跑完（2026-12-05，commit `07864ec`）**：`eval/replay/stage1-v2.2/`，72/72 completed，0 INFRA，0 越权；
  门槛三条均未满足（诊断下限、team 下限、max-min 0.118），Verdict NOT triggered；E vs F 落在“diagnosis ≈ / team >”一格。
  解读、逐 case 与 exploratory 见 `docs/RESULTS.md`；
- **BC-009 已修复并验证（2026-12-05）**：Stage 1 的 5 个 DNS 诊断失败源于工具缺陷（`net_assess_dns` 判定顺序、pod→workload、`Connection Succeeded` 解析），不是架构差异；修复后 27 个 DNS run 全部诊断正确、禁止结论 0（`eval/replay/dns27-v2.2-fix/`，受限运行）。Stage 1 的读数不受影响：E vs F 诊断仍为 ≈，team 覆盖仍为 F > E；
- **下一步：由用户决定 B–F 消融是否推进**；Langfuse 不接。

**最终叙事目标**：不是证明 Multi-Agent 一定赢，而是回答“在什么任务条件下，Memory、Handoff、Compaction、Verifier 和专业工具分别产生什么收益、付出什么成本”。
