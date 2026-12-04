# SvcPathfinder — Phase 0 Source Audit

> 状态：Phase 0 只读审计完成。结论：**无 Phase 1 阻塞**。
> 审计日期：2026-12-04
> 项目：SvcPathfinder — Evidence-grounded Multi-Agent Runtime for Kubernetes Service Connectivity Diagnosis
> 目录：`/home/haoliang26/projects/svc-pathfinder`

---

## 0. 审计方法与边界

本次审计只读，不修改任何参考仓库。所有版本号均为本地 `git rev-parse HEAD` 实测值，不是文档引用。

审计范围：

| 层级 | 对象 | 目的 |
|---|---|---|
| 主底座 | KubeIntellect v2 @ `ca26ab7` | 可 fork 的工作流 / 结构化输出 / 测试结构 |
| 运行时参考 | HolmesGPT @ `b213f87` | Agent Loop / Context Limiter / Compaction / Tool Output / Guard |
| 数据集 | Cloud-OpsBench @ `a38ef39`（GitHub main） | Service Routing Pilot 案例 + 过程标签 |
| 架构参考 | DeepSeek Harness @ `841f76d`、Pi @ `203feef` | Agent/Tool/Session/Scope、精简 Loop |
| 领域参考 | K8sGPT @ `97faaf4` | Analyzer 与结构化诊断事实 |
| 产品设计参考 | Claude Code 官方文档 | Memory / Compaction / 权限行为（只看公开文档） |
| 只读研究 | OpsLens @ `df4e06d` | 无 LICENSE，只读、不复制 |
| 独立项目 | OpenCodeReview-QE | 只确认边界，不改、不复制 |

明确不做：完整 K8s 诊断、AIOps 平台、自动修复、真实生产集群、Ingress/Gateway/Service Mesh/CNI 底层。

---

## 1. 版本、License 与归属（License Gate）

### 1.1 固定引用

| 仓库 | 本地路径 | Commit | Commit date | License | LICENSE sha256 (前 16) |
|---|---|---|---|---|---|
| KubeIntellect | `refs/KubeIntellect` | `ca26ab71f6a2be62162aa047d959a03051ed1451` | 2026-12-04 | MIT（仅根目录） | `861f17234319eb2b` |
| HolmesGPT | `refs/holmesgpt` | `b213f8741f4eee52b5f1a25ef93ab160931c560c` | 2026-12-02 | Apache-2.0 | `4e8d756a1bc4796e` |
| DeepSeek Harness | `refs/deepseek-harness` | `841f76d3c51966375ebed9b25512ebce4ac02079` | 2026-11-28 | MIT | `ebb4f09972aee860` |
| Pi | `refs/pi-mono` | `203feefb97725c489576acdab3669b173778442d` | 2026-12-04 | MIT | `4780a6e9d4b22137` |
| K8sGPT | `refs/k8sgpt` | `97faaf4c6df2cb3d3508d9b606a91d0e8466578f` | 2026-12-03 | Apache-2.0 | `f4484f16a9742bbf` |
| OpsLens | `refs/OpsLens` | `df4e06d342533db6a619967ca8bbf6d2263453f7` | 2026-10-22 | **无 LICENSE** | — |
| Cloud-OpsBench | `refs/Cloud-OpsBench` | `a38ef39616e1d1dfaa497948eb140ce5d58223cc`（GitHub main） | 2026-12-03 | MIT（仓库） | `d19af713964259f9` |

Cloud-OpsBench 说明：`git clone` 在本机到 GitHub 的 TLS 长连接上反复被重置（`RPC failed` / `GnuTLS recv error -110`），改用官方 `codeload` tarball 归档；commit 以 GitHub API `commits/main` 实测值为准，归档文件的 sha256 记录在 `THIRD_PARTY_NOTICES.md` / manifest 中。

### 1.2 KubeIntellect v2 的 License 细节（实测）

执行过的门禁命令与结果：

```bash
git -C refs/KubeIntellect rev-parse HEAD
# ca26ab71f6a2be62162aa047d959a03051ed1451

git -C refs/KubeIntellect show ca26ab7:LICENSE | head -3
# MIT License
# Copyright (c) 2026 Mohsen Seyedkazemi Ardebili

find refs/KubeIntellect -path ./.git -prune -o \
  \( -iname 'LICENSE*' -o -iname 'NOTICE*' -o -iname 'COPYING*' \
     -o -iname 'THIRD_PARTY*' -o -iname 'ATTRIBUTION*' \) -print
# 只有 ./LICENSE
```

结论：

