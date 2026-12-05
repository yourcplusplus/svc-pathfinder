# Evidence Closure 口径校准

> 状态：**校准完成，等待口径确认。** 本轮不跑 Stage 1，不改 Grader 实现，不改 Agent 行为。
> **2026-12-05 更新**：Stage 1 主指标已改为 `diagnosis_success` + `team_evidence_coverage`（Grader 2.2，`EVALUATION_V2_DESIGN.md` §4.7）。本文的 `required_evidence_closure` 口径原样保留，作为引用质量指标；下文“Stage 1 主指标”的说法是当时的决定。
> 基线：分支 `grader-v2`，commit `bae72b5`；v1.4 冻结结果未修改。
> 输入：6 个 Regression + 8 个 Coverage 的 `process-label`；24 个 v1.4 run 的离线回放；`eval/grader_v2.py` 的当前映射。

---

## 0. 结论先行

1. **C3/C4 multi 的 Closure=0 不是 Grader bug**：Agent 很快定位到 port/protocol mismatch，Coordinator 因高置信度跳过 DNS Agent；`net_check_tcp` 不在 Service Agent 的 allowlist，Agent 取的是目标 Pod 日志而不是 frontend 症状日志。这是“效率优先早停”与“过程里程碑”的冲突。
2. **C5 single 的 Closure=0 是 Grader 映射 bug**：单 Agent 实际调用了 `net_check_tcp`、`wl_get_pod`、目标 Pod 日志和 app YAML，但：
   - pods milestone 的 runtime 映射漏了 `wl_get_pod`；
   - 日志 milestone 用 `service_name=ts-basic-service`，观测里是 Pod 名 `ts-basic-service-...`，当前精确名称匹配失败。
   - 模拟修正这两个映射后，C5 single 3 个 run 的 process closure 全部变为 1。
3. **v1.4 的 required_evidence_closure = 21/24**（完整 case manifest；C1 single 3 个 run 因缺 log 类证据为 0.75）；**minimal_evidence_closure = 24/24**；process_milestone_closure = 15/24（修正映射后 18/24，C3/C4 的 6 个 run 仍为 0）。
4. **采用口径 B（2026-12-04 确认）**：Stage 1 主指标用 `required_evidence_closure`；`minimal_evidence_closure` 辅助；`process_milestone_closure` 单独报告，不作为 Stage 1b 门槛。这样不会把“根因正确但早停”直接判成 0，同时保留过程差异的可见性。
5. 无论 A/B，**两个 Grader 映射 bug 都要先修**：pods 增加 `wl_get_pod`；日志/资源名称支持 service→Pod 前缀匹配。它们影响过程 closure，也影响 Coverage 的 DNS M0/M2。

---

## 1. 方法

### 1.1 数据

| 数据 | 来源 |
|---|---|
| 6 个 Regression 标签 | `refs/Cloud-OpsBench-pilot/process-label/<case_id>/milestone.json` |
| 8 个 Coverage 标签 | `refs/Cloud-OpsBench-labels/<system>/<n>/milestone.json` |
| 24 个 v1.4 run | `eval/results/pilot-v1.4/runs/*`；通过 `replay_observations` 对本地 snapshot 重放 |
| 工具映射 | `eval/grader_v2.py::runtime_tools_for_use`，benchmark tool → runtime tool |

### 1.2 两个 closure 定义

**process_milestone_closure（当前实现）**

```text
milestone 满足 = 存在一个 executed call，映射到 admissible tool，资源/参数兼容，
                 且 literal pattern 匹配（空 pattern 要求 SUCCESS）
process_milestone_closure = eval(process-label completion_formula, satisfied_milestones)
```

**required_evidence_closure（2026-12-04 确认，Stage 1 主指标）**

```text
required = case_manifest.required_evidence（完整 kinds 列表）
need     = Counter(kind for entry in required)
have     = Counter(kind for cited evidence in report.supporting_evidence + conflicting_evidence)
required_evidence_closure = 1  iff  for every kind: have[kind] >= need[kind]
required_evidence_coverage = matched_slots / total_slots
```

