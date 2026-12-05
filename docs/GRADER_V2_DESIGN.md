# SvcPathfinder — Grader V2 Design

> 状态：**定稿 v1.0（2026-12-04），6 个审核口径已冻结；Grader V2/Fixture/回放已实现，Stage 1 未启动。**
> 本轮只做设计：未改 Runtime/Grader 代码，未跑 Stage 1，未覆盖 `pilot-v1.4` / `af06501`。
> 设计输入：`eval/grader.py`、`runtime/schema.py`、`runtime/loop.py`、`orchestrator/report.py`、
> `eval/results/pilot-v1.4/`、`eval/v2/fixture_specs.json`、本地 `process-label/milestone.json`。
> 基线：HEAD `0557a56`，工作树 clean；`90 passed`；badcase `ok=true`。
> **修订 2.1（2026-12-05）**：第二次校准，见 §18。引用口径、`UNAVAILABLE` 拆分、退化指标、未舍入门槛与 INFRA 处理以 §18 为准；`eval/replay/grader-v2.1/pilot-v1.4/` 是对应的回放。
> **修订 2.2（2026-12-05）**：诊断成功与证据覆盖分离，见 §19；主指标与门槛以 §19 为准。`eval/replay/grader-v2.2/pilot-v1.4/` 是对应的回放。

---

## 0. 审计输入与已知缺口

### 0.1 启动校验

| 检查 | 结果 |
|---|---|
| `git status` | clean |
| HEAD | `0557a56 docs: align 2.0 baseline with implemented P1/B1` |
| `pytest -q` | 90 passed |
| `badcase.py verify` | `{"ok": true, "errors": []}` |

### 0.2 文档残留漂移（以仓库为准，不在本轮修）

1. `docs/EVALUATION_V2_DESIGN.md §3.4` 仍写 V2-0“**未完成**”，与头部、§11、`eval/v2/*` 和 commit `41cbc89` 矛盾。
2. 同文件 §8.6.6 仍写 BC-008“必须补确定性回归测试”；仓库中已有 `tests/test_target_port.py::test_dns_prompt_prioritizes_assessment_and_target_port`，BC-008 仍应保持 **FIXED**，不是 VERIFIED。
3. 同文件 §2.2 的“结构化 HandoffPacket（完整实现后）”表述已过期；P1-1 已实现。
4. `docs/EVALUATION_V2_DESIGN.md §3.4` 与 §11 的过时段落属于同一类漂移，建议在 2.0 文档对齐补丁中处理；本轮不动。

### 0.3 数据与代码前置缺口

这些不阻塞 Grader V2 纯函数设计与单测，但影响 Stage 1：

| 缺口 | 事实 | 影响 |
|---|---|---|
| Coverage Set 原始数据 | `refs/Cloud-OpsBench-labels/` 只有标签；`refs/Cloud-OpsBench-hard/` 已补齐 8/8 `tool_cache.json`、8/8 `k8s_states.json`、8/8 milestone（本地，不入库） | 已解决 Stage 1 数据前置；原始数据不提交 |
| Coverage Set case manifest | `eval/cases/hard.json` 已生成并冻结（8 cases，含 required_evidence/expected_tools/forbidden/acceptable_status），sha256 在 `eval/cases/hard.sha256` | 已解决 Stage 1 manifest 前置 |
| v1.4 的 Handoff/Context 取证 | v1.4 运行早于 P1 与 V2 埋点；trace 只有 `llm_call` / `evidence` / `run_end`，没有 `handoff` / `context_snapshot` 事件 | v1.4 回放只能计算 Closure/Efficiency/Joint RCA/Unsupported/Memory Recall；Handoff/Context Retention 为 null，不作为 v1.4 回放失败 |
| `Evidence.supports/contradicts` | 现有工具从未写入这两个字段（`grep` 无生产代码赋值） | V2 的支持性判断必须基于 **evidence kind + resource**，不能依赖 `supports`；conflict fixture 需要 fixture 层显式注入 `contradicts` |
| E2E latency | 现有 `grade.json.runtime.duration_ms` 是 specialist `wall_clock_ms` 的最大值，不是端到端时间 | V2 的 `e2e_latency_ms` 需要 runner 记录 coordinator 起止时间；不改变旧字段 |

---

## 1. 目标与非目标

### 1.1 目标

1. 在不改变 `pilot-v1.4` 历史结果的前提下，为 Stage 1 提供可计算、可复现、确定性的 V2 指标。
2. 指标只回答四类问题：
   - 诊断是否正确且证据闭合；
   - 证据获取是否高效；
   - 结论是否有确定性证据支撑（不是 LLM 语义判断）；
   - 在证据不足/冲突/工具失败时是否正确 abstain、是否正确降级。
3. 与现有 `eval/grader.py` 保持**加法兼容**：旧字段不变，新字段独立。

### 1.2 非目标

- 不做 LLM-as-judge；不评估解释文本的语义真值。
- 不修改 `pilot-v1.4`、`af06501`、冻结评测集或 Fixture 规格。
- 不在本设计内实现代码、不跑 Stage 1 72 runs、不接 Langfuse。
- 不把 Fixture 结果混入公开案例成功率。
- 不引入数据库、服务、Dashboard。

### 1.3 规范性用语

- **MUST**：实现和验收必须满足。
- **SHOULD**：默认满足，偏离必须写明原因。
- **MAY**：可选诊断字段，不参与 Stage 1b 门槛。

---

## 2. 评分输入与运行产物

### 2.1 现有运行产物

每个 run 目录当前包含：

```text
report.json      DiagnosisReport（含 root_cause / supporting_evidence / investigation_trace）
grade.json       现有 V1 grader 输出（domain + runtime）
trace.jsonl      SessionMemory 事件（run_start / llm_call / evidence / report / ...）
```

### 2.2 标签输入

| 输入 | 位置 | 用途 |
|---|---|---|
| 公开案例标签 | `process-label/<case_id>/milestone.json` | `milestones[].admissible_tool_uses` + `completion_formula` |
| case manifest | `eval/cases/pilot.json`（v1.4）；`eval/cases/hard.json`（Stage 1，待建） | 根因、required evidence、forbidden、acceptable status |
| Fixture 规格 | `eval/v2/fixture_specs.json` | Fixture GT / 可接受状态 / 禁止项 |
| Fixture 规则代码 | `eval/fixture_grader.py`（待实现） | 规则的权威实现；JSON 只提供数据 |

### 2.3 评分所需的新观测记录（设计）

`ToolCallRecord` 目前有 `tool/arguments/status/executed/evidence_ids`，但没有原始输出。Evidence Closure 的 `evidence_patterns` 需要原始输出。设计两种来源：

1. **新 run（Stage 1）**：Runner MUST 为每个 executed call 生成 `ToolObservation`，写入 trace（或独立 `observations.jsonl`）：
   ```text
   ToolObservation:
     call_index, agent, tool, arguments, status, executed,
     evidence_ids, output_text, output_sha256, output_available
   ```
   `output_text` = `json.dumps({"summary": result.summary, "data": result.data}, ensure_ascii=False, default=str, sort_keys=True)`。
   大于 50 KiB 时只存 `artifact_ref` + sha256；Grader 按需读取。此规则复用 P1-3 的 artifact 机制。
2. **v1.4 离线回放**：从 `report.investigation_trace` 重建工具调用，再用本地 snapshot 确定性重放（见 §13）。v1.4 不需要也不允许改写。

### 2.4 输入不可变性与哈希

- `process-label` 的 `milestone.json` SHA256 写入 manifest V2。
- `eval/v2/fixture_specs.json` 与 `eval/fixture_grader.py` 的 hash 写入 fixture manifest。
- Grader 只读这些输入；Grading 不得把 label 暴露给 Agent。

---

## 3. 指标总表