- 根目录是标准 MIT，版权人为 `Mohsen Seyedkazemi Ardebili`；
- **v2 子目录没有独立 LICENSE / NOTICE**，也没有 `THIRD_PARTY` / `ATTRIBUTION`；
- `v2/app` 与 `v2/tests` 中没有 SPDX / Copyright / “Licensed under” 头；
- v2 没有 vendored 第三方代码；`pyproject.toml` 依赖全部通过 PyPI 解析；
- `v2/app/agent/playbooks/*.yaml` 是项目自有内容，不是第三方拷贝；
- 根目录的 `.krew.yaml` / `snap` / `deploy` 是发行物，与 Python v2 代码无关；KubeIntellect 不是 k8sgpt 的 fork（v2 文档中的 k8sgpt 仅作对比）。

**License 结论：无代码许可阻塞。** Fork 义务：

1. 保留根 MIT 全文与原始版权行；
2. 新增 `NOTICE`，说明本仓库是 KubeIntellect v2 `ca26ab7` 的衍生作品及修改范围；
3. 新增 `THIRD_PARTY_NOTICES.md`，列出参考项目、是否复制代码、License；
4. 不复制品牌素材、网站内容、演示视频、`docs/assets/brand/*`；
5. 新代码可用 MIT，但不得删除原版权声明。

### 1.3 Cloud-OpsBench 的授权细节与使用策略

实测：

- 仓库根 `LICENSE`：MIT，`Copyright (c) 2026 Yilun Wang`；
- 仓库内**没有**第二个 LICENSE / NOTICE / COPYING；
- `benchmark/boutique/*/code/` 是裁剪后的 Online Boutique 源码（上游为 Google `microservices-demo`，Apache-2.0），仓库未随附上游 LICENSE/NOTICE；
- `benchmark/trainticket/*` 目前不含 `code/` 目录；
- `process-label/`、`golden-trajectory/` 是基准作者产出的标注数据；
- `suite/sources/cloudopsbench/` 含 Docker/回放脚手架（MIT 仓库的一部分）。

判断：

- **数据集本身可由 MIT 授权使用**（仓库作者对其产出物授予 MIT）；
- **内嵌的第三方应用源码仍受上游许可约束**，仓库没有提供完整归属文件，因此不能把 `benchmark/**/code/` 当作纯 MIT 素材再分发；
- HF 镜像在本环境不可达（HTTP 000），不作为依赖。

使用策略（写入实现约束）：

1. Cloud-OpsBench 原始数据**不打包进 SvcPathfinder 仓库**，只保存在 `refs/Cloud-OpsBench` 本地；
2. 仓库只保存**案例清单**（case id、root cause、required evidence、forbidden conclusions）与**下载/校验脚本**，不保存原始 `tool_cache.json` / `k8s_states.json` / `code/`；
3. 评测时按 case id 读取本地 `refs/Cloud-OpsBench`，记录 commit + 文件 sha256；
4. 若未来公开报告引用个别片段，只引用最小必要证据并标注来源与上游许可；
5. `golden-trajectory/` 只作研究参考，不作为评分依据。

**授权结论：可用于本地评测，不阻塞 Phase 1；禁止再分发原始数据集与内嵌应用代码。**

### 1.4 其他参考项目的 License 结论

| 项目 | 结论 | 允许的动作 |
|---|---|---|
| HolmesGPT (Apache-2.0) | 不整体移植 `tool_calling_llm.py`，不复制平台层 | 阅读机制，独立重写；如出现实质性复制，需保留 Apache-2.0 NOTICE |
| DSH (MIT) | 不引入 Cordis / 平台插件体系 | 阅读模块边界，独立实现概念 |
| Pi (MIT) | 不复制事件流/Provider 抽象 | 阅读 Loop/Tool/Context 设计 |
| K8sGPT (Apache-2.0) | 不复制 Go 代码 | 参考 Analyzer 结果 schema 与检查项 |
| OpsLens（无 LICENSE） | **禁止复制代码与结构** | 只读、只提炼概念；本审计不引用其实现 |
| Claude Code | 无官方源码 | 只引用官方文档描述的公开行为 |

---

## 2. KubeIntellect v2 源码审计

### 2.1 规模与入口

- `v2/app`：45 个 Python 文件，7,373 行；
- `v2/tests`：14 个测试文件，288 个 `test_` 函数；
- 入口：FastAPI `app/main.py` + CLI `app/cli.py`（1,929 行）+ LangGraph `app/agent/workflow.py`。

目录职责：

