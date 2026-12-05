# SvcPathfinder — 三个 Specialist 的文件级计划

> 目标：三个领域 Agent 共用**同一个** `AgentLoop`、同一套 Context/Memory/Guardrails；差异只在 `SpecialistSpec`（职责、工具 allowlist、输出 schema、证据要求）。
> 约束：不新增第四个 Specialist；不做完整 K8s；所有工具只读；权限在执行前强制校验，不靠 prompt。

## 1. 共享契约

### 1.1 `SpecialistSpec`（`src/svc_pathfinder/specialists/base.py`）

```python
@dataclass(frozen=True)
class SpecialistSpec:
    name: Literal["service_config", "backend_workload", "dns_network"]
    objective: str
    allowed_tools: tuple[str, ...]
    forbidden_tools: tuple[str, ...]          # 仅用于文档与测试断言
    context_profile: ContextProfile
    evidence_requirements: tuple[EvidenceKind, ...]
    output_schema: type[BaseModel]            # SpecialistResult
    max_steps: int = 8
    max_tool_calls: int = 6
```

### 1.2 输入：`SpecialistTask`（runtime/schema.py）

```python
class SpecialistTask(BaseModel):
    incident_id: str
    namespace: str
    symptom: str                    # 用户原始问题（规范化后）
    source: ResourceRef | None      # 发起访问的 Pod/Service
    target: ResourceRef             # 被访问的 Service
    time_window_seconds: int = 900
    handoff: HandoffPacket          # Coordinator 传入的结构化上下文
```

### 1.3 输出：`SpecialistResult`（runtime/schema.py）

```python
class SpecialistResult(BaseModel):
    agent: str
    status: Literal["SUCCESS", "PARTIAL", "FAILED"]
    findings: list[Finding]         # hypothesis + confidence + evidence_ids
    evidence: list[Evidence]        # 本 Agent 采集到的证据
    contradictions: list[Contradiction]
    open_questions: list[str]
    tool_calls: list[ToolCallRecord]
    handoff: HandoffPacket          # 给 Coordinator / 其他 Specialist 的结构化摘要
    budget_used: BudgetUsage
    error: str | None = None
```

### 1.4 `HandoffPacket`（runtime/schema.py）

```python
class HandoffPacket(BaseModel):
    objective: str
    confirmed_facts: list[ConfirmedFact]   # fact + evidence_ids
    open_questions: list[str]
    contradictions: list[str]
    recommended_next_checks: list[str]
    evidence_ids: list[str]
    context_digest: str                    # ≤ 400 tokens，确定性生成
    token_estimate: int
```

规则：

- Specialist **不继承** Coordinator 的完整会话历史；只拿 `SpecialistTask` + 自己的工具结果；
- Specialist 之间不直接对话；只通过 `HandoffPacket` / `SpecialistResult` 交换；
- `evidence_ids` 必须能在 `SessionMemory` 中解析到原始 `Evidence`；
- `context_digest` 由确定性函数生成（目标 + 已确认事实 + 未决 + 证据 id），不是 LLM 自由发挥。

### 1.5 证据类型（`EvidenceKind`）

```text
service_config | endpoint_state | pod_state | event | log |
connectivity | dns | network_policy | topology
```

### 1.6 根因分类（`RootCauseCategory`）

```text
SERVICE_SELECTOR_MISMATCH
SERVICE_PORT_MISMATCH          # port / targetPort
SERVICE_PROTOCOL_MISMATCH      # protocol / appProtocol
ENDPOINTS_NOT_READY            # 无 ready backend / Pod 未 Ready
DNS_RESOLUTION_FAILURE
NETWORK_POLICY_DENY
CLIENT_ADDRESS_MISCONFIG       # 相邻类型，仅当案例覆盖时启用
UNKNOWN                        # 只能与 INSUFFICIENT_EVIDENCE 同时出现
```

---

## 2. Service Configuration Agent

### 2.1 职责

