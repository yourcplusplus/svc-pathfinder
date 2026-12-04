# SvcPathfinder — 复用 / 重写 / 新增矩阵

> 输入：`docs/SOURCE_AUDIT.md`（KubeIntellect v2 `ca26ab7`、HolmesGPT `b213f87`、DSH `841f76d`、Pi `203feef`、K8sGPT `97faaf4`、Cloud-OpsBench `a38ef39`）。
> 原则：**概念可借鉴，代码不整体移植**；OpsLens 无 LICENSE，不复用任何代码或结构；HolmesGPT 不复制 `tool_calling_llm.py`。
> 图例：**R** = 复用（保留代码，少量修改）｜**A** = 适配（保留思路/接口，重写实现）｜**W** = 重写（同职责、不同实现）｜**N** = 新增｜**D** = 删除

## 1. 仓库级决策

| 资产 | 决策 | 目标位置 | 说明 |
|---|---|---|---|
| KubeIntellect 根 `LICENSE`（MIT） | **R** | `LICENSE` | 必须保留原始版权行 |
| KubeIntellect v2 源码 | **A/W** | `src/svc_pathfinder/**` | 只保留工作流形状、schema 思路、测试风格 |
| KubeIntellect 平台层（FastAPI/SSE/Postgres/CLI） | **D** | — | 不做 AIOps 平台 |
| KubeIntellect playbooks（18 个 Pod/调度/存储故障） | **D** | — | 超出 Service Connectivity 范围 |
| KubeIntellect tools（kubectl/helm/prometheus/loki） | **D** | — | 改为只读 Diagnostic Tool Adapter |
| HolmesGPT `tool_calling_llm.py` | **D（不移植）** | — | 只提取 Loop/Compaction/Guard 机制 |
| HolmesGPT compaction / limiter / safeguards | **A** | `runtime/context.py`、`runtime/guardrails.py` | 独立实现，保留语义 |
| DSH Tool Pipeline / Scope 语义 | **A** | `runtime/guardrails.py`、`tools/registry.py` | 不引入 Cordis |
| Pi 小 Loop / 截断落盘 / JSONL session | **A** | `runtime/loop.py`、`runtime/memory.py`、`tools/contracts.py` | 补 max_steps |
| K8sGPT `Result` 事实 schema | **A** | `runtime/schema.py` | 不复制 Go 代码 |
| OpsLens | **不使用** | — | 无 LICENSE，只读研究 |
| Cloud-OpsBench 数据 | **A（外部只读）** | `tools/backends/cloudopsbench.py`、`eval/cases/*.json` | 原始数据不入库 |
| OCR-QE | **不使用** | — | 独立项目，不复制 Replay/Fake/Harness |

## 2. 组件级矩阵

### 2.1 编排与 Agent

| 组件 | 来源 | 决策 | 目标文件 | 具体动作 | 验证 |
|---|---|---|---|---|---|
| Coordinator → Specialists → Synthesis 拓扑 | KubeIntellect `workflow.py` | **A** | `orchestrator/coordinator.py` | 保留“先分诊、再路由、再汇总”的形状；去掉 LangGraph `Send`，改成显式 `RouteDecision` + 顺序/并行调用 | `test_coordinator_routing.py` |
| 字符串哨兵路由（`RCA_REQUIRED` / `TARGETED:`） | KubeIntellect `coordinator.py` | **W** | `runtime/schema.py` `RouteDecision` | 改为 Pydantic：`route ∈ {direct, specialists, targeted}`、`specialists[]`、`reason`、`plan[]` | schema 单测 + 非法 route 拒绝 |
| Coordinator system prompt（巨型拼接） | KubeIntellect `coordinator.py` | **W** | `orchestrator/coordinator.py` | 拆成 `ContextProfile` 分层；system 只放角色/边界/schema，证据放 evidence block | prompt hash 快照测试 |
| Subagent `create_react_agent` | KubeIntellect `subagent.py` | **W** | `specialists/*.py` + `runtime/loop.py` | 三个 Specialist 共用同一个 `AgentLoop`；禁止每个 Agent 一套循环 | `test_loop_shared_by_all_specialists` |
| `AgentFinding` | KubeIntellect `state.py` | **A** | `runtime/schema.py` `Finding` | 保留 `hypothesis/confidence/signals`；`evidence: list[str]` → `evidence_ids: list[str]` + `Evidence` 对象 | `test_finding_requires_evidence_ids` |
| `RCAResult` | KubeIntellect `state.py` | **A** | `orchestrator/report.py` `DiagnosisReport` | 增加 `status`（三态）、`unresolved_questions`、`provenance` | `test_report_schema.py` |
| fan-out / fan-in 并发 | KubeIntellect `workflow.py` | **A** | `orchestrator/coordinator.py` | `asyncio.gather` + 每个 Specialist 独立 context/budget；一个失败不拖垮全部 | `test_partial_failure_report.py` |
| targeted investigator（单 Pod 三连读） | KubeIntellect `workflow.py` | **D** | — | 本项目由 Backend/DNS Specialist 覆盖，不需要特殊分支 | — |
| Reflexion / 长期学习 | KubeIntellect `coordinator.py` | **D** | — | 不在首期；Memory 只做只读 Knowledge | — |