```text
v2/app/
├── agent/
│   ├── workflow.py          # LangGraph 图：memory_loader → context_fetcher → coordinator → fan-out/fan-in
│   ├── state.py             # AgentState / AgentFinding / RCAResult / PlanStep
│   ├── hitl.py              # 纯字符串审批/拒绝识别
│   ├── nodes/
│   │   ├── coordinator.py   # 1,185 行：路由、直接回答、synthesis、reflexion
│   │   ├── subagent.py      # 125 行：create_react_agent + JSON AgentFinding
│   │   ├── memory_loader.py # 31 行：DB → pinned memory_context
│   │   └── context_fetcher.py # 149 行：kubectl 快照
│   └── playbooks/           # 18 个 K8s 故障 playbook（超出本项目范围）
├── tools/                   # kubectl / helm / prometheus / loki
├── api/                     # FastAPI 路由、鉴权、SSE
├── db/                      # Postgres memory_store、audit
├── streaming/               # SSE emitter
├── core/                    # config、LLM factory
└── utils/                   # logger、redact
```

### 2.2 Coordinator / Workflow（`workflow.py` + `coordinator.py`）

实测行为：

1. 图结构：`START → memory_loader → context_fetcher → coordinator`；
2. `route_coordinator` 是纯函数，返回 `list[Send]` 触发 4 个并行 subagent（`pod / metrics / logs / events`），fan-in 回 coordinator 做 synthesis；
3. 还有 `targeted_investigator` 分支：针对单 Pod 并行跑 3 条 `kubectl` 只读命令；
4. Coordinator 与 Subagent **都使用 LangGraph `create_react_agent`**；
5. 所有 Subagent 共用 `ALL_TOOLS = [run_kubectl, run_helm, query_prometheus, query_loki]`，**没有 per-agent tool scope**；
6. Subagent 只拿到“当前用户问题”而不是完整会话历史（`workflow.py:139-146`），这是有意的上下文隔离；
7. 路由协议是字符串哨兵：`RCA_REQUIRED` / `TARGETED: namespace=..., pod=..., issue=...`；
8. Synthesis 用同一个 Coordinator LLM 对 4 份 finding 做 JSON 汇总；
9. 解析失败时构造 `confidence=0.0` 的兜底 finding / RCA，不抛异常。

关键限制（实测常量）：

| 机制 | 实测值 | 位置 | 问题 |
|---|---:|---|---|
| 会话历史修剪 | 最近 20 条消息 | `coordinator.py:38` | 按消息数，不是 token；丢历史时用确定性摘要 |
| 丢历史压缩 | 字符串摘要（无 LLM） | `_compress_dropped_messages` | 保留 topic/命令/首行，缺 provenance |
| 工具输出裁剪 | 单条 2,000 字符 | `coordinator.py:110` | kubectl 表保留 header+30 行+关键词行；日志只留前 60 行，**会丢尾部错误** |
| Subagent 递归上限 | 50 | `subagent.py:18` | 约 16 次工具调用 |
| 快照上限 | 8,000 字符 | `context_fetcher.py:15` | 预取快照直接进 system prompt |
| Investigation Plan | ≥3 步才输出 | `coordinator.py:30` | 仅提示词约束，不是执行计划 |
| HITL | 破坏性 verb 触发 `interrupt` | `kubectl_tool.py:392-421` | 只对写操作；本项目只读，用不上 |

### 2.3 Subagent（`nodes/subagent.py`）

- 每个 domain 一个 system prompt（pod / metrics / logs / events）；
- 把 `memory_context` 和 `evidence_bundle` 直接拼进 system prompt；
- `create_react_agent(llm, tools=ALL_TOOLS)`；
- 要求最后一条消息输出 JSON `AgentFinding`；
- 解析失败降级为 `confidence=0` 的 finding，`evidence=[raw_content[:500]]`；
- **没有结构化 tool call 记录、没有 evidence id、没有 tool 级 timeout/retry、没有 allowlist 校验**。

### 2.4 结构化输出（`state.py`）

```python
AgentFinding(domain, signals, hypothesis, confidence, evidence, tool_calls_made)
RCAResult(root_cause, confidence, supporting_evidence, conflicting_evidence,
          reasoning, recommended_fix, affected_domain)
PlanStep(description, status)
```

可复用点：

- “finding 先结构化、再汇总”的两段式；
- `supporting_evidence` / `conflicting_evidence` 分开；
- `confidence` 与 `affected_domain` 字段。

不足（必须重写）：

- `evidence: list[str]` 没有 id、来源、时间、资源、trust level；
- 没有 `CONFIRMED / PROBABLE / INSUFFICIENT_EVIDENCE` 三态；
- 没有 required evidence 覆盖检查；
- `recommended_fix` 是自由文本，不是只读建议结构；
- JSON 解析依赖模型“只输出 JSON”，没有 schema 重试/修复。

### 2.5 Memory（`nodes/memory_loader.py` + `db/memory_store.py`）

实测：