要点：

- **不与环境 `REQUIRED_EVIDENCE[root_cause]` 做交集**；case manifest 写什么就检查什么。
- 只有 case manifest 没有 `required_evidence` 时，才 fallback 到 `REQUIRED_EVIDENCE[root_cause]`。
- `minimal_evidence_closure` 始终使用 `REQUIRED_EVIDENCE[root_cause]`（每 kind 1 个），作为辅助，不替代主指标。
- 使用 **报告引用的证据**，不是 Agent 收集到的全部证据；保证结论有 citation。
- 只按 kind 计数，不按描述语义匹配；这是第一版的可计算上限，文档必须注明。
- 无 required evidence / 根因 UNKNOWN 时返回 null。

---

## 2. 6 个 Regression 的 milestone 与工具

### 2.1 标签清单

| Case | Root cause | Formula | Milestones（ID / role / label tools） |
|---|---|---|---|
| C1 `boutique/service/33` | selector | `all(M1, any(M2a, all(M2b,M2c)))` | M1 symptom / GetErrorLogs, CheckServiceConnectivity, GetResources(endpoints), DescribeResource(endpoints), GetRecentLogs；M2a app config / GetAppYAML；M2b service selector / GetResources(service), DescribeResource(service)；M2c backend labels / GetResources(deployment/pod), DescribeResource(deployment/pod) |
| C2 `boutique/service/37` | selector | 同 C1 | 同 C1 |
| C3 `boutique/service/13` | port | 同 C1 | M1 port symptom / CheckServiceConnectivity, GetErrorLogs, GetRecentLogs；M2a app config / GetAppYAML；M2b service port / GetResources(service/endpoints), DescribeResource(service/endpoints)；M2c backend containerPort / DescribeResource(deployment/pod/replicaset) |
| C4 `boutique/service/23` | protocol | 同 C1 | M1 protocol symptom / CheckServiceConnectivity, GetErrorLogs, GetRecentLogs；M2a app config / GetAppYAML；M2b service protocol / GetResources(service), DescribeResource(service/endpoints)；M2c backend protocol / DescribeResource(deployment/pod/replicaset) |
| C5 `trainticket/service/21` | DNS | `all(M0,M1,M2,M3)` | M0 pod health / GetResources(pods)；M1 business symptom / CheckServiceConnectivity, GetResources(endpoints), GetAlerts；M2 DNS context / GetErrorLogs, GetRecentLogs；M3 mechanism / GetAppYAML |
| C6 `boutique/service/18` | port | 同 C1 | M1 port symptom / CheckServiceConnectivity, DescribeResource(endpoints), GetErrorLogs, GetRecentLogs, GetResources(endpoints)；M2a app config / GetAppYAML；M2b service port / DescribeResource(service)；M2c backend containerPort / DescribeResource(deployment/pod/replicaset) |

### 2.2 24 个 v1.4 run 的结果

| Case | Arch | Runs | process closure | required closure | 未满足 milestone | 原因分类 |
|---|---|---:|---:|---:|---|---|
| C1 | multi | 3 | 3/3 | 3/3 | — | M1 由 endpoints 满足 |
| C1 | single | 3 | 3/3 | **0/3** | — | required 缺 log 类证据（coverage 0.75）；process 仍满足 |
| C2 | multi | 3 | 3/3 | 3/3 | — | 同上 |
| C3 | multi | 3 | **0/3** | 3/3 | M1 | 早停 / 工具归属 |
| C4 | multi | 3 | **0/3** | 3/3 | M1 | 早停 / 工具归属 |
| C5 | multi | 3 | 3/3 | 3/3 | — | M0/M2 由 list_pods/logs 满足 |
| C5 | single | 3 | **0/3 → 3/3** | 3/3 | M0, M2（修复前） | **Grader 映射 bug，已修** |
| C6 | multi | 3 | 3/3 | 3/3 | — | M1 由 endpoints 满足 |