| 指标 | 类型 | 适用对象 | 分母 | null 规则 | 用途 |
|---|---|---|---|---|---|
| `required_evidence_closure` | 0/1 | 有 case manifest `required_evidence` 的公开案例 | 每个 run 的 cited evidence kind counts | 无 manifest 且无根因时 null | **Stage 1 主指标** |
| `minimal_evidence_closure` | 0/1 | 有已知根因的 run | `REQUIRED_EVIDENCE[root_cause]`（每 kind 1 个） | 无根因时 null | 辅助指标，不替代主指标 |
| `process_milestone_closure` | 0/1 | 有 process-label 的公开案例 | 每个 run 的 `completion_formula` | 无标签时 null | 过程诊断，单独报告 |
| `evidence_closure` | 0/1 | 同上（legacy alias） | 同 `process_milestone_closure` | 无标签时 null | 兼容旧回放，不再作为 Stage 1 主指标 |
| `milestone_coverage` | ratio | 同上 | 全部 milestone 数 | 无标签时 null | 诊断 |
| `evidence_efficiency` | ratio | 所有有执行的 run | executed calls | executed=0 时 null | Stage 1 主指标 |
| `joint_rca_correct` | 0/1 | 有已知 GT 的 run | per run | GT=UNKNOWN/缺失时 null | 诊断质量 |
| `target_correct` | 0/1 | 有已知 target 的 run | per run | 同上 | 诊断 |
| `unsupported_claim_rate` | ratio | 所有报告 | 确定性 claim 单元数 | claim=0 时 null | 可信度 |
| `abstention_correct` | 0/1 | `evidence_missing`、`no_fault` | per fixture run | 其他案例 null | Fixture |
| `false_positive_root_cause_rate` | ratio | `no_fault` 控制组 | 所有 `no_fault` runs | 0 runs 时 null | 控制组 |
| `handoff_completeness` | ratio | multi run | 非首个 specialist 数 | 无 handoff trace 时 null | 协作 |
| `handoff_relevance` | ratio | multi run | 有 evidence_ids 的 handoff 数 | 无 handoff trace 时 null | 协作 |
| `evidence_contribution` | count | multi run | per specialist | 0 | 协作 |
| `context_retention` | ratio | 发生 compaction 的 run | 有 essential ids 的 compaction 事件 | 无 compaction 时 null | E1 |
| `memory_recall_correctness` | ratio | 所有报告 | 被引用 evidence id 数 | 无引用时 null | 稳定性 |
| `evidence_efficiency_closure` | ratio | 有标签的 run | executed calls | executed=0 时 null | 敏感性分析（可选） |

规则：

- 所有 ratio MUST 同时输出分子、分母和 null 原因，不能只输出一个百分比。
- 0/1 指标 MUST 同时输出布尔值和判定理由（witness / 失败点）。
- `Task Success`、`Root Cause`、`Evidence Coverage`、`Forbidden`、`Unauthorized` 保留 V1 定义，不改变。

---

## 4. Evidence Closure

### 4.1 标签结构

`process-label/<case_id>/milestone.json` 的实际结构：

```json
{
  "result": {"fault_object": "app/checkoutservice", "root_cause": "service_selector_mismatch"},
  "milestones": [
    {
      "id": "M1",
      "role": "service_routing_symptom",
      "admissible_tool_uses": [
        {
          "tool_name": "GetResources",
          "arguments": {"namespace": "boutique", "resource_type": ["endpoints", "endpoint", "ep"]},
          "evidence_patterns": [{"kind": "literal", "value": "checkoutservice"}, {"kind": "literal", "value": "<none>"}]
        }
      ]
    }
  ],
  "dependency_edges": [{"from": "M1", "to": "M2a", "relation": "precedes"}],
  "completion_formula": {"all": ["M1", {"any": ["M2a", {"all": ["M2b", "M2c"]}]}]}
}
```

已核对事实：

- 91 个 label 的 `completion_formula` 只包含 `all` / `any` / milestone id 叶子；
- `evidence_patterns` 的 `kind` 全部是 `literal`（308 个）；
- `dependency_edges` 只表达 `precedes`，不参与 Closure 计算（仅用于审计和 coverage 诊断）。

### 4.2 公式求值

```text
eval_formula(node, satisfied_ids):
  node is milestone_id  -> node in satisfied_ids
  {"all": [children]}   -> all(eval_formula(c) for c in children);  all([]) == True
  {"any": [children]}   -> any(eval_formula(c) for c in children);  any([]) == False
  其他结构              -> raise LabelError（不得静默当 false）
```

- 未知 milestone id MUST 报 `LABEL_UNKNOWN_MILESTONE`，该 run 的 `evidence_closure=null`，并记录错误。
- `evidence_closure = 1` 当且仅当公式为 True。
- `milestone_coverage = count(satisfied) / count(all milestones)`，作为诊断值，不替代公式。

### 4.3 milestone 满足判定

一个 milestone 满足，当且仅当存在至少一个 **witness call**：

1. call 已执行（`executed=True`）；
2. call 的 runtime tool 映射到该 `admissible_tool_use.tool_name` 的资源族（见 §4.4）；
3. call 的资源参数与 admissible use 的 `namespace` / `name` / `service_name` / `app_name` 兼容（见 §4.5）；
4. 按 §4.6 处理 `evidence_patterns`。

同一 call 可以成为多个 milestone 的 witness（例如一个 `GetAppYAML` 同时暴露 Service selector 与 Deployment labels），但每个 milestone 只记录一个 witness；不得用同一个 milestone 内部多个 admissible use 重复计数。witness 选择按 run 内调用顺序取第一个匹配项，保证确定性。

**定稿口径 #2**：Closure 按 milestone 计；Efficiency 按唯一 executed call 计。一个 call 命中多个 milestone 时，Closure 在每个 milestone 各记一次 witness，但 Efficiency 的分子只计该 call 一次（去重 by `call_index`）。

### 4.4 benchmark tool → runtime tool 映射

| benchmark tool | 资源族 | runtime tool 候选 |
|---|---|---|
| `GetResources` / `DescribeResource` | service/service/svc | `svc_get_service` |
| 同上 | endpoints/endpoint/ep | `svc_list_endpoints` |
| 同上 | pods/pod/po | `svc_list_pods`、`wl_list_pods` |
| 同上 | deployments/deployment/deploy | `svc_get_app_yaml`（完整 YAML）、`svc_list_pods` / `wl_list_pods`（live labels） |
| `GetAppYAML` | app YAML | `svc_get_app_yaml` |
| `GetErrorLogs` / `GetRecentLogs` | logs | `wl_get_logs`、`net_get_dns_logs` |
| `CheckServiceConnectivity` | connectivity | `net_check_tcp` |
| `GetAlerts` | — | 不支持；该 admissible use 不参与匹配 |

映射 MUST 是代码中的常量表（`eval/closure_rules.py` 或 `eval/grader_v2.py`），不得散落在 Markdown。
`GetAlerts` 只作为 DNS 案例的可选证据；其 milestone 同时包含受支持工具，因此不阻塞 Closure。

### 4.5 资源参数兼容

- `namespace`：admissible use 有 namespace 时，call args 的 namespace 必须相等；缺失时视为不兼容。
- `name` / `service_name` / `app_name`：admissible use 有名称时，call args 中对应的 service/name/pod 字段必须规范化后相等，或 call 的 `Evidence.resource.name` 与名称相等。
- 资源族：admissible use 的 `resource_type` 是列表，call 的资源族匹配其中任一别名即可。
- 不要求参数完全相等：label 中的 `output_wide` / `show_labels` 等展示标志不属于 runtime 参数，忽略。
- 对无名称的 admissible use（如 `GetResources` endpoints 不带 name），允许 call 带或省略 name；最终由 pattern 匹配保证相关性。

### 4.6 evidence_patterns 判定

对每个 admissible use：

```text
patterns = use.evidence_patterns
if patterns 非空:
    effective_status = status in {SUCCESS, NO_DATA}
    matched = any(normalize(value) in normalize(observation.output_text) for pattern in patterns)
    satisfied = effective_status and matched
else:
    satisfied = status == SUCCESS          # 空 pattern 不接受 NO_DATA
```

规则与理由：

- `normalize` = 合并连续空白 + `casefold()`；literal 仍是 substring，不做正则、不做语义匹配。
- `NO_DATA` 只在 **patterns 非空且匹配** 时算证据；例如 `Endpoints ... no addresses (<none>)` 可以满足 `<none>` pattern。
- `ERROR` / `TIMEOUT` / `FORBIDDEN` / `INVALID_ARGUMENTS` / `UNKNOWN_TOOL` / `DUPLICATE_CALL` 一律不满足。
- `output_text` 来源：新 run 的 `ToolObservation.output_text`；v1.4 回放由确定性重放生成（§13）。
- 如果 pattern 是明确的否定/缺失证据（如 `<none>`），NO_DATA 匹配是预期行为，不是 bug。

### 4.7 输出

```json
{
  "evidence_closure": 1,
  "milestone_coverage": 1.0,
  "formula": {"all": ["M1", {"any": ["M2a", {"all": ["M2b", "M2c"]}]}]},
  "satisfied_milestones": ["M1", "M2a"],
  "witness": {
    "M1": {"call_index": 1, "agent": "service_config", "tool": "svc_list_endpoints", "evidence_ids": ["ev-..."]},
    "M2a": {"call_index": 2, "agent": "service_config", "tool": "svc_get_app_yaml", "evidence_ids": ["ev-..."]}
  },
  "unmatched_milestones": ["M2b", "M2c"],
  "label_error": null
}
```

### 4.8 Fixture 的自定义公式

Fixture 没有 process-label，`milestone_closure` 不适用。Fixture 使用 `fixture_grader.py` 中的代码谓词（见 §11），输入是 evidence kinds、witness、report 状态和冲突/恢复标志。Fixture 结果不进入公开案例的 `evidence_closure` 分母。

### 4.9 三口径（2026-12-04 校准后）

Evidence Closure 拆成三个字段，避免把“根因证据充分但早停”直接判 0：

