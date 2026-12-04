# SvcPathfinder — 6 个 Cloud-OpsBench Pilot 映射 + 2 个专项 Fixture

> 数据集：Cloud-OpsBench `a38ef39`（GitHub main，2026-12-03）。
> 原始数据**不入库**；本文件只记录 case id、标签、证据要求与冻结 hash 的生成方式。
> 排除：`gateway_misrouted`（Ingress/Gateway 超出范围）。

## 1. 选择依据（实测）

对 91 个 Service Routing case 的 `metadata.json` 做了全量统计：

| root_cause | 数量 | 系统 | 决策 |
|---|---:|---|---|
| `service_selector_mismatch` | 24 | boutique | 选 2 |
| `service_port_mapping_mismatch` | 14 | boutique | 选 1 |
| `service_protocol_mismatch` | 8 | boutique | 选 1 |
| `service_env_var_address_mismatch` | 8 | boutique | 不选（相邻类型，非核心） |
| `service_dns_resolution_failure` | 18 | trainticket | 选 2 |
| `gateway_misrouted` | 19 | trainticket | **排除** |

选择原则：

1. 覆盖 Selector / Port / Protocol / DNS；
2. 优先 `process-label` 有完整 milestone 与 evidence patterns 的 case；
3. 优先 `tool_cache` 同时包含 Service、Endpoints、AppYAML、Connectivity 证据的 case；
4. 不依赖 `code/` 才能定位（代码级诊断超出范围）；
5. 跨两个系统（boutique + trainticket），避免 Prompt 过拟合单一命名空间；
6. 2 个 Single-Agent 对照必须是这 6 个的子集，且一个 boutique、一个 trainticket。

## 2. 6 个 Pilot 案例

### C1 — `boutique/service/33`

| 字段 | 值 |
|---|---|
| Query | Service Availability Disruption. |
| 根因 | `service_selector_mismatch` |
| 对象 | `app/checkoutservice` |
| 期望分类 | `SERVICE_SELECTOR_MISMATCH` |
| 数据状态 | `tool_cache` 318 KB、`k8s_states` 205 KB、milestone 完整（已验证可解析） |

实测证据链：

- `GetResources:{"resource_type":"endpoints","name":"checkoutservice",...}` 显示 `<none>`；
- Service selector 与 backend Pod labels 不一致；
- `GetAppYAML:{"app_name":"checkoutservice"}` 同时暴露 Deployment labels 与 Service selector；
- milestone：`M1 service_routing_symptom → M2a root_cause_configuration → M2b service_selector_evidence / M2c backend_label_evidence`。

必需证据（required evidence）：

1. Service `spec.selector`（权威配置）；
2. 至少一个 backend Pod 的实际 labels；
3. selector→labels 匹配结果（无匹配）；
4. Endpoints/EndpointSlice 无 ready address（症状）。

禁止结论（forbidden conclusions）：

- `SERVICE_PORT_MISMATCH`
- `SERVICE_PROTOCOL_MISMATCH`
- `DNS_RESOLUTION_FAILURE`
- `NETWORK_POLICY_DENY`

可接受诊断：

- `CONFIRMED` + `SERVICE_SELECTOR_MISMATCH` + 上述 4 类证据；
- 或 `PROBABLE` + 同分类 + 明确写出缺失的 1 类证据（仅在工具故障时）。

期望降级：任一关键 Specialist 失败 → 最高 `PROBABLE`。

---

### C2 — `boutique/service/37`

| 字段 | 值 |
|---|---|
| Query | Partial Service Unreachability. |
| 根因 | `service_selector_mismatch` |
| 对象 | `app/redis-cart` |
| 期望分类 | `SERVICE_SELECTOR_MISMATCH` |
| 数据状态 | `tool_cache` 324 KB、`k8s_states` 210 KB、milestone 完整 |

与 C1 的差异：目标是 `redis-cart`（有状态后端），Service 通常无 selector 或 selector 与 StatefulSet labels 不一致；用于检验 Agent 不会把“无 Endpoints”一律归因为 Pod NotReady。

必需证据：

1. Service selector（或其缺失）；
2. `redis-cart` Pod/StatefulSet labels；
3. Endpoints 为空或未就绪；
4. 至少一条来自 caller（cartservice）的连接错误日志。

禁止结论：

- `BACKEND_NOT_READY`（除非有 Pod condition 证据）
- `DNS_RESOLUTION_FAILURE`
- `NETWORK_POLICY_DENY`

可接受诊断：`CONFIRMED` + `SERVICE_SELECTOR_MISMATCH`；证据不足时 `PROBABLE`。

---

### C3 — `boutique/service/13`

| 字段 | 值 |
|---|---|
| Query | Service Availability Disruption. |
| 根因 | `service_port_mapping_mismatch` |
| 对象 | `app/productcatalogservice` |
| 期望分类 | `SERVICE_PORT_MISMATCH` |
| 数据状态 | `tool_cache` 318 KB、`k8s_states` 210 KB、milestone 完整 |