回答：**Service 的 selector / port / targetPort / protocol 是否把流量导向了正确的 Pod 和端口？**

检查项（确定性优先）：

1. `Service.spec.selector` 与 backend Pod labels 的匹配关系；
2. `Service.spec.ports[].port` / `targetPort` / `protocol` / `appProtocol`；
3. EndpointSlice / Endpoints 是否有 ready address；
4. Deployment/StatefulSet 的 Pod template labels 与 containerPort；
5. Service 到 backend 的依赖边（topology）。

不负责：Pod 为什么 NotReady（交给 Backend）、DNS 解析（交给 DNS）、NetworkPolicy（交给 DNS & Network）。

### 2.2 工具 allowlist

| 工具 | 参数 | 返回 | 证据类型 |
|---|---|---|---|
| `svc_get_service` | `namespace, name` | Service spec（ports、selector、type、clusterIP） | `service_config` |
| `svc_list_endpoints` | `namespace, service` | EndpointSlice/Endpoints：addresses、ready、ports、targetRef | `endpoint_state` |
| `svc_match_selector` | `namespace, service` | `matched_pods[]`、`unmatched_reason`、`selector`、`pod_labels[]` | `service_config` |
| `svc_get_app_yaml` | `namespace, kind, name` | 裁剪后的 Deployment/Service YAML（labels、containers、ports、env） | `service_config` |
| `svc_get_service_dependencies` | `namespace, service` | 上游/下游边（caller → callee、port） | `topology` |

禁止：`wl_*`、`net_*`（执行前由 `ToolGuard` 拒绝）。

### 2.3 决策逻辑（写进 system prompt，但不替代确定性检查）

1. 先取 Service + Endpoints；
2. 若 Endpoints 为空：调用 `svc_match_selector` 判断 selector 是否匹配任何 Pod；
   - selector 不匹配 → `SERVICE_SELECTOR_MISMATCH`；
   - selector 匹配但 Pod 不 Ready → 交给 Backend（本 Agent 输出 `ENDPOINTS_NOT_READY` + 转交建议）；
3. 若 Endpoints 有地址但端口不对：比较 `port` / `targetPort` / containerPort → `SERVICE_PORT_MISMATCH`；
4. 若端口数值一致但协议不一致（TCP/UDP/appProtocol）→ `SERVICE_PROTOCOL_MISMATCH`；
5. 若以上都正常，输出 `NO_FAULT_FOUND_IN_SERVICE_CONFIG`，并给出下一步建议（Backend / DNS）。

### 2.4 文件

```text
src/svc_pathfinder/specialists/service_config.py
  - SERVICE_CONFIG_SPEC
  - SERVICE_CONFIG_PROMPT (system template, versioned)
  - build_service_config_task(...)
  - postprocess_service_result(...)     # 去重、evidence id 绑定、置信度校准
tests/test_specialists.py::TestServiceConfig
  - test_selector_mismatch_detected
  - test_port_mismatch_detected
  - test_protocol_mismatch_detected
  - test_no_endpoints_but_selector_matches_routes_to_backend
  - test_forbidden_tool_call_blocked
```

### 2.5 证据要求

| 根因 | 必需证据 |
|---|---|
| selector mismatch | Service selector + 至少一个 backend Pod labels + 匹配结果 |
| port mismatch | Service ports + containerPort/targetPort + Endpoint port（若有） |
| protocol mismatch | Service protocol/appProtocol + app 期望协议（来自 app YAML 或错误日志） |
| endpoints not ready | EndpointSlice ready 计数 + Pod readiness（转交 Backend） |

---

## 3. Backend Workload Agent

### 3.1 职责

回答：**Service 后面的 Pod 是否 Ready、是否在监听正确端口、是否有异常事件/日志？**

检查项：

1. Pod phase / conditions / readiness probe；
2. container statuses / restarts / last termination（OOM、CrashLoop、ImagePull）；
3. Warning events（Unhealthy、BackOff、FailedMount 等）；
4. 日志中的监听地址/端口、启动失败、连接拒绝；
5. Pod labels（供 Service Agent 交叉校验，只读）。