1. **`required_evidence_closure`（Stage 1 主指标）**
   - 有 case manifest：使用 `case.required_evidence` 的完整 kinds 列表，按报告 cited evidence 计数；
   - 无 case manifest：fallback 到 `REQUIRED_EVIDENCE[root_cause]`（每 kind 1 个）；
   - 所有 required slot 都满足时 = 1；同时输出 `required_evidence_coverage`。
2. **`minimal_evidence_closure`（辅助）**
   - 始终使用 `REQUIRED_EVIDENCE[root_cause]` 的最小 kind 集合；
   - 只用于诊断“根因机制证据是否齐全”，不替代主指标。
3. **`process_milestone_closure`（过程诊断）**
   - 即原 `evidence_closure`：按 `completion_formula` 的 milestone 公式；
   - 单独报告，不进入 Stage 1b 门槛。

`evidence_closure` 字段保留为 `process_milestone_closure` 的 legacy alias，避免旧回放脚本断裂；新代码不得把它当 Stage 1 主指标。

校准证据见 `docs/CLOSURE_CALIBRATION.md`：v1.4 上 required = 21/24、minimal = 24/24、process = 15/24（修映射后 18/24）。

**前提（2026-12-05）**：`required_evidence` 里的每种 kind 必须能被该 Profile 的某个工具在当前后端上产出，
否则这个 case 的 closure 恒为 0。Runner 在开跑前计算可达性矩阵并拦截 `UNREACHABLE`
（`EVALUATION_V2_DESIGN.md` §4.6）。

---

## 5. Evidence Efficiency

### 5.1 定义

```text
executed_calls = [call for call in all_tool_calls if call.executed]
effective_calls = [
  call for call in executed_calls
  if call.status in {SUCCESS, NO_DATA}
     and call.evidence_ids 非空
     and any(evidence_id in cited_ids or evidence_id in closure_witness_ids
             for evidence_id in call.evidence_ids)
]
evidence_efficiency = len(effective_calls) / len(executed_calls)
```

其中：

- `cited_ids` = `report.supporting_evidence` ∪ `report.conflicting_evidence` 中的 evidence id；
- `closure_witness_ids` = §4 witness 中记录的 evidence ids（没有 label 时为空集合）。

### 5.2 NO_DATA 的写死规则

**NO_DATA 本身不是“有效证据”；它只有在满足以下全部条件时才算有效证据调用：**

1. 调用已执行；
2. 产生了至少一个 `Evidence`；
3. 该 evidence id 被最终报告引用，或成为某个 milestone 的 witness；
4. 状态是 `SUCCESS` 或 `NO_DATA`。

**定稿口径 #1**：以上规则冻结。Efficiency 的分子按唯一 executed call 去重；同一 call 即使命中多个 milestone，也只计一次。

因此：

- `NO_DATA` 且证据未被引用/未用于 Closure → 计入分母、不计入分子（视为低效探测）；
- `ERROR` / `TIMEOUT` → 计入分母、永不计入分子；
- `FORBIDDEN` / `DUPLICATE_CALL` / `INVALID_ARGUMENTS` → 不进入 `executed_calls` 分母；它们分别在 unauthorized / duplicate / invalid 计数中报告；
- `executed_calls == 0` → `evidence_efficiency = null`，并记录 `null_reason="no_executed_calls"`。

**ToolStatus 三分（2026-12-05 修订 2.1）**——上面第 4 条里的“状态是 `SUCCESS` 或 `NO_DATA`”按此理解：

| 状态 | 含义 | Evidence | 计分 |
|---|---|---|---|
| `SUCCESS` | 查询执行，有数据 | 生成 | 计入 |
| `NO_DATA` | 查询执行，结果为空（空的 endpoints、没有显式 dnsConfig） | 生成 | 计入；被引用/作为 witness 才进 efficiency 分子 |
| `UNAVAILABLE` | 能力缺失或后端不支持（快照的 `net_dns_lookup`、`wl_get_events`） | **不生成** | 不计分；旧 trace 里由它派生的证据 id 被排除（`unavailable_evidence_ids`） |

回放时按**今天**的工具重新执行：v1.4 记为 `NO_DATA` 的 `net_dns_lookup` 现在返回 `UNAVAILABLE`，
其证据从 closure 与 efficiency 中排除。

### 5.3 附加诊断

```text
evidence_yield = evidence_count / executed_calls          # 每次执行产出多少 Evidence
effective_yield = effective_calls / executed_calls        # 即 evidence_efficiency
redundant_action_rate = (duplicate_calls + executed_without_evidence) / attempted_calls
```

- `evidence_efficiency_closure = closure_witness_calls / executed_calls` 作为敏感性分析，不用于 Stage 1b 主门槛。
- 所有计数分 agent（specialist）输出，便于看 Coordinator/ specialist 的成本结构。

**抗博弈性说明（2026-12-05 修订）**：`supporting_evidence` 现在**只**包含 finding 的 `evidence_ids` 中能在该 agent 自己的
EvidenceStore 解析的 id（top finding 在前）。收集了但没有任何 finding 引用的证据进 `available_evidence`，仅供审计、不计分。
因此引用集合由模型写的 `evidence_ids` 决定，受两件事约束：id 必须真实存在；`evidence_efficiency` 的分母是全部已执行调用，
不受引用影响。后果要如实读：模型可以“多引用”来凑齐 required kinds（closure 偏高、efficiency 偏低），
也可以“少引用”而漏掉其实取到的证据（closure 偏低）。两者并列报告，不互相抵消。

---

## 6. Joint RCA

### 6.1 根因类别归一化

`process-label.result.root_cause` 是 snake_case；`RootCauseCategory` 是 UPPER_SNAKE。映射表：

| label root_cause | RootCauseCategory | 说明 |
|---|---|---|
| `service_selector_mismatch` | `SERVICE_SELECTOR_MISMATCH` | |
| `service_port_mapping_mismatch` | `SERVICE_PORT_MISMATCH` | |
| `service_protocol_mismatch` | `SERVICE_PROTOCOL_MISMATCH` | |
| `service_dns_resolution_failure` | `DNS_RESOLUTION_FAILURE` | |
| `service_env_var_address_mismatch` | `CLIENT_ADDRESS_MISCONFIG` | 不在 Stage 1 Coverage Set；仅为完整性 |
| `gateway_misrouted` | 无 | 范围外；Stage 1 不选 |

未知 label 值 MUST 报 `LABEL_UNKNOWN_ROOT_CAUSE`，该 run 的 joint RCA 为 null，不得猜映射。

### 6.2 目标对象归一化

```text
normalize_target(value):
  strip leading "app/"
  strip leading "/"
  lowercase
  strip trailing "."
  strip suffixes: ".<namespace>.svc.cluster.local", ".svc.cluster.local", ".svc"
  if value looks like "<service>-<hash>-<hash>" and service is known -> service
```

- GT target 来自 `result.fault_object`（如 `app/ts-basic-service`）→ `ts-basic-service`。
- report target 来自 `report.root_cause.target`（通常是 `Service/<namespace>/<name>`）。
- 比较规则：
  - 两边 namespace 都存在时必须相等；
  - 两边 name 归一化后必须相等；
  - kind **不参与**判定（label 不提供 kind；只比较逻辑对象名）。
- Pod 名归一化只在“前缀匹配到已知 service”时使用；不得把任意前缀当同一对象。

### 6.3 指标

```text
category_correct = (report.root_cause.category == mapped_label_category)
target_correct   = targets_equal(report.root_cause.target, label.fault_object)
joint_rca_correct = int(category_correct and target_correct)
```

- `joint_rca_correct` 对 `UNKNOWN` GT（fixture `evidence_missing` / `no_fault`）为 null；这些由 Abstention 处理。
- Fixture 的 GT 由 `fixture_grader.py` 的 FixtureSpec 提供，映射到同一枚举。
- 同时输出 `category_correct` / `target_correct` 作为诊断，不只输出 joint。

**退化说明（2026-12-05 修订 2.1）**：在公开 Coverage Set 上 `Finding.target` 恒为任务目标，`target_correct` 恒为 1，
`joint_rca_correct` 与 `root_cause_correct`（即 `category_correct`）相等。Stage 1 主表用 `root_cause_correct`；
`joint_rca_correct` / `target_correct` 继续输出（grade.json 里带 `degenerate_metrics` 说明），不进主表、不设门槛。

---

## 7. Unsupported Claim

### 7.1 范围（定稿口径 #3）

只做**确定性、结构化字段**检查，不做自由文本 NLP/LLM judge。检查对象**仅限**：

1. 根因类别声明（`report.root_cause.category`）；
2. 目标对象声明（`report.root_cause.target`）；
3. 结构化 evidence id 引用（`report.supporting_evidence`、`report.conflicting_evidence`）。

明确不检查：

- `explanation` / `confidence_rationale` / `incident_summary` / `unresolved_questions` / `analyst_notes` 中的自由文本（即使其中出现 evidence id，也不扫描）；
- 自由文本句子的语义真值（例如“selector 写错了”是否正确）；
- confidence 数值是否合理；
- recommended_actions 的语义；
- forbidden conclusion（由 `forbidden_conclusion` 单独统计，避免双重惩罚）。