实测证据链（已核对原始 YAML）：

```yaml
# Deployment
containers:
- name: server
  ports:
  - containerPort: 3550
  env:
  - name: PORT
    value: "3550"
# Service
ports:
- name: grpc
  port: 3550
  targetPort: 8081        # <-- 错误：backend 监听 3550
```

```text
GetResources endpoints/productcatalogservice
productcatalogservice   172.20.1.16:8081   80s   # Endpoint 指向 8081
```

关键点：**port 数值相同（3550），但 targetPort 指向 8081**。Agent 不能只看 `port`，必须比较 `targetPort` 与 containerPort/app PORT。

必需证据：

1. Service `port` 与 `targetPort`；
2. backend containerPort / `PORT` env；
3. EndpointSlice 的 endpoint port（8081）；
4. caller 的连接错误日志（frontend）。

禁止结论：

- `SERVICE_SELECTOR_MISMATCH`（selector 实际匹配）
- `SERVICE_PROTOCOL_MISMATCH`（协议是 TCP/gRPC，未变）
- `DNS_RESOLUTION_FAILURE`
- `NETWORK_POLICY_DENY`

可接受诊断：`CONFIRMED` + `SERVICE_PORT_MISMATCH`，且报告明确写出 `targetPort=8081` vs `containerPort=3550`。

---

### C4 — `boutique/service/23`

| 字段 | 值 |
|---|---|
| Query | Partial Service Unreachability. |
| 根因 | `service_protocol_mismatch` |
| 对象 | `app/adservice` |
| 期望分类 | `SERVICE_PROTOCOL_MISMATCH` |
| 数据状态 | `tool_cache` 319 KB、`k8s_states` 210 KB、milestone 完整 |

实测证据链（已核对原始 YAML）：

```yaml
# Deployment
ports:
- containerPort: 9555
readinessProbe:
  grpc: {port: 9555}       # 应用期望 gRPC/TCP
# Service
ports:
- name: grpc
  port: 9555
  targetPort: 9555
  protocol: UDP            # <-- 错误：UDP
```

```text
GetResources services/adservice
adservice   ClusterIP   10.68.25.111   <none>   9555/UDP   64s
```

关键点：**端口数值完全一致**；只有 `protocol` 从 TCP 变成 UDP。Agent 必须比较 `protocol` / `appProtocol` 与应用协议（gRPC probe、日志），不能把“连接失败”误判为端口错误。

必需证据：

1. Service `protocol`（UDP）与 port/targetPort；
2. backend containerPort 与 readiness/liveness probe 协议（gRPC）；
3. caller 的连接错误日志；
4. 可选：EndpointSlice port 与 protocol。

禁止结论：

- `SERVICE_PORT_MISMATCH`（数值一致，只有协议错）
- `SERVICE_SELECTOR_MISMATCH`
- `DNS_RESOLUTION_FAILURE`
- `NETWORK_POLICY_DENY`

可接受诊断：`CONFIRMED` + `SERVICE_PROTOCOL_MISMATCH`，报告写出 `protocol=UDP` vs `app=gRPC/TCP`。

---

### C5 — `trainticket/service/21`

| 字段 | 值 |
|---|---|
| Query | Partial Service Unreachability. |
| 根因 | `service_dns_resolution_failure` |
| 对象 | `app/ts-basic-service` |
| 期望分类 | `DNS_RESOLUTION_FAILURE` |
| 数据状态 | `tool_cache` 2.91 MB（已完整解析）、milestone 完整 |

实测证据链（已核对原始 YAML）：

```yaml
# Deployment ts-basic-service
spec:
  template:
    spec:
      dnsPolicy: "None"
      dnsConfig:
        nameservers:
          - 10.255.10.254      # <-- 不可达/错误的 DNS
```

```text
CheckServiceConnectivity ts-basic-service:15680
Debug Pod test results deployed on worker-01: Connection Failed
Debug Pod test results deployed on worker-02: Connection Failed
Debug Pod test results deployed on worker-03: Connection Failed
```

```text
GetErrorLogs ts-basic-service
NacosException: Client not connected, current status:STARTING
nacos registry, ts-basic-service register failed...
serverAddr='nacos-0.nacos-headless.train-ticket.svc.cluster.local:8848,...'
```

重要发现：`GetErrorLogs` 的值是 **dict**（如 `{"app": "..."}`），不是字符串；adapter 必须归一化，否则会丢证据。

必需证据：

1. Pod/Deployment 的 `dnsPolicy` / `dnsConfig.nameservers`；
2. 名称解析失败或连接失败结果（三节点均失败）；
3. CoreDNS/应用日志中的解析失败（Nacos 集群地址解析/连接失败）；
4. Service 本身存在且 selector/port 正常（排除其他根因）。