- `memory_loader` 只做一件事：从 Postgres 读取 user prefs / failure hints / session notes / past RCA，拼成 `memory_context` 字符串（≤500 tokens）；
- SQLite 模式直接返回空串；
- `load_memory_context` 任何异常都吞掉并返回 `""`；
- `record_rca_outcome` / `_maybe_seed_pattern` 是 reflexion 写路径，依赖 Postgres；
- **不是分层 Memory**：没有 working / session / semantic 的区分，没有读写策略、过期、冲突、来源。

结论：保留“启动时注入 pinned context”的思路；Memory 层整体重写。

### 2.6 HITL 与工具安全（`hitl.py` + `kubectl_tool.py`）

可复用概念：

- HITL 是**执行前**的硬门，不是 prompt 建议；
- 风险分级（high / medium）+ 角色（readonly / operator / admin / superadmin）；
- 受保护 namespace / resource 在 HITL 之前拦截；
- shell 注入防护、`shell=False`、只允许 `| grep` 管道、8,000 字符输出上限；
- kubectl 错误的单行解释（`kubectl_errors.annotate`）。

不适用：

- 本项目首期全部只读，没有写操作，不需要 HITL interrupt；
- 但“执行前强制校验”的模式要保留，用于 **per-agent tool allowlist** 与 **namespace 越权**。

### 2.7 测试结构（实测）

```text
tests/
├── test_api.py             30   runnable
├── test_context_fetcher.py  6   runnable
├── test_coordinator.py     37   runnable（纯函数路由）
├── test_helm_tool.py       14   runnable
├── test_hitl_session.py     7   runnable
├── test_kubectl_errors.py   5   runnable
├── test_kubectl_tool.py    43   runnable
├── test_playbooks.py       25   runnable
├── test_reflexion.py       23   runnable
├── test_aggregate.py       20   SKIP（依赖仓库外 evaluation/）
├── test_compare.py         12   SKIP
├── test_follow_up.py       13   SKIP
├── test_loki_telemetry.py  26   SKIP
└── test_signal_scorer.py   27   SKIP
```

重要发现：**5 / 14 个测试模块在干净 clone 上直接 skip**，因为它们依赖一个在 `cb3dd1c` 被移除的仓库外 `evaluation/` harness。可运行的是 9 个模块；`conftest.py` 通过环境变量与 stub 把 Postgres/LangGraph checkpointer 隔离掉。

可复用：

- `conftest.py` 的“无外部服务单测”思路；
- `test_coordinator.py` 对纯函数路由的测法；
- `test_kubectl_tool.py` 对安全边界（注入、保护资源、角色）的测法。

必须新增：

- 工具 allowlist 主动越权测试；
- 结构化报告 schema 测试；
- 证据覆盖 / forbidden conclusion 的确定性 grader 测试；
- 上下文压缩保留关键证据的测试；
- 工具超时 / 重试 / 重复调用保护测试。

### 2.8 复用 / 重写 / 删除（KubeIntellect v2 结论）

| 资产 | 决策 | 说明 |
|---|---|---|
| 根 `LICENSE` | **复用** | MIT，保留原版权 |
| `agent/state.py` 的 `AgentFinding` / `RCAResult` | **适配后复用** | 增加 evidence id / status / provenance |
| `workflow.py` 的 coordinator → specialists → synthesis 形状 | **复用概念，重写实现** | 不用 LangGraph；显式 Loop + 编排器 |
| `nodes/subagent.py` | **重写** | 三个领域 Specialist，共享 AgentLoop，per-agent tools |
| `nodes/memory_loader.py` | **重写** | Working / Session / Knowledge 三层 |
| `agent/hitl.py` | **暂不使用** | 首期只读；保留 approval 接口占位 |
| `tools/kubectl_tool.py` 的安全约束 | **适配概念** | 本项目的工具不执行 shell；保留只读 + namespace 校验 |
| `tools/kubectl_errors.py` | **可选复用** | 只读错误解释，需去 kubectl 依赖 |
| `playbooks/` | **不复用** | 都是 Pod/调度/存储类，超出 Service Connectivity 范围 |
| `api/` / `db/` / `streaming/` / `cli.py` / `main.py` | **删除** | 平台层，不进入 SvcPathfinder |
| `tools/helm_tool.py` / `loki_tool.py` / `prometheus_tool.py` | **删除** | 超出范围 |
| reflexion / cluster_id / audit | **删除** | 平台/长期学习，不在首期 |
| `tests/test_aggregate|compare|follow_up|signal_scorer|loki` | **删除** | 依赖仓库外 harness 或已删除模块 |

---

## 3. HolmesGPT 机制审计（只提取，不移植）

固定 commit `b213f87`，Apache-2.0。以下只记录机制与位置，不复制代码。

### 3.1 Agent Loop

