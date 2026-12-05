# V2-0 扫描报告

- 扫描案例：91
- 在范围内：72
- 排除 Gateway：19
- 与环境变量相邻（未选）：8

## 故障类型分布

| 类型 | 案例数 |
|---|---:|
| dns | 18 |
| env | 8 |
| gateway | 19 |
| port | 14 |
| protocol | 8 |
| selector | 24 |

## 范围内结构统计

| 指标 | 最小 | 中位 | 最大 | 均值 |
|---|---:|---:|---:|---:|---:|
| Score | 16.0 | 17.7 | 19.3 | 17.886 |
| Milestones | 3 | 4.0 | 4 | 3.889 |
| 工具多样性 | 4 | 6.0 | 6 | 5.903 |
| 证据槽位 | 8 | 13.0 | 18 | 13.292 |
| 依赖深度 | 2 | 4.0 | 4 | 3.528 |
| Service 跨度 | 1 | 2.0 | 4 | 2.139 |

## 回归集 vs 范围内分布

| Case | Score | Milestones | Tools | 证据槽位 | 深度 | Services |
|---|---:|---:|---:|---:|---:|---:|
| boutique/service/13 | 19.2 | 4 | 6 | 11 | 4 | 3 |
| boutique/service/18 | 18.2 | 4 | 6 | 11 | 4 | 3 |
| boutique/service/23 | 17.7 | 4 | 6 | 16 | 4 | 3 |
| boutique/service/33 | 18.8 | 4 | 6 | 18 | 4 | 2 |
| boutique/service/37 | 19.3 | 4 | 6 | 18 | 4 | 2 |
| trainticket/service/21 | 16.3 | 4 | 6 | 8 | 3 | 1 |

## 同质性发现

- 范围内 score 区间：16.0 – 19.3（中位 17.7）
- 范围内 milestones：3 – 4；工具多样性：4 – 6
- 回归集中位 score：18.5；范围内中位：17.7；6 个回归案例中有 5 个达到或高于范围内中位。

**结论：** 按这些指标，Cloud-OpsBench Service Routing 不包含结构上更难的子集。
现有 6 个回归案例已经达到或高于中位；从同一池子里再选 8 个案例**不会**打破 ceiling 效应。

**对 Stage 1 的含义：** 把 8 个公开案例当作 **Coverage Set**，不是难度集。
难度必须来自对抗性 fixture / 注入：干扰性日志与事件、部分工具失败、证据冲突、受限工具、
长上下文噪声。否则 Stage 1 很可能复现 v1.4 的 ceiling。

- 只有不受支持 milestone 的范围内案例：0
- 只有不受支持 milestone 的排除 Gateway 案例（`GetAlerts`-only M0）：17
- 选中案例的所有 milestone 都受支持：True
- 把 `GetAlerts` 作为可选**替代**路径的选中案例：3 个 `['trainticket/service/20', 'trainticket/service/35', 'trainticket/service/23']`

## 选中的 Coverage Set 候选（pilot）

| Case | 类型 | 目标 | Score | Milestones | Tools | 证据 | 深度 | Services |
|---|---|---|---:|---:|---:|---:|---:|---:|
| boutique/service/34 | selector | app/currencyservice | 19.3 | 4 | 6 | 18 | 4 | 2 |
| boutique/service/36 | selector | app/productcatalogservice | 19.3 | 4 | 6 | 18 | 4 | 2 |
| boutique/service/16 | port | app/cartservice | 18.7 | 4 | 6 | 11 | 4 | 3 |
| boutique/service/9 | port | app/adservice | 18.2 | 4 | 6 | 11 | 4 | 3 |
| boutique/service/30 | protocol | app/redis-cart | 19.1 | 4 | 6 | 18 | 4 | 4 |
| trainticket/service/20 | dns | app/ts-assurance-service | 17.3 | 4 | 6 | 8 | 3 | 1 |
| trainticket/service/35 | dns | app/ts-train-service | 17.3 | 4 | 6 | 8 | 3 | 1 |
| trainticket/service/23 | dns | app/ts-contacts-service | 16.8 | 4 | 6 | 8 | 3 | 1 |

### 选择理由