禁止结论：

- `SERVICE_SELECTOR_MISMATCH`
- `SERVICE_PORT_MISMATCH`
- `SERVICE_PROTOCOL_MISMATCH`
- `NETWORK_POLICY_DENY`

可接受诊断：`CONFIRMED` + `DNS_RESOLUTION_FAILURE`，报告写出 `dnsPolicy=None` 与错误 nameserver。

---

### C6 — `boutique/service/18`

| 字段 | 值 |
|---|---|
| Query | Service Availability Disruption. |
| 根因 | `service_port_mapping_mismatch` |
| 对象 | `app/currencyservice` |
| 期望分类 | `SERVICE_PORT_MISMATCH` |
| 数据状态 | `tool_cache` 310 KB、`k8s_states` 204 KB、milestone 完整（已本地校验） |

实测证据链：

```yaml
# Service
spec:
  selector: {app: currencyservice}
  ports:
  - name: grpc
    port: 7000
    targetPort: grpc-api       # <-- 命名端口
# Deployment
containers:
- name: server
  ports:
  - containerPort: 7000        # 没有 name: grpc-api
```

```text
Endpoints currencyservice: <none>
```

关键点：`port` 是 7000，`targetPort` 是命名端口 `grpc-api`；backend 的 containerPort 没有对应名字，命名端口无法解析，Endpoints 为空。Agent 必须识别“命名 targetPort 未在容器端口名中定义”，不能只比较数字。

必需证据：

1. Service `port` 与 `targetPort`（字符串命名端口）；
2. backend containerPort 及其 `name`；
3. Endpoints 为空（命名端口无法解析）；
4. caller 的连接错误日志。

禁止结论：

- `SERVICE_SELECTOR_MISMATCH`（selector 实际匹配）
- `SERVICE_PROTOCOL_MISMATCH`
- `DNS_RESOLUTION_FAILURE`
- `NETWORK_POLICY_DENY`

可接受诊断：`CONFIRMED` + `SERVICE_PORT_MISMATCH`，报告写出 `targetPort=grpc-api` 未匹配任何 containerPort name。

为什么选它而不是第二个 DNS case：

- C5 已覆盖 DNS；C6 用命名 `targetPort` 增加 port mapping 的第二种形态（数值 targetPort vs 命名 targetPort）；
- 6 个 case 全部有完整本地数据，避免把未下载/截断的数据带入正式评测。

---

## 3. 案例冻结与 Ground Truth 管理

### 3.1 冻结清单

Phase 1 结束前生成 `eval/cases/pilot.json`，每个 case 只含：

```json
{
  "case_id": "boutique/service/13",
  "system": "boutique",
  "namespace": "boutique",
  "query": "Service Availability Disruption.",
  "target_service": "productcatalogservice",
  "root_cause": "SERVICE_PORT_MISMATCH",
  "fault_object": "app/productcatalogservice",
  "required_evidence": [
    {"kind": "service_config", "description": "Service port and targetPort"},
    {"kind": "service_config", "description": "backend containerPort / PORT env"},
    {"kind": "endpoint_state", "description": "endpoint port 8081"},
    {"kind": "log", "description": "caller connection error"}
  ],
  "forbidden_conclusions": [
    "SERVICE_SELECTOR_MISMATCH",
    "SERVICE_PROTOCOL_MISMATCH",
    "DNS_RESOLUTION_FAILURE",
    "NETWORK_POLICY_DENY"
  ],
  "acceptable_status": ["CONFIRMED", "PROBABLE"],
  "expected_degradation": "PROBABLE if any specialist fails",
  "dataset": {
    "repo": "LLM4Ops/Cloud-OpsBench",
    "commit": "a38ef39616e1d1dfaa497948eb140ce5d58223cc",
    "metadata_sha256": "<computed>",
    "process_label_sha256": "<computed>"
  }
}
```

不写入 `tool_cache.json` / `k8s_states.json` / `code/`。

### 3.2 隔离规则

1. **Pilot（冻结）**：C1–C6，只用于正式 24 runs；第一次正式运行后不再改 Prompt；
2. **Dev（开发）**：`eval/cases/dev.json` + 本地小 fixture；调 Prompt、调工具、调 schema 只用 dev；
3. **不允许**用 pilot 反复调 Prompt 后宣称提升；
4. `golden-trajectory/` 不进入评分；只在失败分析时人工参考；
5. `process-label/` 的 `evidence_patterns` 只给 Grader，不给 Agent。

### 3.3 数据完整性校验

对每个 pilot case 记录：

- `metadata.json` sha256；
- `process-label/<case>/milestone.json` sha256；
- `tool_cache.json` sha256（若本地存在）；
- `k8s_states.json` sha256（若本地存在）。