### 2.2 Runtime Loop / Context / Memory / Guardrails

| 组件 | 来源 | 决策 | 目标文件 | 具体动作 | 验证 |
|---|---|---|---|---|---|
| 显式 Agent Loop | HolmesGPT `while i < max_steps` + Pi `runLoop` | **A/N** | `runtime/loop.py` | 单一 `AgentLoop.run()`：assemble → LLM → parse → guard → execute → observe → update → continue/compact/finish | `test_loop_*.py`（终止、工具错误、超时、max_steps） |
| 最后一轮禁用工具 | HolmesGPT `tools=None if i == max_steps` | **A** | `runtime/loop.py` | 最后一轮 `tool_choice=none`，强制输出报告 | `test_last_step_forces_report` |
| max_steps / max tool calls | HolmesGPT | **A** | `runtime/guardrails.py` `RunBudget` | 独立预算：LLM calls / tool calls / tokens / wall-clock；超限返回 `BudgetExhausted` | `test_budget_exhausted` |
| Context Limiter（token 阈值） | HolmesGPT `input_context_window_limiter.py` | **A** | `runtime/context.py` `TokenBudget` | 统计 messages+tools；`tokens + max_output > window * pct` 触发压缩 | `test_compaction_trigger_threshold` |
| Compaction（摘要替换一段历史） | HolmesGPT `compaction.py` + DSH `CompactionEngine` | **A/W** | `runtime/context.py` `Compactor` | 保留 system + 最后 user；摘要保留目标/事实/证据 id/未决/预算；压缩前后计数；失败 fallback | `test_compaction_retention`（关键证据 id 不丢） |
| 工具输出裁剪 | KubeIntellect 2,000 字符 + Pi head/tail/50KB | **W** | `runtime/context.py` `truncate_tool_output` | 表格保留 header + 关键行 + 尾部；日志 head+tail+关键词；完整输出落盘 `artifacts/` | `test_truncate_keeps_tail_error` |
| Working Memory | KubeIntellect `memory_loader` | **W** | `runtime/memory.py` `WorkingMemory` | 目标、假设、证据 id、待办、预算；每轮更新，可序列化 | `test_working_memory_roundtrip` |
| Session / Episodic Memory | DSH 事件日志 + Pi JSONL | **N** | `runtime/memory.py` `SessionMemory` | append-only `TraceEvent`（seq、type、agent、payload）；派生视图；可 resume | `test_session_append_only` |
| Knowledge Memory（ReflectRAG） | handoff §6 | **N** | `runtime/memory.py` `KnowledgeMemory` + `knowledge/reflectrag_client.py` | 只读 HTTP；citation/provenance；不可用时降级 | `test_knowledge_unavailable_degrades` |
| Memory 写入/过期/冲突策略 | — | **N** | `runtime/memory.py` | 首期只写 session；Knowledge 只读；冲突保留双源并标 trust | `test_memory_conflict_keeps_both` |
| Capability Registry | DSH `ToolRegistry` + KubeIntellect HITL | **N** | `runtime/guardrails.py` `CapabilityRegistry` | agent → allowed tool names + namespace scope + schema | `test_capability_registry` |
| per-Agent Tool Allowlist | DSH `ToolRestriction{allow,deny}` | **N** | `runtime/guardrails.py` `ToolGuard.check()` | 执行前强制校验；不是 prompt 建议；拒绝要记录 `attempted/blocked` | `test_unauthorized_tool_blocked` |
| 重复工具调用保护 | HolmesGPT `safeguards.py` | **A** | `runtime/guardrails.py` `RepeatedCallGuard` | 同 agent + tool + args 完全一致 → 拒绝并提示换参数 | `test_repeated_call_blocked` |
| Timeout / Retry | KubeIntellect `KUBECTL_TIMEOUT_SECONDS` + Pi tool-local | **N** | `runtime/guardrails.py` `ToolExecutor` | per-tool timeout；可重试错误有限重试；超时返回结构化 error | `test_tool_timeout_returns_error` |
| 输出 schema 校验 | HolmesGPT `StructuredToolResult` | **N** | `tools/contracts.py` + `runtime/schema.py` | 每个工具声明 `output_schema`；校验失败不进入证据 | `test_invalid_tool_output_rejected` |
| 不可信内容隔离 | handoff §6 | **N** | `runtime/context.py` `UntrustedBlock` | 日志/RAG 内容用边界标记 + `trust_level=untrusted`，不得当指令 | `test_untrusted_log_not_instruction` |