- `holmes/core/tool_calling_llm.py:1299`：`while i < max_steps`；
- 每轮：检查取消 → `tools = None if i == max_steps else tools`（最后一轮禁止再调工具，强制收束）→ compaction 检查 → LLM 调用 → 解析 tool calls → 执行 → 追加结果；
- 超过 `max_steps` 时返回明确的“Too many LLM calls”消息（`:1735`），不是静默截断；
- LLM 调用与工具执行解耦，工具执行有独立的决策/审批阶段。

可适配：

- **max_steps + 最后一轮禁用工具**；
- 每轮 LLM 调用前做 context 压力检查；
- 终止原因显式化（`stop_reason` / `max_steps` / `error`）。

不复制：整个 `tool_calling_llm.py`（1,751 行，耦合 LiteLLM、Supabase、OTA、审批 UI）。

### 3.2 Context Limiter

`holmes/core/truncation/input_context_window_limiter.py`：

- `count_tokens(messages, tools)` + `max_output_token`；
- 触发条件：`tokens + max_output > context_window * threshold_pct / 100`；
- 压缩前先发 `COMPACTION_START` 事件，再执行阻塞压缩；
- 压缩后重新计数；只有确实变小才替换；
- 压缩不足时抛 `CompactionInsufficientError`，不假装成功。

可适配：**token 预算 + 阈值触发 + 压缩前后计数 + 失败显式化**。

### 3.3 Compaction

`holmes/core/truncation/compaction.py`：

- 保留 system prompt；
- 找到最后一条 user message，压缩其之前的历史；
- 历史过长时**分块摘要**（多次 summarization request）；
- 摘要替换旧消息，并加 preamble/suffix 说明“这是被压缩的历史”；
- 图像块在压缩时被剥离并替换为计数说明；
- `CompactionResult` 记录 `usage`、`summary`、`fallback_used`、`fallback_reason`、`summarization_requests`、`overflowing_tool_call_ids`；
- 压缩后重置重复工具调用保护，但保留“导致溢出的工具调用”以免循环。

可适配：

- 摘要必须保留：调查目标、已确认事实、证据引用、未决问题、预算；
- 压缩是**替换一段历史**，不是原地改消息；
- 压缩失败要有 fallback，不可静默丢证据；
- 压缩后要能回答“哪些证据还在”。

不复制：具体 prompt、分块实现、LiteLLM 事件类型。

### 3.4 Tool Output

`holmes/core/tools.py`：

- `StructuredToolResult`：`status`（success / error / no_data / approval_required / frontend_pause）、`error`、`return_code`、`data`、`params`、`elapsed_seconds`；
- `stringify_data(compact=True)` 区分“给模型看的紧凑 JSON”与“给人看的格式化输出”。

可适配：**工具结果必须有 status / error / params / elapsed**；空结果用 `no_data`，不要用空字符串假装成功。

### 3.5 Guard / Approval

`holmes/core/safeguards.py`：

- `prevent_overly_repeated_tool_call`：同一 session 内 **tool name + params 完全一致**的调用直接拒绝，返回错误结果并提示换参数/换工具；
- 只读场景才安全；有写操作时要重新评估。

`tool_calling_llm.py` 审批：

- 每个 pending approval 单独决策；
- 没有 approval callback → **默认拒绝**（fail-closed）；
- 已保存的 prefix 可在同一批内自动通过。

可适配：

- 重复调用保护（本项目只读，完全适用）；
- 审批 fail-closed 语义；
- 但本项目首期无写操作，不实现交互式审批。

---

## 4. Cloud-OpsBench 审计

### 4.1 数据集事实（实测）

- 754 cases / 57 fault types / 2 systems：
  - Online Boutique：550 cases；
  - Train-Ticket：204 cases。
- Service Routing：**91 cases**
  - Boutique 54 + Train-Ticket 37。
- Service Routing 的 root cause 分布（按 `metadata.json` 实测）：

| root_cause | 数量 | 系统 | 是否在范围 |
|---|---:|---|---|
| `service_selector_mismatch` | 24 | boutique | ✅ |
| `service_port_mapping_mismatch` | 14 | boutique | ✅ |
| `service_protocol_mismatch` | 8 | boutique | ✅ |
| `service_env_var_address_mismatch` | 8 | boutique | ⚠️ 相邻（应用地址配置） |
| `service_dns_resolution_failure` | 18 | trainticket | ✅ |
| `gateway_misrouted` | 19 | trainticket | ❌ 排除（Ingress/Gateway 超出范围） |

排除 Gateway 后可用 72 cases。

### 4.2 单个 case 的文件结构