不负责：Service selector/port 配置、DNS、NetworkPolicy。

### 3.2 工具 allowlist

| 工具 | 参数 | 返回 | 证据类型 |
|---|---|---|---|
| `wl_get_pod` | `namespace, name` | phase、conditions、containerStatuses、labels、ports | `pod_state` |
| `wl_list_pods` | `namespace, label_selector` | Pod 列表 + readiness 摘要 | `pod_state` |
| `wl_get_events` | `namespace, kind, name` | 相关 events（type/reason/message/count/lastTimestamp） | `event` |
| `wl_get_logs` | `namespace, pod, container, tail_lines, since_seconds` | 日志 head+tail+关键词窗口，完整输出落盘 | `log` |
| `wl_check_readiness` | `namespace, pod` | ready bool、failing probe、container states | `pod_state` |

禁止：`svc_*`（除只读 labels 已含在 `wl_get_pod`）、`net_*`。

### 3.3 决策逻辑

1. 先 `wl_list_pods` 按 Service selector（由 Coordinator 传入）定位 backend；
2. 对每个可疑 Pod：`wl_get_pod` → `wl_check_readiness`；
3. NotReady：取 events + logs，判断 probe 失败 / 启动失败 / 崩溃；
4. Running 且 Ready：检查 containerPort 与日志监听地址是否一致；不一致 → `SERVICE_PORT_MISMATCH` 的交叉证据（转交 Service Agent 定论）；
5. 输出 `BACKEND_NOT_READY` / `NO_FAULT_FOUND_IN_BACKEND`。

### 3.4 文件

```text
src/svc_pathfinder/specialists/backend_workload.py
  - BACKEND_WORKLOAD_SPEC
  - BACKEND_WORKLOAD_PROMPT
  - build_backend_task(...)
  - postprocess_backend_result(...)
tests/test_specialists.py::TestBackendWorkload
  - test_pod_not_ready_detected
  - test_crashloop_events_and_logs
  - test_ready_pod_no_fault
  - test_log_tail_preserved_after_truncation
  - test_forbidden_tool_call_blocked
```

### 3.5 证据要求

| 根因 | 必需证据 |
|---|---|
| backend not ready | Pod condition Ready=False + 至少一个 event 或 container status 原因 |
| crashloop | containerStatuses.lastState.terminated + restart count + 日志尾部 |
| port not listening | 日志监听地址 + containerPort（与 Service targetPort 交叉） |

---

## 4. DNS & Network Agent

### 4.1 职责

回答：**从 source Pod 到 target Service 的名字解析和 L3/L4 连通性是否被 DNS 或 NetworkPolicy 阻断？**

检查项：

1. `target_service.namespace.svc.cluster.local` / 短名解析；
2. CoreDNS 日志中的 NXDOMAIN / SERVFAIL / timeout；
3. source → target 的 TCP 连接结果（拒绝 / 超时 / 成功）；
4. NetworkPolicy 是否选择 backend Pod，是否允许 source namespace/pod 的 ingress；
5. Service 依赖边（确认 target 名称是否正确）。

不负责：Service selector/port 配置、Pod 内部应用错误（只作为交叉证据）。

### 4.2 工具 allowlist