### 2.3 工具与数据适配

| 组件 | 来源 | 决策 | 目标文件 | 具体动作 | 验证 |
|---|---|---|---|---|---|
| Diagnostic Tool 接口 | handoff §9.5 C | **N** | `tools/contracts.py` | `DiagnosticTool`（name、args schema、output schema、read_only、timeout）；`ToolResult(source, timestamp, resource, trust_level, data, error, artifacts)` | `test_tool_contract` |
| Fixture Backend | handoff §9.5 C | **N** | `tools/backends/fixture.py` | 从 `fixtures/<case>/` 读 JSON/YAML；确定性 | `test_fixture_backend` |
| Cloud-OpsBench Snapshot Adapter | Cloud-OpsBench `tool_cache.json` / `k8s_states.json` | **N** | `tools/backends/cloudopsbench.py` | `Tool:{args}` → 输出；args 规范化（别名列表、默认值）；miss 显式记录；`k8s_states` fallback | `test_adapter_key_normalization`、`test_adapter_miss` |
| Service 工具 | K8sGPT `service.go` 检查项 | **N** | `tools/service.py` | `get_service`、`list_endpoints`、`list_pods_by_selector`、`get_app_yaml`、`get_service_dependencies` | `test_service_selector_match` |
| Backend Workload 工具 | K8sGPT `pod.go` + KubeIntellect context_fetcher | **N** | `tools/workload.py` | `get_pod`、`list_pods`、`get_events`、`get_logs`、`get_readiness` | `test_workload_ready_state` |
| DNS & Network 工具 | handoff §5 + K8sGPT netpol | **N** | `tools/network.py` | `dns_lookup`、`check_tcp_connectivity`、`get_network_policies`、`get_service_dependencies` | `test_dns_nxdomain`、`test_netpol_deny` |
| kubectl 错误解释 | KubeIntellect `kubectl_errors.py` | **D** | — | 本项目不执行 shell；错误由 adapter 结构化返回 | — |
| K8s API Adapter（真实集群） | handoff §9.5 C | **N（后置）** | `tools/backends/kubernetes.py` | 可选；首期不实现；Kind 只做两个对象验证 | `test_kubernetes_adapter_optional_skip` |

### 2.4 诊断与报告

| 组件 | 来源 | 决策 | 目标文件 | 具体动作 | 验证 |
|---|---|---|---|---|---|
| Evidence 模型 | KubeIntellect `evidence: list[str]` + K8sGPT `Result` | **N** | `runtime/schema.py` `Evidence` | `id/kind/source/resource/timestamp/trust_level/summary/artifact_ref/supports/contradicts` | `test_evidence_requires_source_and_resource` |
| Evidence Aggregation | KubeIntellect `_synthesize` | **W** | `orchestrator/coordinator.py` | 只汇总 `Finding` + `Evidence`；去重；冲突保留；不把假设写成事实 | `test_conflicting_evidence_preserved` |
| Evidence Verifier | handoff §5 | **N** | `orchestrator/verifier.py` | 确定性检查：必需证据、根因支持、冲突、假设/事实、部分失败 | `test_verifier_insufficient_evidence` |
| Diagnosis Report Schema | handoff §9.5 D | **N** | `orchestrator/report.py` | 三态 + 字段（见 `EVALUATION_PLAN.md`）；JSON 可直接落盘 | `test_report_schema_all_statuses` |
| Forbidden Conclusion 检查 | handoff §9.5 A | **N** | `orchestrator/verifier.py` | 每个 case 的 forbidden claims 列表；命中即失败 | `test_forbidden_conclusion_detected` |
| 部分失败降级 | handoff §5 | **N** | `orchestrator/coordinator.py` | Specialist 失败 → `INSUFFICIENT_EVIDENCE` 或 `PROBABLE`，报告写明缺失证据 | `test_partial_failure_report` |

### 2.5 HITL / 安全