```text
benchmark/<system>/service/<id>/
├── metadata.json          # namespace, query, difficulty, fault_taxonomy/object/root_cause
├── tool_cache.json        # "Tool:{json args}" -> 工具输出字符串
├── code/                  # 仅 boutique：裁剪后的应用源码（第三方）
└── raw_data/
    ├── alert.json
    ├── k8s_states.json    # "kubectl ..." -> 输出字符串
    ├── logs.json
    └── metrics.csv        # 部分 case 没有
```

### 4.3 `tool_cache.json`

实测（boutique/service/33，318 KB）：

- 顶层是 dict：`collection_timestamp` + 若干 `"ToolName:{json args}"`；
- 工具名集合：

```text
GetResources, DescribeResource, GetErrorLogs, GetRecentLogs,
CheckServiceConnectivity, GetServiceDependencies, GetAppYAML,
GetClusterConfiguration, GetAlerts, CheckNodeServiceStatus, ListCodeFiles
```

- 值是该次调用的**字符串输出**（kubectl 风格的表格/describe/YAML）；
- `GetResources` 的 args 含 `resource_type`、`name`、`namespace`、`show_labels`、`output_wide`、`label_selector`；
- `process-label` 里 `resource_type` 可能是别名列表（如 `["endpoints","endpoint","ep"]`），adapter 必须做规范化。

### 4.4 `k8s_states.json`

实测（boutique/service/33，205 KB）：

- 顶层 dict：`"kubectl get pods -n boutique"` → 输出字符串；
- 是 `tool_cache` 的 kubectl 视角备份，可用于交叉校验与 fallback；
- 不是结构化对象树，不能直接当 K8s API 用。

### 4.5 `process-label/`（过程评分）

实测（boutique/service/33）：

```json
{
  "case_id": "boutique/service/33",
  "namespace": "boutique",
  "query": "Service Availability Disruption.",
  "result": { "fault_taxonomy": "Service_Routing_Fault",
              "fault_object": "app/checkoutservice",
              "root_cause": "service_selector_mismatch" },
  "milestones": [
    {"id":"M1","role":"service_routing_symptom","admissible_tool_uses":[...]},
    {"id":"M2a","role":"root_cause_configuration", ...},
    {"id":"M2b","role":"service_selector_evidence", ...},
    {"id":"M2c","role":"backend_label_evidence", ...}
  ],
  "dependency_edges": [...],
  "completion_formula": ...
}
```

- 每个 milestone 有 `admissible_tool_uses`（tool name + args + evidence_patterns）；
- `evidence_patterns` 是字面量或正则，用于判断证据是否被真正取到；
- 这是**过程评分（Evidence Coverage）**的权威来源；
- `golden-trajectory/<case>/path{1,2}.json` 是参考轨迹（统计 + diagnostic_trace），**只作研究辅助，不作为当前评分依据**。

### 4.6 Pilot 选择（6 个）

选择标准：

1. 只选 `Service_Routing_Fault`，排除 `gateway_misrouted`；
2. 覆盖 Selector、Port Mapping、Protocol、DNS 四类；
3. 每个 case 的 `process-label` 必须有可用的 milestone 与 evidence patterns；
4. 优先选择 `tool_cache` 中包含 Service/Endpoints/AppYAML/Connectivity 证据的 case；
5. 不选依赖 `code/` 才能定位的 case（代码级诊断超出范围）；
6. 2 个 Single-Agent 对照 case 必须是这 6 个的子集，且跨系统（boutique + trainticket）。

**候选（待 Phase 1 用本地数据逐项校验后冻结）**：

| # | case | root cause | 对象 | 用途 |
|---|---|---|---|---|
| C1 | `boutique/service/33` | selector mismatch | checkoutservice | Multi + Single 对照候选 |
| C2 | `boutique/service/37` | selector mismatch | redis-cart | Multi |
| C3 | `boutique/service/13` | port mapping | productcatalogservice | Multi |
| C4 | `boutique/service/23` | protocol mismatch | adservice | Multi |
| C5 | `trainticket/service/20` | DNS resolution | ts-assurance-service | Multi + Single 对照候选 |
| C6 | `trainticket/service/21` | DNS resolution | ts-basic-service | Multi |

备选：`boutique/service/18`（port，currencyservice）、`boutique/service/25`（protocol，checkoutservice）、`trainticket/service/25`（DNS，ts-gateway-service）。

冻结规则：

- 在第一次正式评测前，把选中的 6 个 case 的 `metadata.json` + `process-label/milestone.json` 复制为 **case manifest**（只含标签与证据要求，不含原始数据），计算 sha256；
- 一旦冻结，调 Prompt 只能用 dev cases（另行构造的 fixture），不得再用这 6 个；
- `golden-trajectory` 不参与评分。

### 4.7 Cloud-OpsBench 对实现的约束