| 工具 | 参数 | 返回 | 证据类型 |
|---|---|---|---|
| `net_dns_lookup` | `namespace, from_pod, host` | resolved IPs / NXDOMAIN / SERVFAIL / timeout；快照后端没有 DNS 查询工具时返回 `UNAVAILABLE`（不生成证据） | `dns` |
| `net_get_dns_config` | `namespace, pod_or_deployment` | `dnsPolicy`、`dnsConfig.nameservers/searches/options` | `dns`（2026-12-05 起；原 `pod_state`。它是 raw registry 里唯一的 DNS 证据来源，见 `EVALUATION_V2_DESIGN.md` §4.6） |
| `net_get_dns_logs` | `namespace, query_name, since_seconds` | CoreDNS / 应用解析错误日志窗口 | `log` |
| `net_assess_dns` | `namespace, workload, host, port` | 确定性组合 dnsConfig + TCP + 日志：`DNS_MISCONFIGURED / DNS_SUSPECT / DNS_UNLIKELY / NO_DNS_FAULT` | `dns` |
| `net_check_tcp` | `namespace, from_pod, host, port` | connected / refused / timeout + latency | `connectivity` |
| `net_get_network_policies` | `namespace, pod_selector` | 选择该 Pod 的 policies（ingress/egress rules） | `network_policy` |
| `svc_get_service_dependencies` | `namespace, service` | 依赖边（共享只读） | `topology` |

说明：Cloud-OpsBench 没有独立的 DNS 查询工具，DNS 根因的证据来自 `dnsPolicy/dnsConfig`（`GetAppYAML`）+ `CheckServiceConnectivity` + 应用错误日志。因此 DNS Agent 必须能读 Pod/Deployment 的 DNS 配置，但不能读完整 Service 配置（避免与 Service Agent 重叠）。

禁止：`svc_get_service` / `svc_get_app_yaml`（配置判定交给 Service Agent）、`wl_get_logs`（应用日志交给 Backend；DNS 相关日志走 `net_get_dns_logs`）。

### 4.3 决策逻辑

1. `net_dns_lookup` 解析 target；
2. 失败：`net_get_dns_logs` 找 NXDOMAIN/SERVFAIL → `DNS_RESOLUTION_FAILURE`；
3. 解析成功：`net_check_tcp`；
4. 连接拒绝/超时：`net_get_network_policies`，用确定性 evaluator 判断是否 deny；
   - deny → `NETWORK_POLICY_DENY`；
   - 无 policy 但连接失败 → 记录 `connectivity` 证据，输出 `UNKNOWN`/转交；
5. 连接成功 → `NO_FAULT_FOUND_IN_DNS_NETWORK`。

### 4.4 NetworkPolicy 确定性 evaluator（`src/svc_pathfinder/tools/network.py`）

不调用 LLM，纯函数：

```python
def evaluate_ingress(
    policies: list[NetworkPolicy],
    backend_pod: PodRef,
    source: PodRef,
) -> PolicyDecision:
    # 1. 选择 backend 的 policies（podSelector 匹配）
    # 2. 若无 policy 选择 backend -> ALLOW（K8s 默认）
    # 3. 若 policyTypes 含 Ingress 且 ingress 为空 -> DENY ALL
    # 4. 否则逐条 ingress rule：from 为空 = 所有源；namespaceSelector/podSelector 组合
    # 5. ports 为空 = 所有端口；否则匹配 target port
    # 返回 ALLOW / DENY / NO_POLICY，并记录匹配到的 policy/rule 索引
```

输出必须带 `matched_policy`、`matched_rule_index`、`reason`，便于报告引用。

### 4.5 文件

```text
src/svc_pathfinder/specialists/dns_network.py
  - DNS_NETWORK_SPEC
  - DNS_NETWORK_PROMPT
  - build_dns_network_task(...)
  - postprocess_dns_network_result(...)
src/svc_pathfinder/tools/network.py
  - net_dns_lookup / net_get_dns_logs / net_check_tcp / net_get_network_policies
  - net_assess_dns (deterministic DNS assessment)
  - evaluate_ingress(...)
tests/test_specialists.py::TestDnsNetwork
  - test_dns_nxdomain_detected
  - test_dns_resolves_but_tcp_refused
  - test_netpol_deny_detected
  - test_netpol_allow_no_fault
  - test_forbidden_tool_call_blocked
tests/test_tools_network.py::TestEvaluateIngress
  - test_no_policy_allows
  - test_empty_ingress_denies_all
  - test_namespace_selector_allows
  - test_port_mismatch_denies
```