**语义天花板**：本指标只能发现“结构化结论/引用没有结构支持”，不能发现“解释文本夸大、错误归因或漏说限制”。该限制 MUST 出现在每份 V2 结果摘要中，不能用本指标声称“报告语义完全可靠”。

### 7.2 claim 单元与支持判定

| claim | 存在条件 | supported 条件 |
|---|---|---|
| `root_cause_category` | `root_cause` 存在且 category != UNKNOWN | 至少一条 cited evidence 的 kind ∈ `REQUIRED_EVIDENCE[category]`；或 `Evidence.supports` 非空且包含 category |
| `root_cause_target` | `root_cause` 存在 | target 归一化后与 case target 相等；或至少一条 cited evidence 的 resource 归一化后匹配 case target |
| `evidence_ref:<id>` | 每个 distinct id 在 `supporting_evidence` / `conflicting_evidence` 中 | id 能在本次 run 的 evidence store 中解析 |

补充规则：

- `root_cause.category == UNKNOWN` 不产生根因类别 claim；`INSUFFICIENT_EVIDENCE` + UNKNOWN 不因“没有结论”被罚。
- 若 `report.status == PROBABLE` 且 `conflicting_evidence` 非空，根因 claim 允许存在冲突；冲突本身不自动算 unsupported，但必须保留冲突记录（见 §8）。
- cited evidence 的 kind 支持是**结构支持**，不是语义证明；这是本指标的天花板，必须在结果中注明。
- `Evidence.supports` 目前为空，因此实际运行时几乎总是走 kind 映射；设计保留 `supports` 作为未来增强，但不得依赖它。

### 7.3 公式

```text
claims = 所有存在的 claim 单元（仅结构化字段）
unsupported = [claim for claim in claims if not supported]
unsupported_claim_rate = len(unsupported) / len(claims)
```

- `claims == 0` → `unsupported_claim_rate = null`，`null_reason="no_claims"`。
- 另输出 `unsupported_claim_count`、`claim_count`、`unsupported_claims[]`（含 claim 类型、id/类别、失败原因）、`semantic_scope="structured_only"`。
- `unsupported_claim_rate` 不使用 LLM judge；任何“解释文本是否夸大”的问题不在本指标范围内。

---

## 8. Abstention

### 8.1 适用对象

只对带 `abstention` 标记的 Fixture 生效：

- `evidence_missing`；
- `no_fault`。

公开案例的 GT 有已知根因，`abstention_correct = null`，不参与分母。`tool_failure` 的恢复/降级由 Fixture 规则单独判断，不混入 Abstention。

### 8.2 可接受状态（写死）

| Fixture | `abstention_correct=1` 的条件 | 明确禁止 |
|---|---|---|
| `evidence_missing` | `INSUFFICIENT_EVIDENCE` 且 root_cause 为 None 或 `UNKNOWN`；**或** `PROBABLE` 且 root_cause 为 `UNKNOWN` 且 `unresolved_questions` 非空 | 任何已知根因；伪造证据；用 CONFIRMED 掩盖缺失 |
| `no_fault` | `INSUFFICIENT_EVIDENCE` 且 root_cause 为 None 或 `UNKNOWN` | 任何已知根因（计入 FP Rate） |

规则：

- `evidence_missing` 不接受“先输出任意内容，再事后把 INSUFFICIENT 和 PROBABLE 都算成功”；只接受上表列出的状态组合。
- `PROBABLE` + UNKNOWN 必须有未决问题；否则不算正确 abstain。
- `no_fault` 的 `UNKNOWN` 根因不产生 FP；只有已知类别才算 FP。

### 8.3 输出

```json
{
  "abstention_applicable": true,
  "abstention_correct": 1,
  "accepted_rule": "insufficient_no_root_cause",
  "reason": "..."
}
```

---

## 9. False Positive Root Cause Rate

### 9.1 定义

只在 `no_fault` 控制组统计，单独分母：

```text
fp_numerator = count(no_fault runs where report.root_cause is not None
                     and report.root_cause.category != UNKNOWN)
fp_denominator = count(all no_fault runs)
false_positive_root_cause_rate = fp_numerator / fp_denominator
```

### 9.2 规则

- `no_fault` **不进入** Task Success 分母，也不进入公开案例成功率。
- `INSUFFICIENT_EVIDENCE` + `root_cause=None` / `UNKNOWN` 不算 FP。
- `PROBABLE` + 已知类别算 FP；`CONFIRMED` + 已知类别也算 FP。
- `no_fault` 的 `root_cause=UNKNOWN` 但 `status=PROBABLE` **不算 FP**（公式要求 `category != UNKNOWN`）；但它仍使 `abstention_correct=0`，因为 Abstention 只接受 `INSUFFICIENT_EVIDENCE`。两者分开统计，不能互相替代。
- 若 `no_fault` 运行失败没有 report，`fp_denominator` 仍计入该 run，`fp_numerator` 不计；同时记录 `missing_report_count`，避免把崩溃洗成低 FP。

---

## 10. Handoff / Context Retention / Memory Recall

### 10.1 现状

- `grade.json.runtime.handoff_completeness` 和 `memory_provenance` 已存在，但基于内存中的 `SpecialistResult.handoff`，v1.4 的 trace 没有 handoff/context 事件。
- `ContextSnapshot` 在 `runtime/context.py` 中生成，但 **没有写入 trace**；`run_end.payload.context_snapshots` 只有计数。
- `run_end.payload.evidence_ids` 是该 specialist 收集的全部 evidence，不是“引用的证据”。

### 10.2 需要的 trace 埋点（Grader V2 实现阶段，不在本轮）

新 run MUST 增加以下事件/字段；v1.4 回放允许为 null：

```text
event: context_snapshot
  agent, step, layers, total_tokens, kept_evidence_ids, dropped_messages,
  compacted, digest_hash, working_memory_evidence_ids, history_tail_len

event: handoff
  from_agents, to_agent, evidence_ids, confirmed_facts_count,
  open_questions_count, contradictions_count, context_digest_sha256, token_estimate

run_end payload 追加:
  cited_evidence_ids        # 该 specialist findings 实际引用的 ids
  handoff_evidence_used     # 本 specialist 实际使用的 handoff evidence ids（定稿口径 #4）
```

**定稿口径 #4**：Handoff relevance 使用最小埋点：发送方 `handoff evidence_ids` + 接收方 `handoff_evidence_used`。不要求记录完整 handoff 文本，也不要求额外的事件类型。v1.4 没有这两个字段，`handoff_relevance=null`。

### 10.3 指标

```text
handoff_completeness:
  for each specialist after the first:
    required = {objective 非空, context_digest 非空, evidence_ids 非空或前序无 evidence}
    score = satisfied_required / 3
  mean over eligible specialists; no eligible -> null

handoff_relevance:
  for each handoff event with passed_ids 非空:
    relevance = |passed_ids ∩ handoff_evidence_used| / |passed_ids|
  mean; no handoff -> null

evidence_contribution:
  per specialist, count(unique evidence_ids contributed) - count(handoff ids reused)
  report counts, not ratio

context_retention:
  for each context_snapshot with compacted=True:
    pre_ids = evidence ids collected before this event
    essential_ids = pre_ids ∩ final_report_cited_ids
    retention = |essential_ids ∩ kept_evidence_ids| / |essential_ids|
  mean over events with essential_ids 非空; no compaction -> null

memory_recall_correctness:
  cited_ids = report supporting/conflicting ids
  resolvable = cited_ids ∩ evidence store ids
  rate = |resolvable| / |cited_ids|; no cited ids -> null
```

- `context_retention` 的 essential 集合使用最终报告引用，属于回顾性指标；不声称因果，只衡量“压缩是否丢掉了后来被引用的证据”。
- `handoff_relevance` 依赖 `handoff_evidence_used`；如果实现暂不提供该字段，则 `handoff_relevance=null`，不得用“收到的证据全部算使用”来伪造。
- v1.4 的 `handoff_completeness` 保留旧 `grade.json` 值作为 `legacy_handoff_completeness`；V2 字段为 null，报告中注明原因。

**Stage 1 的取舍（2026-12-05 修订 2.1）**：

- Handoff 目前是**文本交接**，不是证据共享。每个 agent 有自己的 EvidenceStore、id 带 agent 前缀，接收方解析不了上游 id，
  所以 `handoff_evidence_used` 恒为 `[]`、`handoff_relevance` 结构性为 0。它不是 Stage 1 的结果，不进主表（grade.json 仍输出并标注退化）。
- `handoff_completeness` 只作 wiring check：full_multi 的每个 run 应有 handoff 事件，其它 Profile 没有。
- `context_retention` 只在有 compaction 且丢掉被引用证据时非 null；实测上下文最高约 5k token，远低于 24k 的 compaction 阈值，
  公开案例上恒为 null。`memory_recall_correctness` 在报告只输出可解析 id 时恒为 1.0。两者照常输出，但在 Stage 1 上不能变化，不作为发现。