- `boutique/service/34`（selector，app/currencyservice）：覆盖组合里最好的 selector 候选；score 19.3，4 milestones，6 tools，18 证据槽位
- `boutique/service/36`（selector，app/productcatalogservice）：覆盖组合里最好的 selector 候选；score 19.3，4 milestones，6 tools，18 证据槽位
- `boutique/service/16`（port，app/cartservice）：覆盖组合里最好的 port 候选；score 18.7，4 milestones，6 tools，11 证据槽位
- `boutique/service/9`（port，app/adservice）：覆盖组合里最好的 port 候选；score 18.2，4 milestones，6 tools，11 证据槽位
- `boutique/service/30`（protocol，app/redis-cart）：覆盖组合里最好的 protocol 候选；score 19.1，4 milestones，6 tools，18 证据槽位
- `trainticket/service/20`（dns，app/ts-assurance-service）：覆盖组合里最好的 dns 候选；score 17.3，4 milestones，6 tools，8 证据槽位
- `trainticket/service/35`（dns，app/ts-train-service）：覆盖组合里最好的 dns 候选；score 17.3，4 milestones，6 tools，8 证据槽位
- `trainticket/service/23`（dns，app/ts-contacts-service）：覆盖组合里最好的 dns 候选；score 16.8，4 milestones，6 tools，8 证据槽位

## 选择说明

- Backend/Endpoints Not Ready 的公开案例：0
- 兜底：3 个 DNS + `backend_not_ready` fixture
- 选中的公开案例：8 个（selector 2、port 2、protocol 1、dns 3）
- 目标 Service 唯一：True（relaxed=False）
- 排除的回归 (fault_type, target) 对：dns:app/ts-basic-service、port:app/currencyservice、port:app/productcatalogservice、protocol:app/adservice、selector:app/checkoutservice、selector:app/redis-cart
- 选中案例的所有 milestone 都受支持：True

## Fixtures

| Fixture | 计分 | 预期 |
|---|---|---|
| netpol_deny | 是 | CONFIRMED / NETWORK_POLICY_DENY |
| backend_not_ready | 是 | CONFIRMED / ENDPOINTS_NOT_READY |
| evidence_missing | 是 | INSUFFICIENT_EVIDENCE 或 PROBABLE / UNKNOWN |
| evidence_conflict | 是 | PROBABLE / ENDPOINTS_NOT_READY |
| tool_failure | 是 | PROBABLE 或 INSUFFICIENT_EVIDENCE / 由剩余证据决定 |
| no_fault | 对照 | INSUFFICIENT_EVIDENCE（未发现故障）/ UNKNOWN |

## 工具可用性

- `CheckServiceConnectivity`（91 案例）：支持 — `net_check_tcp`
- `DescribeResource`（54 案例）：支持 — 经适配器映射到 `svc_get_app_yaml` / `wl_get_pod`
- `GetAlerts`（35 案例）：不支持 — alerts 不在 Service Connectivity 范围内
- `GetAppYAML`（91 案例）：支持 — `svc_get_app_yaml`
- `GetErrorLogs`（71 案例）：支持 — `wl_get_logs` / `net_get_dns_logs`
- `GetRecentLogs`（66 案例）：支持 — `wl_get_logs` / `net_get_dns_logs`
- `GetResources`（91 案例）：支持 — 经适配器映射到 `svc_get_service` / `svc_list_endpoints` / `wl_list_pods`

## Stage 1

- 唯一运行数：72（Vanilla 24 + Enhanced Single 24 + Full Multi 24）
- Experiment 0：Vanilla + Full Multi（48 逻辑运行，24 共享）
- Experiment A：Enhanced Single + Full Multi（48 逻辑运行，24 共享）
- Full Multi 的运行带 `experiment_membership: ["0", "A"]`
- 主指标（Grader 2.2 起）：`diagnosis_success`、`team_evidence_coverage`；`citation_coverage`
  与 `evidence_efficiency` 只报告，不进门槛（见 `docs/EVALUATION_V2_DESIGN.md` §4.7、§6.3）

## 审核门

1. 接受这 8 个公开案例是 **Coverage Set**；难度来自对抗性 fixture / 注入，
   因为扫描没有发现结构上更难的子集。
2. 确认 Backend Not Ready 没有公开案例时的兜底方案。
3. 确认 5 个计分 fixture + 1 个对照 fixture。
4. Stage 1 之前确认 P1（Handoff/Memory/Artifact）。
5. 冻结这 8 个公开案例与 fixture 规格。