### 4.6 证据要求

| 根因 | 必需证据 |
|---|---|
| DNS failure | 解析失败结果 + CoreDNS 日志（NXDOMAIN/SERVFAIL）或明确 timeout |
| NetworkPolicy deny | 选择 backend 的 policy + 命中规则索引 + TCP 失败结果 |
| connectivity issue（非 policy） | TCP 结果 + 无 policy 选择 backend 的证据 |

---

## 5. Coordinator 与 Specialist 的接口

### 5.1 路由规则（确定性 + LLM 辅助）

```text
Incident
  ├── 有明确 target Service 且症状是“访问失败”
  │     → 先 Service Configuration（selector/port 是最常见根因）
  │     → 并行 Backend Workload（Pod readiness）
  │     → 若 Service/Backend 均正常 → DNS & Network
  ├── 症状是“DNS 解析失败/名字找不到”
  │     → 先 DNS & Network
  │     → 再 Service Configuration（确认 Service 存在）
  └── 症状不明确
        → Coordinator 先用只读 topology 工具缩小范围，再路由
```

- 最多 3 个 Specialist；不允许无限循环；
- 每个 Specialist 有独立 `RunBudget`（steps/tool calls/tokens/time）；
- 一个 Specialist 失败不取消其他；Coordinator 记录 `partial=true`；
- Coordinator 不能直接调用领域工具（除 topology/aggregate），避免绕过 Specialist。

### 5.2 汇总规则

1. 收集所有 `SpecialistResult`；
2. 证据按 `(kind, resource, timestamp, summary_hash)` 去重；
3. 冲突：同一资源同一时间窗出现互斥结论（如 “selector matches” vs “selector does not match”）→ 保留双方，标 `contradiction`；
4. 候选根因排序：证据数量 × 权威性 × 最近时间；
5. 交给 `Verifier` 做确定性检查，输出三态；
6. 生成 `DiagnosisReport`，附上 `investigation_trace`。

### 5.3 失败与降级

| 情况 | 行为 |
|---|---|
| 某 Specialist timeout | `status=PARTIAL`，记录缺失证据；报告最高只能 `PROBABLE` |
| 某 Specialist 工具全失败 | 同上；若关键证据缺失 → `INSUFFICIENT_EVIDENCE` |
| 两个 Specialist 结论冲突 | 保留冲突；`CONFIRMED` 降为 `PROBABLE` |
| 所有 Specialist 正常但无根因 | `NO_FAULT_FOUND` → 报告 `INSUFFICIENT_EVIDENCE` + 说明已排除项 |
| 模型输出非法 JSON | schema 重试一次；仍失败 → `INSUFFICIENT_EVIDENCE`，保留原始输出 artifact |

---

## 6. 实现顺序（Phase 2–3）

| 步骤 | 内容 | 验收 |
|---|---|---|
| S1 | `runtime/schema.py` + `tools/contracts.py` + `tools/registry.py` | schema/契约单测 |
| S2 | `runtime/loop.py` + `runtime/guardrails.py` | Loop 终止/预算/越权/超时单测 |
| S3 | `tools/service.py` + `tools/backends/fixture.py` | Service 工具单测 |
| S4 | `specialists/base.py` + `specialists/service_config.py` | Service Specialist 端到端（fixture） |
| S5 | `runtime/context.py` + `runtime/memory.py` | 压缩/记忆/handoff 单测 |
| S6 | `tools/workload.py` + `specialists/backend_workload.py` | Backend Specialist 单测 |
| S7 | `tools/network.py` + `specialists/dns_network.py` | DNS/Netpol Specialist 单测 |
| S8 | `orchestrator/coordinator.py` + `verifier.py` + `report.py` | 三态报告 + 部分失败 |
| S9 | `eval/` + 6 Pilot + 2 Fixture | 24 runs + 本地报告 |

每个步骤都必须有实际运行的测试证据（pytest 输出 / JSON 报告），不接受“代码已写”作为完成。