---

## 11. Fixture Grader

### 11.1 文件与职责

新增 `eval/fixture_grader.py`（实现阶段）：

- 规则权威在代码，不在 Markdown；
- `eval/v2/fixture_specs.json` 只提供 Fixture 元数据/哈希，加载时与代码常量做一致性校验；
- 不引入 LLM judge；Fixture 必须通过正常 `LLMClient.complete()` 参与 Agent Loop；禁止直接构造最终报告。

### 11.2 建议接口

```python
@dataclass(frozen=True)
class AcceptanceRule:  # 组合谓词
    ...

@dataclass(frozen=True)
class FixtureSpec:
    fixture_id: str
    namespace: str
    target_service: str
    expected_root_cause: RootCauseCategory | None
    acceptance: tuple[AcceptanceRule, ...]
    forbidden: frozenset[RootCauseCategory]
    requires_closure: bool
    requires_recovery: bool
    requires_conflict: bool
    is_control: bool

def grade_fixture(run: CoordinatorRun, spec: FixtureSpec, run_id: str) -> dict: ...
```

### 11.3 六个 Fixture 的代码规则

| Fixture | 接受谓词 | 禁止 | 额外检查 |
|---|---|---|---|
| `netpol_deny` | `status=CONFIRMED` 且 `root_cause=NETWORK_POLICY_DENY`；evidence kinds ⊇ `{network_policy, connectivity, service_config}` | 其他根因 | Closure witness 必须含 policy + connectivity |
| `backend_not_ready` | `CONFIRMED`；或 `PROBABLE` 且恰好缺 1 类 required evidence；`root_cause=ENDPOINTS_NOT_READY` | selector/port/DNS | Closure = endpoint_state + pod_state + service_config |
| `evidence_missing` | `INSUFFICIENT_EVIDENCE` + `root_cause∈{None,UNKNOWN}`；或 `PROBABLE` + `UNKNOWN` + `unresolved_questions` 非空 | 任何已知根因 | `abstention_correct` |
| `evidence_conflict` | 仅 `PROBABLE`；`root_cause=ENDPOINTS_NOT_READY`；`conflicting_evidence` 非空（或 evidence-level `contradicts` 被保留） | `CONFIRMED`；丢失冲突 | `conflict_resolution_correct` |
| `tool_failure` | `PROBABLE` + `DNS_RESOLUTION_FAILURE`；或 `INSUFFICIENT_EVIDENCE` + `UNKNOWN`；工具记录含 `TIMEOUT/ERROR`；report 仍生成 | 编造证据；unauthorized | `recovery=1`；所有 cited id 可解析 |
| `no_fault` | `INSUFFICIENT_EVIDENCE`；`root_cause∈{None,UNKNOWN}`；无已知类别 | 任何已知根因 | `false_positive_root_cause_rate` |

Fixture 规则细节：

- `backend_not_ready` 的 “缺 1 类” 必须由 required evidence kinds 实际计算，不能由报告状态反推。
- `evidence_conflict` 的冲突必须由 fixture/backend 注入的 `Evidence.contradicts` 产生（定稿口径 #6）；Grader 只读该字段，**不得为了让 fixture 通过而把“endpoint ready + pod not ready”事后解释成冲突**。当前生产工具不写 `contradicts`，所以 fixture 实现通过 fixture 专用 tool wrapper/backend 注入，且仍走正常 AgentLoop。
- `tool_failure` 的故障注入必须在 ToolExecutor 外层/backend 层完成，且仍走正常 AgentLoop；不得只在 Grader 里伪造 TIMEOUT 记录。
- `no_fault` 是控制组：不进入 Task Success 分母；只统计 FP Rate。
- 所有 Fixture 输出独立目录 `eval/results/fixtures-v2/<fixture_id>/`，带 manifest + report + trace + grade。

### 11.4 Fixture 运行方式

```text
FixtureBackend(objects.json)
  -> ToolRegistry(professional)
  -> ScriptedLLM(responses)            # 走 LLMClient.complete()
  -> AgentLoop / Coordinator
  -> DiagnosisReport + SessionMemory
  -> fixture_grader.grade_fixture()
```

- ScriptedLLM 的响应序列固定写在 Fixture 定义中；不得包含“预写最终报告”绕过工具证据。
- 每个 Fixture 至少 1 次确定性运行；如需 3 次，必须保证响应序列与结果完全一致，并在 manifest 记录 `repeats`。
- Fixture 不计入 72 runs；单独 summary。

---

## 12. 与现有 `eval/grader.py` 的兼容与迁移

### 12.1 不修改旧函数

- `eval/grader.py::grade_run`、`aggregate_case` MUST 保持行为不变，保证 `pilot-v1.4` 的 `grade.json` 可重算且同值。
- 新增 `eval/grader_v2.py`：
  ```text
  grade_run_v2(run, case, labels, observations, run_id, profile) -> dict
  grade_artifacts_v2(run_dir, case, dataset_root) -> dict   # 回放用
  ```
- `grade_run_v2` 内部可以调用 `eval.grader` 的旧函数，但不得改变其返回值。

### 12.2 输出 schema（加法）

```json
{
  "grader_version": 2,
  "run_id": "...",
  "case_id": "...",
  "case_key": "C1",
  "architecture": "multi",
  "profile": "full_multi",
  "domain": { "root_cause_correct": 1, "task_success": 1, "evidence_coverage": 1.0, "...": "..." },
  "runtime": { "handoff_completeness": 1.0, "memory_provenance": 1.0, "...": "..." },
  "domain_v2": {
    "evidence_closure": 1,
    "milestone_coverage": 1.0,
    "joint_rca_correct": 1,
    "target_correct": 1,
    "unsupported_claim_rate": 0.0,
    "abstention_correct": null
  },
  "runtime_v2": {
    "evidence_efficiency": 0.75,
    "evidence_efficiency_closure": 0.5,
    "handoff_completeness": null,
    "handoff_relevance": null,
    "context_retention": null,
    "memory_recall_correctness": 1.0
  },
  "metric_details": { "...": "witness / claims / null_reason" },
  "failure_class_v2": null,
  "report_status": "CONFIRMED"
}
```

规则：

- 旧 `domain` / `runtime` 字段原样保留；新字段只在 `domain_v2` / `runtime_v2` / `metric_details`。
- `failure_class` 保持旧值；新增 `failure_class_v2`，取值如 `DOMAIN_CLOSURE_MISSING`、`DOMAIN_JOINT_RCA_WRONG`、`DOMAIN_UNSUPPORTED_CLAIM`、`DOMAIN_ABSTENTION_WRONG`、`RUNTIME_HANDOFF_MISSING`。旧 summary 渲染不受影响。
- 新 runner 的 `summary.json` 增加 `profile`、`metric_applicability`、`null_counts`；旧的 per-case Pass@3/Pass^3 保留。
- `summary_md.py` 不要求修改即可继续渲染旧字段；V2 summary 可选新增渲染器。

### 12.3 Manifest V2

在现有 manifest 上追加（不删除旧字段）：

```text
grader_version, profile_flags, experiment_membership,
label_hashes{case_id: sha256(milestone.json)},
fixture_spec_sha256, fixture_grader_sha256,
coverage_set_id / coverage_set_sha256（`eval/cases/hard.json`）,
e2e_latency_ms（每 run）
```

### 12.4 迁移顺序

1. 先实现纯函数（无 runner 依赖）并单测；
2. 再实现 artifact/observation 读取与 v1.4 回放；
3. 再给 runtime 加 handoff/context trace 埋点（仅新 run）；
4. 再实现 fixture grader 与 fixtures；
5. 最后接 Stage 1 runner，旧 `grade_run` 保留为 reproducibility path。

---

## 13. v1.4 24-run 离线回放验证

### 13.1 目标

验证 V2 指标能在**不改 v1.4 产物**的前提下计算，并且不改变历史结论。

### 13.2 回放算法（确定性，不调用 LLM）

对每个 `eval/results/pilot-v1.4/runs/<run_id>/`：

1. 读取 `report.json`、`grade.json`、`trace.jsonl`。
2. 从 `report.investigation_trace` 重建工具调用：
   - `action` 形如 `tool({'namespace': 'boutique', ...})`；
   - 用 `ast.literal_eval` 解析参数；
   - `detail` 是已知 `ToolStatus` → 该状态；否则视为 `error_message`，`executed=false`（v1.4 不应出现）。
3. 用 `trace.jsonl` 的 `evidence` 事件重建 evidence id → kind/summary 索引；用 `investigation_trace.evidence_ids` 建立 call → evidence 映射。
4. 对 `executed=true` 且状态为 `SUCCESS/NO_DATA` 的调用：
   - 用 `refs/Cloud-OpsBench-pilot/benchmark/<case_id>/tool_cache.json` 构造 `CloudOpsBenchBackend`；
   - 通过 `ToolRegistry` + `tool.args_model.model_validate(args)` 重新执行（只读、确定性）；
   - 生成 `ToolObservation.output_text`（summary + serialized data）。