1. **工具名不必照抄**，但 adapter 必须能把我们的工具调用映射到 cache key（`Tool:{args}`），并记录 miss；
2. `tool_cache` 是**冻结快照**，工具结果必须带 `source=cloudopsbench:<case>/<tool>`、`timestamp=collection_timestamp`、`trust_level=snapshot`；
3. `k8s_states` 只作 fallback/交叉校验；
4. 大文件（trainticket tool_cache ~2.8 MB）不能整份进上下文，必须由 adapter 按需切片 + 证据落盘；
5. `process-label` 的 `evidence_patterns` 用于自动评分，不能直接喂给 Agent（否则等于泄题）。

---

## 5. Runtime / 领域参考审计

### 5.1 DeepSeek Harness（MIT，只读概念）

关键边界：

- **Agent**：会话身份 + 注册表 + 工厂；创建是事务性组合（setup composes, never drives）；
- **Tool**：`ToolDefinition.execute(args, exec)` + 强制 canonical output schema；`ToolRegistry` 支持 global + per-scope overlay，`ToolRestriction {allow, deny}` 沿 scope 链求交；
- **Tool Pipeline**：snapshot args → pre-execute waterfall → approval（`ask`，fail-closed）→ 单调 guard → execute → post-execute → frozen result；
- **Session**：append-only、连续 `seq` 的事件日志；历史由 `foldSurface` 派生；compaction 是对一段 surface 的 `replace`；
- **Scope**：`ScopeKey` 是对象身份，不是字符串；scope 只用于注册/事件可见性，不是文件系统权限；
- **Compaction**：`contextPressure()` 基于 durable request header；`CompactionEngine` 把摘要替换一段 span；溢出错误触发 compact + retry；
- **Guardrails**：approval service、monotonic deny-only `ToolGuard`、sandbox 写围栏。

可适配：

- 事件日志 + 派生视图（Session Memory 的审计基础）；
- `ToolRestriction {allow, deny}` 的 per-agent 交集语义；
- Tool Pipeline 的“执行前快照 + 执行后冻结结果”；
- 结构化 failure（`{name, code, reason}`）与取消语义；
- 压缩 = 替换 span，不是改消息。

明确不引入：Cordis、Context/Service/Fiber、Typert RPC、声明合并事件表、PTC 代码运行时、宿主沙箱。

### 5.2 Pi（MIT，只读概念）

关键边界：

- `agent-loop.ts`：`runLoop` 内 `streamAssistantResponse → tool calls → execute → toolResult → turn_end`；无 max-step（**我们要补**）；
- 工具错误不抛出：unknown tool / bad args / abort / exception 都变成 `isError: true` 的 tool result；
- 工具输出：head/tail 截断（默认 2000 行 / 50KB），完整输出落临时文件并返回路径；
- Session：append-only JSONL + `parentId` 树；compaction 是边界 entry + `firstKeptEntryId`；
- 压缩：阈值 `tokens > contextWindow - reserveTokens`，保留最近 20000 tokens；工具结果在摘要时截到 2000 字符；
- per-session tool allow/deny + active loadout。

可适配：

- 小 Loop + 明确 hook 点（prepareRequest / prepareNextTurn / finishTurn / before/afterToolCall）；
- 错误即 tool result，绝不让工具异常杀死 Loop；
- 截断 + 落盘 + 引用；
- append-only session + 压缩边界。

明确不引入：事件流/Provider 抽象、把工具声明塞进 system message、四层 exposure、完整树编辑/迁移。

### 5.3 K8sGPT（Apache-2.0，只读概念）

- `IAnalyzer.Analyze(analysis) ([]Result, error)`；
- `Result{Kind, Name, Error []Failure, Details, ParentObject}`；`Failure{Text, KubernetesDoc, Sensitive, Hash}`；
- `Name` 对 namespaced 对象是 `namespace/name`；`ParentObject` 由 ownerReferences 解析；
- Service analyzer 用 legacy `Endpoints`（不是 EndpointSlice），检查 no subsets / NotReadyAddresses，并附非 Normal 事件；
- **没有 EndpointSlice、没有 DNS/CoreDNS analyzer、没有 per-analyzer timeout**；
- 分析器失败写入 `a.Errors`，不导致进程失败。

可适配：

- 诊断事实的最小 schema：`kind / name / parent_object / failure.text / evidence_ref`；
- “没有发现问题”返回空结果，不伪造 finding；
- analyzer 失败与“无发现”分开表达。

不复制：Go 代码、legacy Endpoints 假设、无超时设计。

### 5.4 OpsLens（无 LICENSE）

- 仓库任意层级都没有 LICENSE / COPYING / NOTICE；
- 没有 SPDX / Copyright 头；
- 默认版权保留，**只读研究，不复制代码，也不复刻其结构**；
- 本审计只记录概念层面（工具按模态隔离、失败后重试/生成、过程评分），不引用实现细节。