汇总：

- **process_milestone_closure = 15/24 = 0.625（修复前）→ 18/24 = 0.750（修复后）**
- **required_evidence_closure = 21/24 = 0.875**（C1 single 3 个 run 为 0.75 coverage）
- **minimal_evidence_closure = 24/24 = 1.000**
- C5 single 3 个 run 修复后 process closure 恢复；C3/C4 仍为 0。

---

## 3. C3/C4/C5 的逐项诊断

### 3.1 C3/C4 multi：早停 + 工具归属

实际调用（C3 multi，C4 同构）：

```text
service_config: svc_get_service -> svc_list_endpoints -> svc_get_app_yaml -> svc_match_selector
backend_workload: wl_list_pods -> wl_get_pod -> wl_get_logs(目标 Pod) -> wl_check_readiness ...
（没有 dns_network；没有 net_check_tcp）
```

为什么 M1 不满足：

- C3/C4 的 M1 只接受：
  - `CheckServiceConnectivity`（映射 `net_check_tcp`），或
  - `GetErrorLogs` / `GetRecentLogs`，且 `service_name=frontend`（症状日志）。
- `net_check_tcp` 在 DNS Agent / Single Agent 的 allowlist 中，**不在 Service Agent 的 allowlist**。
- Coordinator 的 `_needs_dns` 只在 top finding 缺失、confidence < 0.8、或类别为 `ENDPOINTS_NOT_READY` / `UNKNOWN` 时才追加 DNS Agent；C3/C4 的 port/protocol finding 置信度高，因此 DNS Agent 被跳过。
- Agent 确实调用了 `wl_get_logs`，但查的是目标 Pod（productcatalogservice/adservice），不是 frontend；即使做 service→pod 名称归一化，也无法把目标 Pod 日志当成 frontend 症状日志。
- `net_check_tcp` 在 registry 中存在，因此**不是工具缺失**，是路由/早停导致没有执行症状取证。

结论：C3/C4 是 **Agent 行为/路由问题**。要严格满足 process-label，必须改 Specialist prompt 或 Coordinator 路由（Option A）；不改行为就只能用 Option B 的 required evidence closure 作为主指标。

### 3.2 C5 single：Grader 映射 bug

实际调用（single-c5-r1）：

```text
net_check_tcp(host=ts-basic-service, port=15680)   -> M1
wl_get_pod(ts-basic-service-76b4574cb-ttvb6)       -> 应满足 M0
wl_get_logs(pod=ts-basic-service-76b4574cb-ttvb6)  -> 应满足 M2
svc_get_app_yaml(ts-basic-service)                 -> M3
```

当前为什么 M0/M2 不满足：

| Milestone | 标签要求 | 当前匹配 | 问题 |
|---|---|---|---|
| M0 | `GetResources(pods)`，空 pattern | pods 族只映射 `svc_list_pods` / `wl_list_pods` | 漏了 `wl_get_pod` |
| M2 | `GetErrorLogs(service_name=ts-basic-service)`，空 pattern | 日志工具映射到 `wl_get_logs`，但名称集合精确比较 `ts-basic-service` vs `ts-basic-service-76b4574cb-ttvb6` | 需要 service→Pod 前缀归一化 |

模拟修正（只在分析脚本中，不改仓库代码）：

```text
pods 族加入 wl_get_pod
名称匹配使用 target_matches(observed, expected)（允许 Pod 名以 service 名为前缀）
```

结果：single-c5-r1 / r2 / r3 的 witness 均恢复为 `M0, M1, M2, M3`，process closure = 1。

结论：C5 single 的 Closure=0 **不是 Agent 早停**，是 Grader 映射缺陷。这个 bug 也会影响 Coverage 的 DNS M0（GetResources pods）和 M2（日志 service_name）。