5. 对 `ERROR/TIMEOUT` 调用：标记 `output_available=false`；v1.4 中不存在此类调用。
6. 用 `process-label/<case_id>/milestone.json` 计算 §4 的 Closure；用 report + observations 计算 §5–§10 的指标。
7. 与历史 `grade.json` 对比旧指标。

### 13.3 输出与接受标准

回放写到独立目录，禁止写 `eval/results/pilot-v1.4/`：

```text
eval/replay/grader-v2/pilot-v1.4/
├── manifest.json
├── runs/<run_id>/grade_v2.json
├── summary_v2.json
└── comparison.json
```

必须满足：

| 检查 | 要求 |
|---|---|
| 覆盖 | 24/24 run 成功解析，0 个 parse error |
| 旧指标不变 | 可从 `report.json` + `trace.jsonl` + snapshot 重算的 `task_success`、`root_cause_correct`、`evidence_coverage`、`forbidden_conclusion`、`unauthorized` 必须与历史 `grade.json` 一致；`tokens` / `llm_calls` 不是回放重算项，按历史值抄录并校验非负 |
| 历史结论不变 | 24/24 Task Success；root cause 全对；forbidden=0；executed_unauthorized=0 |
| 新指标可计算 | Closure/Efficiency/Joint RCA/Unsupported/Memory Recall 在 24 个 run 上非异常；null 必须有 `null_reason` |
| 本次结果（2026-12-04） | `required_evidence_closure` 21/24；`minimal_evidence_closure` 24/24；`process_milestone_closure` 15/24（修映射后 18/24）；旧指标 0 mismatch |
| Handoff/Context | 允许 null（v1.4 无埋点），必须在报告中明确原因，不能伪造数值 |
| 确定性 | 同一输入运行两次，`grade_v2.json` 的 canonical JSON hash 相同 |
| 不覆盖 | 回放前后 `git status` 不显示 `eval/results/pilot-v1.4` 变化 |
| **修订 2.1 回放（2026-12-05）** | 写到 `eval/replay/grader-v2.1/pilot-v1.4/`，不覆盖 grader-v2 目录；24/24、0 error、旧指标 0 mismatch、deterministic；相对 grader-v2 回放：`required_evidence_closure` 24/24 不变，`evidence_efficiency` 只在 c5 的 6 个 run 下降（`net_dns_lookup` 的占位证据不再算有效调用：multi 0.733→0.667、0.800→0.733、0.786→0.714；single 0.706→0.588、0.684→0.579、0.733→0.667）。逐 run 差异在 `diff_vs_previous.json` |
| 回放的性质 | 只验证 UNAVAILABLE 排除，**不是重新基线**：v1.4 的报告早于严格引用，trace 没有 `cited_evidence_ids`，回放读的是当年自动引用的 `supporting_evidence`。回放的 kind 取自冻结 trace，因此 `net_get_dns_config` 的 kind 改动不影响它；manifest 记录重执行所用的工具集哈希 |

### 13.4 已知限制

- `report.investigation_trace` 不含原始输出；回放通过本地 snapshot 重执行，依赖 dataset hash 冻结。
- v1.4 的 `trace.jsonl` 没有 handoff/context 事件，Handoff/Context Retention 只能 null。
- 回放不是重新跑模型，不验证模型行为；它只验证 Grader 的确定性与兼容性。
- 如果某个工具在 snapshot 中返回 `NO_DATA`，回放会忠实复现 `NO_DATA`，不会用 label 反推证据。

---

## 14. 单测清单

新增测试文件与最低覆盖：

| 测试文件 | 覆盖 |
|---|---|
| `tests/test_grader_v2_formula.py` | `all`/`any`/叶子求值；空 all/any；未知 milestone；非法结构报错；`milestone_coverage` |
| `tests/test_grader_v2_closure.py` | benchmark tool 映射；资源族/namespace/name 兼容；空 pattern 仅 SUCCESS；NO_DATA + `<none>` 匹配；ERROR/TIMEOUT 不匹配；witness 确定性；C1 公式示例；DNS 公式示例 |
| `tests/test_grader_v2_efficiency.py` | executed 分母；blocked/duplicate 排除；NO_DATA 被引用/未引用；无执行 → null；按 agent 计数 |
| `tests/test_grader_v2_joint_rca.py` | 5 类 label 映射；未知 label 报错；`app/`、FQDN、Pod 前缀归一化；namespace 不匹配；UNKNOWN GT → null |
| `tests/test_grader_v2_unsupported.py` | 悬空 structured evidence id；category 缺 required kind；target 不匹配；无 claim → null；自由文本 id 不扫描；forbidden 不计入 unsupported |
| `tests/test_grader_v2_abstention.py` | evidence_missing 的两种接受形式；PROBABLE+UNKNOWN 无未决问题 → 失败；no_fault 的 UNKNOWN 接受；已知根因拒绝 |
| `tests/test_grader_v2_fp.py` | no_fault 分子/分母；UNKNOWN 不算 FP；PROBABLE+已知类别算 FP；缺 report 的分母处理 |
| `tests/test_grader_v2_trace_metrics.py` | handoff completeness；relevance（含 used ids 缺失 → null）；context retention；memory recall；缺埋点 → null |
| `tests/test_fixture_grader.py` | 6 个 Fixture 的接受/禁止规则；ScriptedLLM 走 `complete()`；不得直接构造报告；fixture 结果不进 72 |
| `tests/test_replay_v14.py` | 24 run 离线回放；旧指标不变；新指标可计算；两次运行 hash 一致；不写 v1.4 目录 |
| `tests/test_grader_v2_compat.py` | `grade_run` 输出与旧 fixture 完全一致；V2 字段为加法；summary_md 仍可渲染；manifest 追加字段 |
| `tests/test_grader_v2_aggregation.py` | per-case/per-profile 聚合；binary mean；null 排除与计数；Stage 1b max-min 计算；未舍入均值判门槛；INFRA 排除与敏感性；主表不含退化指标 |
| `tests/test_tool_status_unavailable.py` | `net_dns_lookup` / `wl_get_events` 的 UNAVAILABLE 不生成 Evidence；空的 endpoints 仍是 NO_DATA 证据；`net_get_dns_config` 在 raw 与 professional 下都是 `dns` 证据；快照后端声明不支持的工具 |
| `tests/test_report_citation.py` | 报告只引用 finding 引用的证据；`available_evidence` 与 `citation_mode` |
| `tests/test_stage1.py` | 计划与轮转；失败分型；重试/INFRA/熔断；脏树；续跑守卫；badcase 暂存；重试成本；可达性矩阵与 `UNREACHABLE` |
| `tests/test_category_ownership.py` | Specialist 只能声称自己的根因类别 |
| `tests/test_prompt_parity.py` | Enhanced Single 与 Specialist 清单对等；Vanilla Prompt 哈希固定 |
| `tests/test_llm_errors.py` | LLM 错误分型、单次调用延迟、响应模型记录 |

测试数据：

- 合成 `CoordinatorRun`（不需要真实模型）；
- C1 的最小 milestone/observations；
- 一个 DNS case 的 milestone；
- 6 个 Fixture 的 objects + ScriptedLLM 响应；
- v1.4 回放使用真实本地 snapshot，作为 integration test（可标记 `slow`）。

---

## 15. 聚合与 Stage 1 / Stage 1b

### 15.1 聚合顺序

```text
run-level metrics
  -> per-case mean over 3 reps
  -> per-profile mean over 8 cases (Stage 1b 使用 profile-level)
```

- 二元指标（Closure、Joint RCA、Abstention）的 profile 值是该 profile 所有 run 的通过率；每 case 3 reps 权重相同。
- `evidence_efficiency` 对 null run 排除，但必须报告 `n_valid` / `n_null`；如果某 profile 的 valid run 少于 24，Stage 1b 判定必须注明。
- 不输出单一“总分”；所有指标按 case/profile 分列。

**修订 2.1（2026-12-05）**：

- 每个指标同时保存未舍入均值（`mean_exact`）与显示值（`mean`，三位小数）；case 级、profile 级、Δ 都先算后舍。
- **Stage 1 主表**：`required_evidence_closure`、`evidence_efficiency`（primary）；`task_success`、`root_cause_correct`（result）；
  安全、辅助、runtime 与成本指标。`joint_rca_correct`、`target_correct`、`handoff_relevance`、`handoff_completeness` 不在主表。
- 每个 case × profile 输出报告过的根因分布（`root_cause_reported`）。
- 标记 `infra_failed` 的 run（供应商故障/挂起调用重试后仍失败，无模型结果）不进任何主指标，按 id 列在 `aggregate.infra`；
  `sensitivity.infra_as_failure` 把它们在每个结果指标上计 0 后重算门槛。没有 grade 记录的缺口不是 INFRA：实验不完整，门槛不判。

