# SvcPathfinder — 架构

> 范围：只做 Kubernetes **Service 连通性**。只读。不是 AIOps 平台，没有写操作。

## 1. 系统上下文

```mermaid
flowchart LR
    U[Incident: Pod A cannot reach Service B] --> C[Coordinator]
    C -->|RouteDecision| S1[Service Configuration Agent]
    C -->|RouteDecision| S2[Backend Workload Agent]
    C -->|RouteDecision| S3[DNS & Network Agent]
    S1 --> L[Shared AgentLoop]
    S2 --> L
    S3 --> L
    L --> G[ToolGuard + ToolExecutor]
    G --> T[Diagnostic Tools]
    T --> B1[Fixture Backend]
    T --> B2[Cloud-OpsBench Snapshot]
    T -. optional .-> B3[Kubernetes API Adapter]
    S1 --> E[Evidence Store]
    S2 --> E
    S3 --> E
    E --> V[Deterministic Verifier]
    V --> R[Diagnosis Report]
    R --> O1[CONFIRMED]
    R --> O2[PROBABLE]
    R --> O3[INSUFFICIENT_EVIDENCE]
```

## 2. 组件地图

| 层 | 模块 | 职责 | 状态 |
|---|---|---|---|
| 契约 | `runtime/schema.py` | Evidence / Finding / Handoff / RouteDecision / DiagnosisReport | 完成 |
| Loop | `runtime/loop.py` | 4 个 Agent 共用一个 loop；工具调用；预算；最终 schema；JSON 修复 | 完成 |
| Guardrails | `runtime/guardrails.py` | capability allowlist、namespace、只读、schema、预算、超时、重试、重复调用 | 完成 |
| Context | `runtime/context.py` | 分层组装、token 预算、截断、确定性压缩 | 部分 |
| Memory | `runtime/memory.py` | Working / Session / Knowledge | 部分 |
| 工具 | `tools/*` | 18 个只读诊断工具 | 完成 |
| 适配器 | `tools/backends/*` | Fixture 对象图；Cloud-OpsBench 快照 | 完成（有快照限制） |
| Specialist | `specialists/*` | Service / Backend / DNS；Single-Agent 基线 | 完成 |
| 编排 | `orchestrator/*` | 路由、聚合、校验、报告 | 完成（规则路由） |
| 评测 | `eval/*` | manifest、domain/runtime grader、24-run runner、summary | 完成 |
| LLM | `llm.py` | OpenAI 兼容的 tool-calling 客户端 | 完成 |

## 3. Agent loop

```mermaid
stateDiagram-v2
    [*] --> Assemble
    Assemble --> LLMCall: context under budget
    LLMCall --> Parse
    Parse --> Guard: tool calls
    Guard --> Execute: allowed
    Guard --> Observe: denied (recorded)
    Execute --> Observe: ToolResult
    Observe --> Update: Evidence + memory
    Update --> Assemble: continue
    Parse --> Final: no tool calls + valid JSON
    Parse --> Repair: invalid JSON (once)
    Repair --> LLMCall
    Final --> [*]
    Update --> Compact: token pressure
    Compact --> Assemble
    Update --> Stop: max steps / tool calls / wall clock
    Stop --> [*]: PARTIAL
```

终止规则：

1. 合法的最终 JSON → 由模型给出 `SUCCESS` / `PARTIAL`；
2. 在最终回答前用完 `max_steps` 或工具预算 → `STEP_BUDGET_EXHAUSTED` / `TOOL_CALL_BUDGET_EXHAUSTED`；
3. 超过墙钟或 token 预算 → `WALL_CLOCK_EXHAUSTED` / `*_TOKEN_BUDGET_EXHAUSTED`；
4. 最终 JSON 非法 → 一次修复回合，仍失败则 `MODEL_OUTPUT_INVALID`；
5. 最后一步固定用 `tool_choice=none`，模型必须给出回答。

## 4. 工具执行

```mermaid
flowchart TD
    A[LLM tool_call] --> B{registered?}
    B -- no --> X1[UNKNOWN_TOOL + counter]
    B -- yes --> C{agent allowlist?}
    C -- no --> X2[NOT_ALLOWED + counter]
    C -- yes --> D{read_only?}
    D -- no --> X3[WRITE_TOOL + counter]
    D -- yes --> E{namespace in scope?}
    E -- no --> X4[NAMESPACE_ESCAPE + counter]
    E -- yes --> F{args schema?}
    F -- no --> X5[INVALID_ARGUMENTS]
    F -- yes --> G{duplicate call?}
    G -- yes --> X6[DUPLICATE_CALL]
    G -- no --> H{budget?}
    H -- no --> X7[BUDGET_EXHAUSTED]
    H -- yes --> I[execute with timeout]
    I --> J{transient error?}
    J -- yes --> K[retry once]
    J -- no --> L[ToolResult]
    K --> L
    L --> M[ToolCallRecord + Evidence]
    M --> N[truncated tool message back to LLM]
```

所有工具都是只读的，绝不调用 shell。未授权的调用以 `executed=false` 记录；
`executed_unauthorized` 必须保持 0。

## 5. 上下文与记忆