### 3.3 为什么 C1/C2/C6 没有触发

它们的 M1 包含 `GetResources(endpoints)` / `DescribeResource(endpoints)` 的 admissible use。Service Agent 正常调用了 `svc_list_endpoints`，因此 M1 直接满足。C3/C4 的 M1 特意没有 endpoints use，只有 connectivity/logs，所以早停暴露出来。

---

## 4. 8 个 Coverage 的 milestone 与工具可用性

> 说明：Coverage 尚未跑 Stage 1，以下“当前 Agent 能否取到”是基于工具 allowlist + registry 映射的能力判断，不是实测结果。

### 4.1 标签清单

| Case | Root cause | Formula | Milestones（ID / role / label tools） |
|---|---|---|---|
| `boutique/34` | selector | `all(M1, any(M2a, all(M2b,M2c)))` | M1 symptom / logs, connectivity, endpoints；M2a app config / GetAppYAML；M2b service selector / service, endpoints；M2c backend labels / service, deployment, pod |
| `boutique/36` | selector | 同 34 | 同 34 |
| `boutique/16` | port | 同 34 | M1 port symptom / connectivity, logs；M2a app config；M2b service port / service；M2c backend containerPort / deployment, pod, **replicaset** |
| `boutique/9` | port | 同 34 | M1 port symptom / connectivity, logs；M2a；M2b service/endpoints；M2c deployment/pod/**replicaset** |
| `boutique/30` | protocol | 同 34 | M1 protocol symptom / connectivity, logs；M2a；M2b service；M2c deployment/pod/**replicaset** |
| `trainticket/20` | DNS | `all(M0,M1,M2,M3)` | M0 pod health / GetResources(pods)；M1 business symptom / CheckServiceConnectivity, GetResources(endpoints), **GetAlerts**；M2 DNS logs / GetErrorLogs, GetRecentLogs；M3 app yaml |
| `trainticket/35` | DNS | 同 20 | 同 20 |
| `trainticket/23` | DNS | 同 20 | 同 20 |

### 4.2 映射状态

| 标签工具 | runtime 映射 | 状态 |
|---|---|---|
| `CheckServiceConnectivity` | `net_check_tcp` | 可用（DNS/Single Agent） |
| `GetResources` / `DescribeResource` → service | `svc_get_service` | 可用 |
| `GetResources` / `DescribeResource` → endpoints | `svc_list_endpoints` | 可用 |
| `GetResources` / `DescribeResource` → pods | `svc_list_pods`, `wl_list_pods` | 可用，但**漏 `wl_get_pod`** |
| `GetResources` / `DescribeResource` → deployments | `svc_get_app_yaml`, `svc_list_pods`, `wl_list_pods` | 可用 |
| `GetResources` / `DescribeResource` → replicasets | — | **不支持**；Coverage 的 M2c 中出现，但 M2a 是替代路径 |
| `GetAppYAML` | `svc_get_app_yaml` | 可用 |
| `GetErrorLogs` / `GetRecentLogs` | `wl_get_logs`, `net_get_dns_logs` | 可用，但**service_name → Pod 名需要前缀归一化** |
| `GetAlerts` | — | **不在 registry**；DNS M1 中出现，但同 milestone 有 CheckServiceConnectivity/GetResources 替代 |
| `GetResources` → pods（DNS M0） | `svc_list_pods`, `wl_list_pods` | 可用；若 Agent 用 `wl_get_pod`，当前会漏判 |

### 4.3 风险分类

| 类型 | 涉及 | 影响 | 是否可用 Grader 修复 |
|---|---|---|---|
| 早停 / 工具归属 | Coverage port `16`, `9`；protocol `30` 的 M1 | process closure 可能 0，即使根因正确 | ❌ 需改 Agent/Coordinator（Option A）；Option B 下调为 process-only |
| pods 映射漏 `wl_get_pod` | DNS `20/35/23` M0；任何 DescribeResource(pod) | process closure 可能漏判 | ✅ 纯 Grader 映射修复 |
| service_name → Pod 名未归一化 | DNS `20/35/23` M2；任何 logs-by-service | process closure 可能漏判 | ✅ 名称匹配修复 |
| `GetAlerts` 不在 registry | DNS M1 | 不阻塞（有替代工具） | 不需要；记录为已知限制 |
| `replicasets` 不在 registry | port/protocol M2c | 不阻塞（M2a 替代路径） | 不需要；记录为已知限制 |

---

## 5. 两种口径

### 方案 A：严格 process milestone closure

- `process_milestone_closure` 作为 Stage 1 主指标（当前实现）。
- C3/C4 及 Coverage port/protocol M1 必须先完成症状取证；需要修改 Specialist prompt / Coordinator 路由：
  - 让 Service Agent 能调用 `net_check_tcp`（扩大 allowlist），或
  - Coordinator 在 port/protocol finding 后仍追加 DNS Agent 做 connectivity 检查，或
  - 让 Service Agent 读取 frontend 症状日志（需要新增按 service 查日志的工具/参数）。
- 改完必须重跑 v1.4 回放，确认 24 个旧 run 的 Task Success / Root Cause / Forbidden 不变。
- 优点：过程合规可严格度量；缺点：Runtime 行为变化，Stage 1 时间后移，且“早停但根因正确”会被判 0。

### 方案 B：required evidence closure + 单独 process milestone closure（已采用）

- Stage 1 主指标：`required_evidence_closure`（完整 case manifest；无 manifest 才 fallback）。
- 辅助指标：`minimal_evidence_closure`（`REQUIRED_EVIDENCE[root_cause]`）。
- 诊断指标：`process_milestone_closure`，单独报告，不参与 Stage 1b 门槛。
- v1.4 结果：
  - required_evidence_closure = **21/24**（C1 single 3 个 run 因缺 log 为 0.75）
  - minimal_evidence_closure = **24/24**
  - process_milestone_closure = **15/24**（修正映射后 **18/24**）
- 优点：
  - 不把“根因正确、证据充分、但没跑症状日志/connectivity”直接判 0；
  - 不需要改 Agent 行为，Stage 1 可继续；
  - 过程差异仍然可见，不会掩盖 C3/C4 的早停。
- 缺点：
  - required evidence closure 是 kind 级检查，不能证明症状调查完整；
  - 必须明确它不替代 process closure，不能声称“过程完全合规”。

### 决策

**2026-12-04 确认采用 B**，并执行两个纯 Grader 映射修复：

1. `_RESOURCE_FAMILY["pods"]` 加入 `wl_get_pod`；
2. milestone 名称匹配支持 `service_name` → Pod 前缀（用 `target_matches`，方向为 observed pod 以 expected service 为前缀）。

修复不需要改 Runtime，已把 C5 single 的假阴性消除；C3/C4 仍然是真实的 process 差异，交给 `process_milestone_closure` 报告。

---

## 6. 已执行 / 待执行的改动

| 文件 | 改动 | 状态 |
|---|---|---|
| `docs/GRADER_V2_DESIGN.md` | §4 增加三口径；§15 Stage 1b 主指标改为 `required_evidence_closure`；§17 记录本次校准决策 | done |
| `src/svc_pathfinder/eval/grader_v2.py` | 新增 `compute_required_evidence_closure`；保留 `compute_closure` 作为 `process_milestone_closure`；修 pods/名称映射；`grade_run_v2` / `grade_artifacts_v2` 同时输出三口径 | done |
| `src/svc_pathfinder/eval/fixture_grader.py` | Fixture 增加 `required_evidence_closure` alias；process 不适用 | done |
| `tests/test_grader_v2.py` | 新增 required closure 用例；C3-like（required=1/process=0）、C5-like（修映射后 process=1） | done |
| `tests/test_replay_v14.py` | 断言 required closure 21/24；process closure 18/24（修映射后） | done |
| `eval/replay/grader-v2/pilot-v1.4/` | 重新生成 `grade_v2.json` / `summary_v2.json` / `comparison.json` | done |
| `eval/cases/hard.json` | 每个 case 写 `required_evidence`；Stage 1 主指标使用它 | pending（commit 2） |
| `docs/CLOSURE_CALIBRATION.md` | 本文件保留为决策记录 | done |

不改：

- Agent prompt / Coordinator 路由（B 不做行为变化）；
- `pilot-v1.4` / `af06501`；
- Fixture GT 和 6 个 Fixture 的接受规则（除 closure 字段命名）。

---

## 7. Coverage Set 数据状态

- 原始数据只放 `refs/`，不入库。
- `/home/haoliang26/projects/refs/Cloud-OpsBench-hard` 已补齐：8/8 `tool_cache.json`、8/8 `k8s_states.json`、8/8 milestone、8/8 metadata。
- 仓库只提交：
  - `eval/cases/hard.json`（8 cases；required evidence / expected tools / forbidden / acceptable status）；
  - `eval/cases/hard.sha256`；
  - `eval/v2/hard_set_hashes.json`（每个 case 的 metadata/tool_cache/k8s_states/label sha256）。
- 不提交 `tool_cache.json` / `k8s_states.json` / 原始 snapshot。
- `hard.json` 已用 runner 的 `build_task` / `build_backend` 对 8 个 case 做静态加载校验；未跑模型、未跑 Stage 1。

---

## 8. 决策记录（2026-12-04 已确认）

1. **采用 B**。
2. `required_evidence_closure` 使用完整 `case.required_evidence` kinds（**不与** `REQUIRED_EVIDENCE` 做交集）；无 case manifest 时才 fallback。
3. 先修两个纯 Grader 映射 bug（pods→`wl_get_pod`、service→Pod 前缀），已修并重跑 v1.4 回放。
4. Stage 1b 门槛使用 `required_evidence_closure`；`process_milestone_closure` 只报告、不设门槛。
5. 继续完成 Coverage 数据拉取并生成 `eval/cases/hard.json`（commit 2）。

本轮结束后仍不跑 Stage 1 dry run；先在数据补齐后做 1 case × 3 Profiles dry run，再讨论 72 runs。

---

## 9. 修复与回放结果（2026-12-04，commit 1）

### 9.1 代码改动

- `_RESOURCE_FAMILY["pods"]` / `["pod"]` / `["po"]` 加入 `wl_get_pod`；
- milestone 名称匹配改为 `target_matches(observed, expected)`，支持 `service_name=ts-basic-service` 匹配 Pod `ts-basic-service-...`；
- 新增 `required_evidence_closure`、`required_evidence_coverage`、`minimal_evidence_closure`；
- `process_milestone_closure` 单独输出；`evidence_closure` 保留为 legacy alias。

### 9.2 v1.4 24-run 前后对比

| 指标 | before | after |
|---|---:|---:|
| process_milestone_closure | 15/24 | **18/24** |
| required_evidence_closure | n/a | **21/24** |
| minimal_evidence_closure | n/a | **24/24** |
| 旧指标（Task Success / Root Cause / Evidence Coverage） | 24/24 | **24/24，0 mismatch** |

- process closure 变化仅 `single-c5-r1/r2/r3`（0→1）；
- process closure 仍为 0：`multi-c3-r1/r2/r3`、`multi-c4-r1/r2/r3`（早停/工具归属，未改行为）；
- required closure 为 0：`single-c1-r1/r2/r3`（coverage 0.75，缺 log 类证据）；这是主指标的真实基线，不掩盖。

证据：

```text
eval/replay/grader-v2/closure_fix_comparison.json
eval/replay/grader-v2/pilot-v1.4/          # after
# before = commit c3a3b6f 的 eval/replay/grader-v2/pilot-v1.4/
eval/replay/fixtures-v2/comparison_before_after.json   # 6/6 → 6/6
```

### 9.3 测试

```text
$ .venv/bin/python -m pytest -q
113 passed
```

新增/更新：

- required closure：case manifest 优先、fallback、minimal 辅助；
- pods → `wl_get_pod`；
- service_name → Pod 前缀匹配；
- v1.4 回放断言：required 21/24、process 18/24、C5 single 修复后为 1、旧指标不变。

---

## 10. 附注：第二次校准（2026-12-05，Grader 2.1）

本节记录 §9 之后发生的三处口径变化。完整的规则在 `docs/GRADER_V2_DESIGN.md` §18，运行侧在 `docs/EVALUATION_V2_DESIGN.md`。

### 10.1 引用口径：required closure 只数 finding 引用的证据

§9 的 required = 21/24 是在“报告自动引用已收集证据”的口径下得到的。现在报告只引用 finding 的 `evidence_ids`。
v1.4 的 trace 没有 `cited_evidence_ids`，所以**不能**在新口径下重新回放出可比较的数字；v1.4 回放只用来验证
`UNAVAILABLE` 排除（结果不变：required 21/24，`eval/replay/grader-v2.1/pilot-v1.4/`），**不是重新基线**。
新口径下的第一批数字来自 dry run 与 18 次 smoke，正式数字来自 Stage 1。

在已提交的 dry-run 产物（`eval/replay/dry-run-v2/`，pilot C5 × 3 Profiles）上按新 Grader 重算，只作量级参考
（原始 run 文件已于 2026-12-05 移出仓库，只留 summary / manifest / grade；下表是当时的重算结果）：

| run | 旧口径 closure / efficiency | 严格引用 closure / efficiency |
|---|---|---|
| enhanced_single | 1 / 0.647 | 0 / 0.529 |
| full_multi | 1 / 0.750 | 0 / 0.375 |
| vanilla | 0 / 0.579 | 0 / 0.474 |

严格引用下 closure 为 0 的直接原因是 finding 没有引用 `dns` 证据；`full_multi` 里两位收集了证据的 Specialist 没有 finding。

### 10.2 `UNAVAILABLE` 排除

`net_dns_lookup` 在快照后端返回 `NO_TOOL`，v1.4 当时记为成功/NO_DATA 并生成了证据。现在它是 `UNAVAILABLE`，不生成证据；
回放时由它派生的证据被排除。对 v1.4 的 24 个 run：closure 全部不变，efficiency 只在 c5 的 6 个 run 下降（0.05–0.12）。

### 10.3 required kind 与工具能力：Vanilla 的 DNS 缺口

排除占位证据后，`dns` kind 只能由专业工具 `net_assess_dns` 产出，raw registry 没有它。
Coverage Set 的 3 个 DNS 案例都要求 `dns`，所以 Vanilla 的 required closure 上限是 5/8 = 0.625，低于 0.95 的门槛——
主指标对 Vanilla 失效。处理（用户 2026-12-05 决定）：

- `net_get_dns_config` 的 evidence kind 从 `pod_state` 改为 `dns`（dnsPolicy/dnsConfig 是 DNS 配置观测，工具在 raw registry 里）；
- `pod_state` 由 `svc_list_pods` / `wl_check_readiness` / `wl_get_pod` / `wl_list_pods` 提供，DNS Agent 不需要自己取；
- `net_dns_lookup` 的 `NO_TOOL` 保持 `UNAVAILABLE`，不恢复占位证据；不给 Vanilla 加专业工具；不降门槛、不换案例；
- Runner 开跑前对每个 (case, profile) 做可达性检查，上限低于门槛即 `UNREACHABLE`、禁止开跑。

冻结的 case manifest 没有改动（字节不变）。其中两段 description 与新口径不一致但不参与评分：
hard set 的 `pod_state` 写作 “Pod dnsPolicy and dnsConfig”，pilot C5 的 `dns` 写作 “DNS lookup or explicit no-DNS-tool note”。