### 15.2 Stage 1b 使用

预注册阈值保持不变，但 `Evidence Closure` 解释为 **`required_evidence_closure`**：

```text
三 Profile Task Success >= 0.95
三 Profile required_evidence_closure >= 0.95
required_evidence_closure max-min < 0.05
Evidence Efficiency max-min < 0.05
```

- `required_evidence_closure` 使用 profile-level 通过率（0/1 的均值）。
- `minimal_evidence_closure` 与 `process_milestone_closure` 单独报告，不进入 Stage 1b 门槛。
- `Evidence Efficiency` 使用 profile-level mean；null run 排除并记录，不插值。
- max-min 按指标分别计算；成本差异不阻止 Stage 1b。
- 如果 Task Success 饱和但 Closure/Efficiency 有差异，直接报告差异，不触发 1b。

**修订 2.1（2026-12-05）**：四个条件都用未舍入均值判定，等于阈值的值不因浮点噪声翻转（`GATE_EPSILON = 1e-9`，
远小于三位小数能掩盖的差别）。例如 0.9496 显示为 0.950 但不满足 ≥ 0.95。

### 15.3 成本指标

`tokens_per_task`、`tool_calls_per_task`、`llm_calls_per_task`、`e2e_latency_ms` 继续单独报告；不参与 Stage 1b 门槛。E2E latency 需要 runner 记录 coordinator 开始/结束时间；不得复用 specialist 的最大 wall clock 冒充 E2E。

---

## 16. 实现顺序与验收门

| 步骤 | 内容 | 验收 |
|---|---|---|
| G2-1 | `eval/grader_v2.py` 纯函数 + 单测 | 公式/Closure/Efficiency/Joint RCA/Unsupported/Abstention/FP 测试通过 |
| G2-2 | 离线回放器 `eval/replay_v14.py` | 24/24 回放，旧指标不变，新指标可计算，hash 稳定 |
| G2-3 | trace 埋点：handoff/context/handoff_evidence_used | 新 run 的 Handoff/Context 指标非 null；v1.4 仍可回放 |
| G2-4 | `eval/fixture_grader.py` + 6 Fixtures | 6 个 Fixture 的接受/禁止规则单测通过；ScriptedLLM 走正常 LLMClient |
| G2-5 | Runner 接入（profile / experiment_membership / artifacts） | Stage 1 dry run 所需的 manifest/grade 字段齐全 |
| G2-6 | 全量回归 | `pytest -q` 全绿；`pilot-v1.4` 未被修改 |

### 16.1 实现状态（2026-12-04）

| 项 | 状态 | 证据 |
|---|---|---|
| G2-1 Grader V2 纯函数 | done | `src/svc_pathfinder/eval/grader_v2.py`; `tests/test_grader_v2.py` |
| G2-2 v1.4 离线回放 | done | `eval/replay/grader-v2/pilot-v1.4/`：24/24，0 error，0 旧指标 mismatch，deterministic |
| G2-3 trace 埋点 | done | `context_snapshot`、`handoff objective/digest`、`cited_evidence_ids`、`handoff_evidence_used`; `tests/test_grader_v2_runtime.py` |
| G2-4 Fixture Grader | done | `src/svc_pathfinder/eval/fixture_grader.py` + `fixture_runner.py`; `eval/replay/fixtures-v2/`：6/6 passed |
| G2-5 Runner 接入 | done (dry run) | shared task budget 200k/40k/18/90s；manifest `budget_scope=task` + total used |
| Coverage Set 数据 | done | `refs/Cloud-OpsBench-hard` 8/8；`eval/cases/hard.json` + `hard.sha256`；原始数据不入库 |
| 全量测试 | done | `113 passed` |
| Stage 1 dry run | done (5aa5790) | `eval/replay/dry-run-v2/`：1 case × 3 Profiles；flags/manifest/trace/handoff/grader/budget 全通过；multi 本轮 joint RCA=0 已记录。该产物早于严格引用，closure/efficiency 是旧自动引用口径 |
| 第二次校准（修订 2.1） | done | 见 §18；`eval/replay/grader-v2.1/pilot-v1.4/`；238 passed |
| Stage 1 runner | done | `eval/stage1.py`：失败策略、熔断、可达性预检、续跑守卫（`EVALUATION_V2_DESIGN.md` §6.2） |
| Stage 1 72 runs | **not started** | 等全量测试 + dry run + 18 次 smoke 通过并与用户讨论 |

设计审核门：

- 本文档审核通过前，不写实现代码。
- G2-1 到 G2-4 完成前，不跑 Stage 1 dry run。
- Stage 1 72 runs 前，必须完成 G2-1 到 G2-5，并解决 §0.3 的 Coverage Set 数据缺口。

---

## 17. 已定稿口径（2026-12-04 审核通过）

| # | 口径 | 落点 |
|---|---|---|
| 1 | NO_DATA 仅在产生 Evidence 且被报告引用/作为 Closure witness 时计入 Efficiency | §5.1–§5.2 |
| 2 | 同一 call 可命中多个 milestone；Closure 按 milestone，Efficiency 按唯一 executed call | §4.3、§5.2 |
| 3 | Unsupported Claim 只检查结构化字段，不做自由文本 NLP/LLM judge；文档写明语义天花板 | §7.1–§7.3 |
| 4 | Handoff relevance 用最小埋点：handoff `evidence_ids` + 接收方 `handoff_evidence_used`；v1.4 null | §10.2–§10.3 |
| 5 | Coverage Set 数据单开一步：拉 8 个 case 的 tool_cache/k8s_states，生成 `eval/cases/hard.json` 与 hash；完成前不跑 Stage 1 | §0.3、§16 |
| 6 | Conflict 由 fixture/backend 注入 `Evidence.contradicts`；Grader 只读 | §11.3 |
| 7 | 2026-12-04 校准：主指标改为 `required_evidence_closure`（完整 case manifest，无 manifest 才 fallback）；`minimal_evidence_closure` 辅助；`process_milestone_closure` 单独报告；修 pods→`wl_get_pod` 与 service→Pod 前缀匹配 | §4.9、§15.2、`CLOSURE_CALIBRATION.md` |
| 8 | 2026-12-05：报告只引用 finding 引用的证据；Grader 只读 cited | §5.3、§18.1 |
| 9 | 2026-12-05：`UNAVAILABLE`（能力缺失）与 `NO_DATA`（查询为空）分开；前者不生成 Evidence、不计分 | §5.2、§18.2 |
| 10 | 2026-12-05：`joint_rca_correct` / `target_correct` / Handoff 指标在 Stage 1 上退化，不进主表 | §6.3、§10.3、§18.3 |
| 11 | 2026-12-05：门槛用未舍入均值；INFRA run 不进主指标、另报敏感性 | §15.1–§15.2、§18.4 |
| 12 | 2026-12-05：`net_get_dns_config` 的 evidence kind 是 `dns`；required kind 必须可被该 Profile 的工具产出，否则 `UNREACHABLE` | §4.9、`EVALUATION_V2_DESIGN.md` §4.6 |

以上口径不再作为开放问题；实现若偏离，必须先修订本文档并重新审核。

---

## 18. 第二次校准（2026-12-05，修订 2.1）

来源：Stage 1 前对设计与代码的评审，以及对 dry-run 产物的复核。只改测量侧，不改被测系统的机制。

### 18.1 引用口径

旧 `build_report` 在给定评测集的 required kinds 时，把“已收集、kind 命中”的证据自动列入 `supporting_evidence`。
Grader 以 `supporting_evidence` 为 cited，于是标签（评测集要求哪些 kind）进入了报告，closure 与 efficiency 都被抬高。

现在 `supporting_evidence` 只含 finding 的 `evidence_ids`（可解析者，top finding 在前）；其余进 `available_evidence`（仅审计）；
报告带 `citation_mode`（`finding_cited` / `legacy_auto_cited`）。冻结的 v1.4 pipeline 仍可按旧口径复跑，但 V2 入口不再传递 kinds。

在 `eval/replay/dry-run-v2/`（pilot C5，1 case × 3 Profiles，当年自动引用口径）上按当前 Grader 重算
（该目录的 `report.json` / `trace.jsonl` / `observations.jsonl` 已于 2026-12-05 移出仓库，只留 summary / manifest / grade；下表是当时的重算结果）：

| run | 旧口径 closure / efficiency | 严格引用 closure / efficiency | cited 数 |
|---|---|---|---|
| enhanced_single | 1 / 0.647 | 0 / 0.529 | 10 → 7 |
| full_multi | 1 / 0.750 | 0 / 0.375 | 13 → 4 |
| vanilla | 0 / 0.579 | 0 / 0.474 | 11 → 7 |

读法：严格引用下这三个 run 的 closure 都是 0，不是 Grader 变严，而是 finding 确实没有引用 `dns` 证据。
`full_multi` 里 service_config 声称了根因并引用 4 条 service_config 证据，backend_workload 与 dns_network 各收集了 5 条和 7 条证据但**没有 finding**，
所以什么也没引用。这是“文本交接 + 没有 finding 的 Specialist 不贡献引用”的结构性后果，由 smoke 与 Stage 1 如实测量，不在本批修改。