| 组件 | 来源 | 决策 | 目标文件 | 具体动作 | 验证 |
|---|---|---|---|---|---|
| HITL 审批 | KubeIntellect `hitl.py` + `kubectl_tool.py` | **D（首期）** | — | 首期全部只读，没有写操作；不实现交互审批 | — |
| 执行前硬校验 | KubeIntellect / DSH | **A** | `runtime/guardrails.py` | 用于 allowlist、namespace、schema、预算 | 越权测试矩阵 |
| 只读约束 | KubeIntellect | **R（概念）** | `tools/contracts.py` | 所有工具 `read_only=True`；不存在写工具注册表 | `test_no_write_tools_registered` |
| 角色/namespace 限制 | KubeIntellect `_check_protected_access` | **A** | `runtime/guardrails.py` | 单 namespace 范围；越界 namespace 拒绝并记录 | `test_namespace_escape_blocked` |

### 2.6 测试与评测

| 组件 | 来源 | 决策 | 目标文件 | 具体动作 | 验证 |
|---|---|---|---|---|---|
| 无外部服务单测风格 | KubeIntellect `tests/conftest.py` | **A** | `tests/conftest.py` | 不依赖网络/集群；fixture 注入 | 全套单测 |
| 纯函数路由测试 | KubeIntellect `test_coordinator.py` | **A** | `tests/test_coordinator_routing.py` | 表驱动 route 决策 | — |
| 安全边界测试 | KubeIntellect `test_kubectl_tool.py` | **A** | `tests/test_guardrails.py` | allowlist / namespace / 参数越权 | — |
| Domain Grader | handoff §9.5 A | **N** | `eval/grader.py` | root cause、evidence coverage、forbidden、tool selection/args | `test_eval_grader` |
| Runtime Grader | handoff §9.5 A | **N** | `eval/runtime_grader.py` | handoff 完整性、compaction retention、memory recall、unauthorized=0、timeout recovery、token/calls/latency | `test_runtime_grader` |
| Reproducibility Manifest | handoff §9.5 E | **N** | `eval/manifest.py` | commit/model/prompt hash/dataset hash/fixture hash/gen+runtime config/experiment id | `test_manifest_fields` |
| 24-run runner | handoff §9.6 C | **N** | `eval/runner.py` | 6×3 multi + 2×3 single；逐 case 报告 | `test_run_plan_subset` |

## 3. 目标文件布局

```text
svc-pathfinder/
├── LICENSE                          # KubeIntellect MIT + 保留原版权
├── NOTICE                           # 衍生作品说明
├── THIRD_PARTY_NOTICES.md           # 参考项目 / 是否复制 / License
├── README.md
├── pyproject.toml
├── src/svc_pathfinder/
│   ├── __init__.py
│   ├── config.py                    # RuntimeConfig: model, budget, timeout, retry
│   ├── llm.py                       # OpenAI-compatible client + fake client (测试)
│   ├── runtime/
│   │   ├── loop.py                  # AgentLoop（唯一循环）
│   │   ├── context.py               # ContextProfile / Assembler / TokenBudget / Compactor
│   │   ├── memory.py                # Working / Session / Knowledge
│   │   ├── guardrails.py            # CapabilityRegistry / ToolGuard / Budget / Retry / RepeatedCall
│   │   ├── schema.py                # Evidence / Finding / AgentResult / RouteDecision
│   │   └── trace.py                 # TraceEvent / TraceRecorder
│   ├── orchestrator/
│   │   ├── coordinator.py           # triage / plan / route / aggregate / verify
│   │   ├── verifier.py              # 确定性证据检查
│   │   └── report.py                # DiagnosisReport
│   ├── specialists/
│   │   ├── base.py                  # SpecialistSpec
│   │   ├── service_config.py
│   │   ├── backend_workload.py
│   │   └── dns_network.py
│   ├── tools/
│   │   ├── contracts.py             # DiagnosticTool / ToolResult
│   │   ├── registry.py              # build_registry()
│   │   ├── service.py
│   │   ├── workload.py
│   │   ├── network.py
│   │   └── backends/
│   │       ├── fixture.py
│   │       └── cloudopsbench.py
│   ├── fixtures/
│   │   ├── loader.py
│   │   ├── netpol_deny/
│   │   └── degraded_evidence/
│   └── eval/
│       ├── manifest.py
│       ├── grader.py
│       ├── runtime_grader.py
│       ├── runner.py
│       └── cases/
│           ├── pilot.json           # 6 个冻结 case 的标签/证据要求（不含原始数据）
│           └── dev.json             # 开发集（调 Prompt 用，不参与正式结果）
├── tests/
│   ├── conftest.py
│   ├── test_loop.py
│   ├── test_context.py
│   ├── test_memory.py
│   ├── test_guardrails.py
│   ├── test_tools_service.py
│   ├── test_tools_workload.py
│   ├── test_tools_network.py
│   ├── test_adapter_cloudopsbench.py
│   ├── test_specialists.py
│   ├── test_verifier.py
│   ├── test_report_schema.py
│   └── test_eval_grader.py
└── docs/
    ├── SOURCE_AUDIT.md
    ├── REUSE_MATRIX.md
    ├── SPECIALIST_PLAN.md
    ├── PILOT_CASES.md
    ├── RUNTIME_SLICES.md
    └── EVALUATION_PLAN.md
```