```mermaid
flowchart LR
    subgraph Context
      S[system: role/boundary/schema]
      T[task: incident + target]
      HV[shared: HandoffPacket]
      EV[evidence: id + summary + trust]
      H[history: assistant/tool]
      UN[untrusted: logs/RAG boundary]
    end
    S --> A[Assembler]
    T --> A
    HV --> A
    EV --> A
    H --> A
    UN --> A
    A -->|over budget| C[Compactor]
    C -->|digest + tail| A
```

| 记忆 | 内容 | 生命周期 | 写入策略 |
|---|---|---|---|
| Working | 目标、假设、evidence id、todo、预算 | 一次 specialist 运行 | 覆盖 |
| Session | 追加式 TraceEvent + EvidenceStore | 一次事故 | 只追加 |
| Knowledge | ReflectRAG / runbooks | 跨事故 | 只读（Phase 5） |

跨 Agent 上下文：`SpecialistTask` 携带目标 Service 与 `target_port`。
每个 specialist 结束后，Coordinator 构建完整的 `HandoffPacket`
（`HandoffBuilder.from_results`）并追加一个 `handoff` trace 事件；下一个 specialist
收到已确认事实、evidence id、未决问题和冲突。见 `tests/test_handoff.py`。

当前的上下文压缩：

- token 估算：`len(text) // 4`；阈值是 context window 的 75%；
- 工具输出：上下文中保留 2,000 字符；序列化输出超过 50 KiB 时落盘到
  `artifacts/<run>/<agent>-<tool>-<sha>.bin`，带 sha256 和 `artifact_ref`；
- 压缩：保留 system + task + 最近 8 条历史消息；对被丢弃的历史做确定性 digest（目标、工具、首行、evidence id）；
- WorkingMemory digest 会注入 `enhanced_single` 与 `full_multi` 的上下文；
- **尚未做**：LLM 摘要兜底、provider 专用 tokenizer、Knowledge Memory。

## 6. 证据与报告

```mermaid
flowchart LR
    TR[ToolResult] --> EV[Evidence id, kind, source, resource, timestamp, trust]
    EV --> F[Finding hypothesis + confidence + evidence_ids]
    F --> V{Verifier}
    EV --> V
    V -->|required kinds present, no conflict, no partial| C[CONFIRMED]
    V -->|missing kind / evidence conflict / partial| P[PROBABLE]
    V -->|no finding or no cited evidence| I[INSUFFICIENT_EVIDENCE]
    C --> R[DiagnosisReport]
    P --> R
    I --> R
```

按故障类别的必需证据：

| 类别 | 必需 kind |
|---|---|
| `SERVICE_SELECTOR_MISMATCH` | `service_config`、`endpoint_state` |
| `SERVICE_PORT_MISMATCH` | `service_config`、`endpoint_state` |
| `SERVICE_PROTOCOL_MISMATCH` | `service_config` |
| `ENDPOINTS_NOT_READY` | `endpoint_state`、`pod_state` |
| `DNS_RESOLUTION_FAILURE` | `dns`、`pod_state` |
| `NETWORK_POLICY_DENY` | `network_policy`、`connectivity` |
| `CLIENT_ADDRESS_MISCONFIG` | `service_config`、`log` |

模型自述的冲突存进 `analyst_notes`；只有 `Evidence.contradicts` 条目才会降级报告。
非阻塞的后续问题不阻止 `CONFIRMED`。

## 7. 数据后端

| 后端 | 输入 | 用途 |
|---|---|---|
| `FixtureBackend` | `objects.json` 对象图 | 单测、F1/F2 fixture |
| `CloudOpsBenchBackend` | `tool_cache.json`（+ `k8s_states.json`） | 6 个 pilot 案例 |
| Kubernetes API 适配器 | 实时/kind 集群 | 可选，未实现 |

快照适配器的限制（记录在案，不隐藏）：

- pilot 缓存里没有 `GetEvents` → `wl_get_events` 返回 `UNAVAILABLE`，不生成证据；
- 没有 DNS 查询工具 → `net_dns_lookup` 返回 `UNAVAILABLE`，不生成证据；
  DNS 证据来自 `dnsPolicy/dnsConfig` + 连通性 + 日志；
- pilot 缓存里没有 NetworkPolicy 对象 → `net_evaluate_policy` 返回 `NO_POLICY`。

## 8. 边界

范围内：Service selector、port/targetPort、protocol、endpoints/readiness、DNS、NetworkPolicy。

范围外：Ingress/Gateway/Mesh/CNI 内部、调度/存储/控制面、写操作/自动修复、
多租户平台、真实生产集群。

## 9. 评测架构

```mermaid
flowchart LR
    M[manifest: commit/model/prompt/dataset/runtime] --> RUN[24-run runner]
    RUN --> M1[18 multi]
    RUN --> M2[6 single]
    M1 --> G[grader]
    M2 --> G
    G --> D[Domain: root cause, coverage, forbidden, tools]
    G --> RT[Runtime: handoff, provenance, unauthorized, recovery, tokens]
    D --> S[summary.json + summary.md]
    RT --> S
```

指标定义见 `docs/EVALUATION_PLAN.md`，冻结案例见 `docs/PILOT_CASES.md`。
当前的三 Profile、72-run Stage 1（Grader 2.2）与结果见 `docs/EVALUATION_V2_DESIGN.md`、
`docs/GRADER_V2_DESIGN.md` §19 和 `docs/RESULTS.md`。