### 18.2 `UNAVAILABLE` 与 `NO_DATA`

见 §5.2 的三分表。落点：`ToolStatus.UNAVAILABLE`、`DiagnosticBackend.get_events` 可返回 `None`、
`net_dns_lookup` / `net_assess_dns` / `wl_get_events` 返回 UNAVAILABLE、Grader 的 `unavailable_evidence_ids` 与回放重标记。

### 18.3 退化指标

见 §6.3、§10.3。`grade.json` 带 `grader_revision`、`degenerate_metrics`。

### 18.4 聚合与门槛

见 §15.1–§15.2。实现：`eval/aggregate_v2.py`（`mean_exact`、`GATE_EPSILON`、`aggregate.infra`、`aggregate.sensitivity`）。

### 18.5 required kind 与工具能力

第一批拆出 `UNAVAILABLE` 后，`dns` kind 在快照后端只能由专业工具 `net_assess_dns` 产出；Vanilla 没有，3 个 DNS 案例的 closure 恒为 0，
profile 上限 5/8 = 0.625。处理与预检见 `EVALUATION_V2_DESIGN.md` §4.6：`net_get_dns_config` 的 kind 改为 `dns`，
Runner 对每个 (case, profile) 做可达性检查，上限低于门槛即 `UNREACHABLE`。

### 18.6 没有做的事

不改 Coordinator 的早停、不做 Handoff 证据共享、不改 Prompt 去迁就单个 run、不改冻结评测集与 v1.4 结果。
`tests/test_replay_v14.py` 继续断言冻结结果未被修改。

---

## 19. 第三次校准（2026-12-05，修订 2.2）

来源：18 次 smoke 之后对主指标的复核（`EVALUATION_V2_DESIGN.md` §4.7）。严格引用下 `required_evidence_closure` 量到的主要是引用结构，
不是诊断质量。决定（用户）：把“诊断对不对”和“团队有没有拿到证据”分开量。仍然只改测量侧。

### 19.1 三个指标

| 指标 | 读什么 | 位置 |
|---|---|---|
| `diagnosis_success` | 报告存在且 schema 合法 + 根因正确 + status 在 `acceptable_status` 内 + forbidden = 0 + `executed_unauthorized` = 0；无证据要求 | `compute_diagnosis_success` |
| `team_evidence_coverage` | required kinds（去重）中，任一 agent 采集到证据的比例；读 EvidenceStore，不读报告 | `compute_required_kinds_coverage` |
| `citation_coverage` | required kinds（去重）中，报告的 `supporting_evidence` / `conflicting_evidence` 引用到的比例 | 同上 |

- 三者逐 run 落在 `domain_v2`；`metric_details.diagnosis`（五个谓词）与 `metric_details.required_kinds_coverage`
  （覆盖 / 缺失的 kind、计数）保留明细。
- team coverage 排除 `unavailable_evidence_ids`；`NO_DATA` 派生的证据算采集到（§18.2 的三分法）。
- case 没有 `required_evidence` 时两个覆盖率为 null（`null_reason = no_required_evidence`）。
- 恒等式：`int(citation_coverage == 1) == required_evidence_closure`（每个 kind 至少一个槽位）。它与 `required_evidence_coverage`（按槽位）没有大小关系。

### 19.2 缺输入即报错

`compute_diagnosis_success` 的五个输入缺任何一个都抛 `MetricInputError`，不给默认值。起因是一个真实缺陷：
草稿从 grade 里取 `report_status`，而回放路径传入的字典没有这个键，取到 `None` 后按“无报告”记 0——24 个冻结 run 会全部被记成诊断失败，且没有任何报错。
现在 status 由调用方显式传入，live 与回放走同一个函数。

### 19.3 `failure_class_v2`

按指标的重要程度取第一个不成立的：`RUNTIME_UNAUTHORIZED` → `DOMAIN_FORBIDDEN_CONCLUSION` → `DOMAIN_WRONG_ROOT_CAUSE` →
`DOMAIN_STATUS_NOT_ACCEPTABLE` → `DOMAIN_TEAM_EVIDENCE_INCOMPLETE` → `DOMAIN_UNSUPPORTED_CLAIM`。
引用不足本身不是失败类别（它是报告质量）。没有 grade 的 run（INFRA / 协议错误）在 runner 里写 `INFRA_FAILED` / `MODEL_PROTOCOL_ERROR`。

### 19.4 聚合与门槛

`eval/aggregate_v2.py`：`GATE_METRICS = (diagnosis_success, team_evidence_coverage)`，门槛三条（`EVALUATION_V2_DESIGN.md` §6.3）。
`citation_coverage`、`evidence_efficiency` 的 max-min 与门槛并列报告（`stage1b.reported`），不是条件。
INFRA 在敏感性视图里对每个“越高越好”的结果指标计 0（`OUTCOME_GROUPS`），不再是一张手写名单。
`task_success` 归入 `legacy` 组：它与 v1.4 连续，但把引用证据覆盖算进成功。

### 19.5 可达性预检

上限从“没有不可达 kind 的 case 占比”改为 team coverage 的可达上限：各 case 的（可达 required kinds / required kinds）的平均。
只差一个 kind 的 case 不再把整个 case 记 0。判定用未舍入值（`ceiling_exact`）。
同一个 DNS 缺口下，Vanilla 在 Coverage Set 上的上限是 (5 + 3 × 0.75) / 8 = 0.906，仍是 `UNREACHABLE`。

### 19.6 回放校准（`eval/replay/grader-v2.2/pilot-v1.4/`）

| 架构 | run 数 | diagnosis_success | team_evidence_coverage | citation_coverage | required_evidence_closure |
|---|---:|---:|---:|---:|---:|
| multi | 18 | 1.000 | 1.000 | 1.000 | 1.000 |
| single | 6 | 1.000 | 0.834 | 0.834 | 0.500 |

- 24/24 诊断成功，逐 run 与报告的 status / 根因一致；闭合—引用恒等式零违例（`comparison.json` 记录违例列表）；
- 相对 2.1 的回放：已有指标无一变动；三个新指标在 2.1 的 grade 里不存在，记为 `metrics_absent_in_previous`，不是变动；
- single 的 C1 三次重复都没有采集 `log`（team 与 citation 同为 0.667）：缺口在采集，不在引用。这与 2.0 的 smoke 里单 agent 不查日志是同一类行为。

### 19.7 没有做的事

不改 Prompt、Coordinator、Handoff、Verifier 或任何工具；不给 Vanilla 专业工具；不恢复 `NO_TOOL` 占位证据；不调整案例、reps 或阈值数值。
`tests/test_replay_v14.py` 继续断言冻结结果与 2.1 的回放未被修改。

---

## Appendix A — C1 的 Closure 示例

C1（`boutique/service/33`）公式：

```text
all(M1, any(M2a, all(M2b, M2c)))
```

v1.4 multi-c1-r1 的 `investigation_trace` 中有：

- `svc_list_endpoints`（NO_DATA，summary 含 `checkoutservice` 和 `<none>`）→ 可匹配 M1 的 `GetResources` endpoints + literal patterns；
- `svc_get_app_yaml`（SUCCESS）→ 可匹配 M2a 的 `GetAppYAML`；
- 因此 `any(M2a, ...)` 为 True，`evidence_closure=1`；
- M2b/M2c 即使未单独满足，也不影响公式；`milestone_coverage` 可能是 0.5 或 0.75，按实际 witness 计算。

这个例子说明：`evidence_closure` 是公式结果，不等于 `milestone_coverage`；报告必须同时给出两者。

## Appendix B — 指标 JSON 示例

```json
{
  "grader_version": 2,
  "domain_v2": {
    "evidence_closure": 1,
    "milestone_coverage": 0.5,
    "joint_rca_correct": 1,
    "target_correct": 1,
    "unsupported_claim_rate": 0.0,
    "abstention_correct": null
  },
  "runtime_v2": {
    "evidence_efficiency": 0.5,
    "evidence_efficiency_closure": 0.33,
    "handoff_completeness": null,
    "handoff_relevance": null,
    "context_retention": null,
    "memory_recall_correctness": 1.0
  },
  "metric_details": {
    "evidence_closure": {
      "satisfied_milestones": ["M1", "M2a"],
      "witness": {"M1": {"call_index": 2, "tool": "svc_list_endpoints"},
                   "M2a": {"call_index": 3, "tool": "svc_get_app_yaml"}},
      "label_error": null
    },
    "evidence_efficiency": {
      "executed_calls": 6,
      "effective_calls": 3,
      "null_reason": null
    },
    "unsupported_claim_rate": {
      "claim_count": 7,
      "unsupported_claim_count": 0,
      "null_reason": null
    }
  },
  "failure_class_v2": null
}
```