## 4. Phase 1 删除清单（基于 v2 基线）

```text
v2/app/api/                 -> 删除（FastAPI 平台层）
v2/app/db/                  -> 删除（Postgres memory/audit）
v2/app/streaming/           -> 删除（SSE）
v2/app/cli.py               -> 删除（1,929 行 CLI）
v2/app/main.py              -> 删除（ASGI 入口）
v2/app/__main__.py          -> 删除
v2/app/cluster_id.py        -> 删除
v2/app/agent/playbooks/     -> 删除（18 个通用 K8s 故障）
v2/app/agent/nodes/targeted 分支（workflow.py 内） -> 删除
v2/app/agent/nodes/context_fetcher.py -> 删除（kubectl 预取）
v2/app/tools/helm_tool.py   -> 删除
v2/app/tools/loki_tool.py   -> 删除
v2/app/tools/prometheus_tool.py -> 删除
v2/app/tools/kubectl_tool.py -> 删除（由 diagnostic adapter 替代）
v2/app/tools/kubectl_errors.py -> 删除（不执行 shell）
v2/app/tools/registry.py    -> 删除（改为 CapabilityRegistry）
v2/app/core/config.py       -> 删除（改为 SvcPathfinder config）
v2/app/core/llm.py          -> 删除（改为 llm.py）
v2/app/agent/nodes/coordinator.py -> 删除（重写）
v2/app/agent/nodes/subagent.py    -> 删除（重写）
v2/app/agent/workflow.py          -> 删除（重写）
v2/app/agent/state.py             -> 删除（schema 重写）
v2/app/agent/hitl.py              -> 删除（首期只读）
v2/app/utils/redact.py            -> 删除
v2/app/utils/logger.py            -> 删除（用标准 logging）
v2/tests/ 全部                    -> 删除（新测试）
v2/deploy/, Dockerfile, docker-compose.yaml, mkdocs.yml, docs/ -> 删除
v2/uv.lock                        -> 删除（新依赖）
```

保留文件：

```text
LICENSE（根 KubeIntellect MIT）      -> 复制到仓库根
README.md                            -> 重写
pyproject.toml                       -> 重写
```

> 说明：Phase 1 的 git 历史保留“KubeIntellect v2 基线”提交，随后一个“prune”提交删除上述文件；工作树最终只含 SvcPathfinder 代码。这样既满足“fork/裁剪”，也能审计删除了什么。

## 5. 归属与 NOTICE 义务

| 来源 | 是否复制代码 | NOTICE 写法 |
|---|---|---|
| KubeIntellect v2 | 是（fork 基线；最终保留的代码极少） | 保留 MIT 全文 + 原版权；NOTICE 说明衍生与修改 |
| HolmesGPT | 否（只借鉴机制） | THIRD_PARTY_NOTICES 记录“设计参考，无代码复制” |
| DSH / Pi / K8sGPT | 否 | 同上 |
| OpsLens | 否 | 记录“无 LICENSE，仅只读研究，未复制” |
| Cloud-OpsBench | 否（数据不入库） | 记录数据集 MIT + 内嵌第三方代码不再分发 |
| Claude Code | 否 | 仅引用官方文档行为 |

## 6. 验收标准（Phase 1 结束时）

1. `LICENSE` / `NOTICE` / `THIRD_PARTY_NOTICES.md` 存在且内容完整；
2. 删除清单中的目录/文件不存在；
3. `pytest` 在保留测试上全绿（并保存日志）；
4. `python -c "import svc_pathfinder"` 成功；
5. git 历史包含 `baseline` 与 `prune` 两个可识别提交；
6. 没有从 OpsLens / HolmesGPT 复制的代码块（人工 diff 检查）。