### 5.5 Claude Code（官方文档 only）

只引用官方文档公开行为：

- Memory 层级：managed policy → user (`~/.claude/CLAUDE.md`) → project (`./CLAUDE.md`) → local (`./CLAUDE.local.md`)；从根到工作目录拼接，近者后读；`@path` import 最多 4 跳；单文件建议 <200 行；
- Compaction：接近 auto-compact window 时自动摘要；`/compact` 可带保留指令；压缩本身是一次大请求；`/clear` 不保留；
- Subagent：上下文隔离、可把冗长输出下放；
- 权限/hooks：执行前门禁，不是 prompt 建议。

采用方式：只作为 Context/Memory/Guardrails 的设计参考，不引入任何 Claude Code 代码，不作为 K8s 领域参考。

---

## 6. §9.5 / §9.6 完整性检查

| 检查项 | 现状 | Phase 0 结论 |
|---|---|---|
| Domain Evaluation vs Runtime Evaluation | 已分开设计 | 两份报告、两套指标，不合并成单一成功率 |
| Ground Truth / 开发集与冻结评测集隔离 | 已定义 | 6 个 Pilot 冻结；dev cases 单独；`golden-trajectory` 不评分 |
| Diagnostic Tool Adapter | 已定义 | `DiagnosticBackend` 协议 + Fixture / Cloud-OpsBench 两个实现 |
| Diagnosis Report Schema | 已定义 | `CONFIRMED / PROBABLE / INSUFFICIENT_EVIDENCE` + 证据/冲突/未决问题 |
| Reproducibility Manifest | 已定义 | commit / model / prompt hash / dataset hash / fixture hash / gen+runtime config / experiment id |
| Delivery 产物 | 已定义 | 架构图、完整 trace、JSON 报告、评测汇总、启动命令、README |
| 与 OCR-QE 的重合边界 | 已确认 | 不做 Replay / Fake Provider / 通用 Harness Runner；只做领域 Fixture、Grader、诊断 Trace |

细节见：

- `docs/REUSE_MATRIX.md`
- `docs/SPECIALIST_PLAN.md`
- `docs/PILOT_CASES.md`
- `docs/RUNTIME_SLICES.md`
- `docs/EVALUATION_PLAN.md`

---

## 7. 风险与未决项

| 风险 | 影响 | 处理 |
|---|---|---|
| Cloud-OpsBench 内嵌第三方应用源码无上游 NOTICE | 不能再分发 | 原始数据不入库；只存 case manifest + hash |
| GitHub TLS 长连接不稳定 | 克隆失败 | 使用 codeload 归档 + commit 固定；记录 sha256 |
| trainticket tool_cache ~2.8 MB | 上下文爆炸 | adapter 按需切片；大输出落盘 + 引用 |
| DNS 案例只在 trainticket | 跨系统差异 | C5/C6 选 trainticket；Prompt 不硬编码 boutique 服务名 |
| `process-label` 的 evidence_patterns 可能泄题 | 评测失真 | 只给 Grader，不给 Agent |
| KubeIntellect 5 个测试模块依赖仓库外 harness | 无法直接全量跑 | 删除这 5 个模块；保留 9 个可运行模块作为 fork 基线 |
| 原 Coordinator 用字符串哨兵路由 | 脆弱 | 重写为结构化 `RouteDecision` |
| 原工具输出裁剪丢尾部错误 | 证据缺失 | 新 Context 层用 head+tail+关键词 + 落盘 |

**没有阻塞 Phase 1 的问题。**

---

## 8. Phase 1 启动决定

依据 §9.6 B：

- KubeIntellect v2 无代码许可阻塞 → ✅
- Cloud-OpsBench 数据授权明确（MIT 仓库；不再分发内嵌第三方代码）→ ✅
- 删除 / 替换范围明确 → ✅（见 `REUSE_MATRIX.md`）
- 非核心参考项目问题不阻塞 → ✅（OpsLens 无 LICENSE 只读；HolmesGPT 不整体移植）

**决定：进入 Phase 1。**

Phase 1 动作：

1. 在 `/home/haoliang26/projects/svc-pathfinder` 初始化 git 仓库；
2. 以 KubeIntellect v2 `ca26ab7` 为基线复制，保留 MIT LICENSE；
3. 新增 `NOTICE` / `THIRD_PARTY_NOTICES.md`；
4. 删除平台层、v4 组件、超出范围的工具与测试；
5. 建立最小 `pyproject.toml` + venv；
6. 跑通保留的单元测试，保存测试日志；
7. 再进入 Phase 2 的 Runtime 纵向切片。