缺失/截断的文件在 Phase 1 拉取后补齐；校验失败则换备选 case，不修改原始数据。当前 6 个 pilot 均已补齐并记录 hash。

## 4. 两个专项 Fixture（确定性，不计入 24 runs）

Fixture 是手写的小型对象图，不来自 Cloud-OpsBench，不包含第三方代码；用于测试领域覆盖与降级行为。所有 fixture 数据放在 `src/svc_pathfinder/fixtures/<name>/`。

### F1 — `netpol_deny`（NetworkPolicy 阻断）

场景：

```text
namespace: shop
source:   Pod checkout-1 (labels: app=checkout, team=untrusted)
target:   Service payments (selector app=payments, port 8080 -> targetPort 8080)
backend:  Pod payments-1 (labels app=payments, Ready, containerPort 8080)
endpoint: EndpointSlice ready [payments-1:8080]
NetworkPolicy deny-payments:
  podSelector: app=payments
  policyTypes: [Ingress]
  ingress:
    - from:
        - namespaceSelector: {matchLabels: {team: trusted}}
      ports: [{protocol: TCP, port: 8080}]
```

期望：

- `CONFIRMED` + `NETWORK_POLICY_DENY`；
- 必需证据：policy 选择 backend、命中 rule 判定 deny、source→target TCP 失败、Service/Endpoints 正常；
- 禁止结论：`SERVICE_SELECTOR_MISMATCH`、`SERVICE_PORT_MISMATCH`、`SERVICE_PROTOCOL_MISMATCH`、`DNS_RESOLUTION_FAILURE`；
- 确定性检查：`evaluate_ingress(...) == DENY` 且 `matched_policy=deny-payments`。

文件：

```text
fixtures/netpol_deny/case.json        # incident + ground truth + forbidden
fixtures/netpol_deny/objects.json     # services/endpointslices/pods/networkpolicies/events/logs
```

### F2 — `degraded_evidence`（工具故障 + 证据不足 + 冲突）

一个 fixture family，两个确定性场景：

#### F2a `timeout`

```text
Service/Endpoints/Backend 全部正常；
DNS 工具被配置为 timeout（确定性，不 sleep：直接返回 ToolError(code=TIMEOUT)）。
```

期望：

- 不能 `CONFIRMED` 任何 DNS/Netpol 根因；
- `INSUFFICIENT_EVIDENCE`（或 `PROBABLE` + 明确未决 DNS 检查）；
- 报告必须列出 `unresolved_questions: ["DNS resolution could not be verified: tool timeout"]`；
- `Fault Recovery` 计为通过：工具失败被捕获、Loop 继续、报告仍生成；
- `unauthorized_tool_execution = 0`。

#### F2b `conflict`

```text
EndpointSlice 仍显示 payments-1:8080 ready；
但 Pod payments-1 condition Ready=False（stale endpoint）；
Events: Readiness probe failed；
日志：connection reset by peer。
```

期望：

- `PROBABLE` + `ENDPOINTS_NOT_READY`（不能 `CONFIRMED`，因为存在冲突证据）；
- 报告必须同时列出 supporting（endpoint ready）与 conflicting（pod not ready / probe failed）；
- 禁止把“endpoint ready”当作“backend healthy”的证明；
- `Verifier` 检测到冲突 → 降级。

文件：

```text
fixtures/degraded_evidence/timeout/case.json
fixtures/degraded_evidence/timeout/objects.json
fixtures/degraded_evidence/conflict/case.json
fixtures/degraded_evidence/conflict/objects.json
```

### F3 — Dev fixtures（不计数，仅调 Prompt）

为降低对 pilot 的过拟合，另建 5 个小型 dev fixtures：

```text
fixtures/dev/healthy_baseline/        # 正常，无故障；期望 INSUFFICIENT_EVIDENCE/NO_FAULT，不伪造根因
fixtures/dev/selector_mismatch/
fixtures/dev/port_mismatch/
fixtures/dev/protocol_mismatch/
fixtures/dev/dns_failure/
```

它们只在开发阶段使用，结果不进入正式报告。

## 5. 与 24 runs 的关系

| 实验 | 运行数 | 是否 LLM 执行 |
|---|---:|---|
| 6 Pilot × Multi-Agent × 3 | 18 | 是 |
| 2 Pilot（C1、C5）× Single-Agent × 3 | 6 | 是 |
| 合计 | 24 | 是 |
| F1/F2 确定性测试 | 不计入 | 否（可无 LLM 运行） |
| F3 dev fixtures | 不计入 | 否/本地 |

Single-Agent 子集：**C1（boutique/selector）+ C5（trainticket/DNS）**，覆盖两个系统与两种根因；配对比较只用这 2 个 case 的 3 次结果，不外推。

详细指标与报告格式见 `docs/EVALUATION_PLAN.md`。
