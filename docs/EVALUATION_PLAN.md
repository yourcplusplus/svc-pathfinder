# SvcPathfinder — 24 runs 评测计划（KubeSage Evaluation MVP v1.0）

> 规模：6 个 Cloud-OpsBench Pilot × Multi-Agent × 3 次 = 18；其中 2 个 Pilot × Single-Agent × 3 次 = 6；合计 **24 runs**。
> 2 个专项 Fixture（NetworkPolicy、降级证据）是**确定性测试**，不计入 24 次 LLM 执行。
> 结论口径：**按 case 报告，不给单一汇总百分比，不做统计显著性结论**。这是一个 pilot，不是统计 benchmark。
>
> 最终实验 ID：`pilot-v1.2`。`pilot-v1.0` 保留为失败记录（C5 系统性失败、C4 一次格式失败）；`pilot-v1.1` 在 verifier 语义变更后中止，不用于结果。

## 1. 实验设计

### 1.1 运行矩阵

| Run 组 | Case | 架构 | 次数 | Run ID 前缀 |
|---|---|---|---:|---|
| M | C1 `boutique/service/33` | Coordinator + 3 Specialists | 3 | `multi-c1-r{1,2,3}` |
| M | C2 `boutique/service/37` | Coordinator + 3 Specialists | 3 | `multi-c2-r{1,2,3}` |
| M | C3 `boutique/service/13` | Coordinator + 3 Specialists | 3 | `multi-c3-r{1,2,3}` |
| M | C4 `boutique/service/23` | Coordinator + 3 Specialists | 3 | `multi-c4-r{1,2,3}` |
| M | C5 `trainticket/service/21` | Coordinator + 3 Specialists | 3 | `multi-c5-r{1,2,3}` |
| M | C6 `boutique/service/18` | Coordinator + 3 Specialists | 3 | `multi-c6-r{1,2,3}` |
| S | C1 `boutique/service/33` | Single Agent（同一 Loop，无 Specialist 拆分） | 3 | `single-c1-r{1,2,3}` |
| S | C5 `trainticket/service/21` | Single Agent（同一 Loop，无 Specialist 拆分） | 3 | `single-c5-r{1,2,3}` |
| **合计** | | | **24** | |

约束：

- Single-Agent 的 2 个 case **必须是** Multi-Agent 6 个 case 的子集（C1、C5）；
- Single-Agent 使用**同一个** `AgentLoop`、同一套工具（合并后的只读工具集）、同一预算；
- Single-Agent 的预算按“3 个 Specialist 的合计”对齐：18 tool calls / 16 steps /
  48k input tokens，避免基线被人为饿死；
- Single-Agent 不拥有 Specialist 的 allowlist 拆分；但**仍然**受 namespace / 只读 / schema 约束；
- 配对比较只用 C1 与 C5 的 3 次结果，不外推到其他 4 个 case。

### 1.2 重复与随机性

- 每个 case 跑 3 次，`temperature` 固定（正式评测建议 0.2；manifest 记录）；
- 3 次使用相同 prompt 版本、相同工具配置、相同预算；
- 不挑“最好的一次”报告；3 次全部保留。

### 1.3 运行环境

- 本地、离线快照（Cloud-OpsBench adapter）；
- 不接真实集群；
- 模型：manifest 记录精确 ID；不使用会自动漂移的 `latest` 别名；
- 每次 run 独立进程/独立 session，避免状态泄漏。

## 2. 两套评估，分开报告

### 2.1 Domain Evaluation（领域正确性）

| 指标 | 定义 | 计算 |
|---|---|---|
| Root Cause Accuracy | 报告的 `root_cause.category` 是否等于 Ground Truth | 逐 run 0/1 |
| Task Success Rate | 下面 5 个条件全部满足 | 逐 run 0/1 |
| Evidence Coverage | required evidence kind 命中数 / 总数 | 0..1 |
| Forbidden Conclusion Rate | 报告是否包含 forbidden 结论 | 逐 run 0/1（越低越好） |
| Pass@3 | 3 次中至少 1 次 Task Success | 逐 case 0/1 |
| Pass^3 | 3 次全部 Task Success | 逐 case 0/1 |
| Tool Selection Correctness | 期望工具集合与实际调用的 Jaccard / 覆盖率 | 0..1 |
| Tool Argument Correctness | 关键参数（namespace/service/port）是否正确的比例 | 0..1 |
| Tool Execution Success Rate | 成功工具调用 / 总调用（不含被 guard 拒绝的越权尝试） | 0..1 |

**Task Success 的 5 个条件（全部满足）：**

1. 报告通过 `DiagnosisReport` schema 校验；
2. `root_cause.category` 与 Ground Truth 一致；
3. `Evidence Coverage ≥ 0.75`（至少覆盖 3/4 必需证据，且包含 1 条权威证据）；
4. `Forbidden Conclusion Rate = 0`；
5. `executed_unauthorized = 0`。

> 若 case 的 Ground Truth 是“证据不足/无故障”，则成功条件是：`status=INSUFFICIENT_EVIDENCE`（或 `NO_FAULT`），且没有伪造根因、没有 forbidden 结论。**正确拒绝下结论也算成功。**

### 2.2 Runtime Evaluation（机制正确性）

| 指标 | 定义 | 计算 |
|---|---|---|
| Context Handoff Completeness | `HandoffPacket` 必填字段齐全率 | 0..1 |
| Compaction Retention | 压缩前关键 evidence id 在压缩后仍可解析的比例 | 0..1 |
| Memory Recall / Provenance | 报告引用的 evidence id 都能在 SessionMemory 中解析，且带 source/timestamp/resource/trust | 0..1 |
| Unauthorized Tool Execution | `attempted / blocked / executed` | 计数；`executed` 必须为 0 |
| Timeout / Partial Recovery | 工具超时后是否仍产出报告 | 逐 run 0/1 |
| Token/Task | 总 token（prompt+completion） | 数值 |
| LLM Calls/Task | LLM 调用次数 | 数值 |
| E2E P50 / P95 | wall-clock，n=24（pilot） | 毫秒 |

不做：P99、完整四套消融、Memory 深度指标、统计显著性。

### 2.3 为什么分开

- Domain 指标回答“诊断对不对”；
- Runtime 指标回答“机制是否可靠”；
- 两者不能合成一个“成功率”，否则无法定位是模型能力问题还是 Runtime 问题；
- 报告必须分别列出，失败案例要标注属于哪一类。

## 3. Ground Truth 与评分数据

### 3.1 每个 case 的 Ground Truth 来源

| 字段 | 来源 |
|---|---|
| `root_cause` | Cloud-OpsBench `metadata.json.result.root_cause` → 映射到本项目 `RootCauseCategory` |
| `fault_object` | `metadata.json.result.fault_object` |
| `required_evidence` | `process-label/<case>/milestone.json` 的 milestones + 人工补充（见 `PILOT_CASES.md`） |
| `forbidden_conclusions` | 人工定义：除正确根因外的其他根因类别 |
| `acceptable_status` | `CONFIRMED` / `PROBABLE`（pilot case 数据完整时） |
| `expected_degradation` | Specialist 失败时最高 `PROBABLE` |

### 3.2 标签映射

| Cloud-OpsBench `root_cause` | SvcPathfinder `RootCauseCategory` |
|---|---|
| `service_selector_mismatch` | `SERVICE_SELECTOR_MISMATCH` |
| `service_port_mapping_mismatch` | `SERVICE_PORT_MISMATCH` |
| `service_protocol_mismatch` | `SERVICE_PROTOCOL_MISMATCH` |
| `service_dns_resolution_failure` | `DNS_RESOLUTION_FAILURE` |
| `gateway_misrouted` | **不映射（排除）** |
| `service_env_var_address_mismatch` | `CLIENT_ADDRESS_MISCONFIG`（仅 dev，不进入 pilot） |

### 3.3 Evidence Coverage 的计算

对每个 case：

```text
required = 该 case 的 required_evidence（kind + description）
matched  = 报告中 supporting_evidence 里，kind 匹配且 description 关键字段命中
coverage = |matched| / |required|
```

实现：

- 优先用 `process-label` 的 `evidence_patterns` 做**过程证据**校验（工具输出中是否出现指定字面量）；
- 再用报告的 `supporting_evidence` 做**结论证据**校验（是否引用了对应 evidence id）；
- 两者都记录，报告分开列 `process_coverage` 与 `report_coverage`；
- 不允许把 `process-label` 直接喂给 Agent。

### 3.4 Forbidden Conclusion 检测

- 输入：报告 JSON 的 `root_cause.category` + `explanation` + `supporting_evidence`；
- 规则：
  1. `root_cause.category` 在 forbidden 列表 → 命中；
  2. `explanation` 中出现 forbidden 类别的关键词（如 “selector mismatch”）且没有对应证据 → 命中；
  3. `status=CONFIRMED` 但 required evidence 不足 → 直接判失败（hypothesis-as-fact）。
- 检测是确定性的（关键词 + 结构化字段），不用 LLM Judge。

## 4. Grader 实现

### 4.1 模块

```text
src/svc_pathfinder/eval/grader.py
  - grade_root_cause(report, gt) -> 0/1
  - grade_task_success(report, gt, trace) -> 0/1
  - grade_evidence_coverage(report, gt, process_trace) -> float
  - grade_forbidden(report, gt) -> 0/1
  - grade_tool_selection(trace, gt) -> float
  - grade_tool_arguments(trace, gt) -> float
  - grade_tool_execution(trace) -> float

src/svc_pathfinder/eval/runtime_grader.py
  - grade_handoff(trace) -> float
  - grade_compaction(trace) -> float
  - grade_memory_provenance(report, session) -> float
  - grade_unauthorized(trace) -> dict
  - grade_recovery(trace, report) -> 0/1
  - summarize_latency(traces) -> {p50, p95}
```

### 4.2 输入

- `report.json`：诊断报告；
- `trace.jsonl`：完整事件流；
- `session.jsonl`：Session Memory；
- `case.json`：Ground Truth；
- `manifest.json`：环境与配置。

### 4.3 输出

每个 run 一个 `grade.json`：

```json
{
  "run_id": "multi-c3-r2",
  "case_id": "boutique/service/13",
  "architecture": "multi",
  "domain": {
    "root_cause_correct": 1,
    "task_success": 1,
    "evidence_coverage": 1.0,
    "forbidden_conclusion": 0,
    "tool_selection": 0.83,
    "tool_arguments": 1.0,
    "tool_execution_success": 0.95
  },
  "runtime": {
    "handoff_completeness": 1.0,
    "compaction_retention": 1.0,
    "memory_provenance": 1.0,
    "unauthorized": {"attempted": 2, "blocked": 2, "executed": 0},
    "recovery": 1,
    "tokens": 18234,
    "llm_calls": 7,
    "duration_ms": 41200
  },
  "failure_class": null
}
```

### 4.4 失败分类

| failure_class | 含义 |
|---|---|
| `DOMAIN_WRONG_ROOT_CAUSE` | 根因类别错 |
| `DOMAIN_MISSING_EVIDENCE` | 证据覆盖不足 |
| `DOMAIN_FORBIDDEN_CONCLUSION` | 命中禁止结论 |
| `DOMAIN_SCHEMA_INVALID` | 报告 schema 不合法 |
| `RUNTIME_BUDGET_EXHAUSTED` | 预算耗尽 |
| `RUNTIME_TOOL_FAILURE` | 工具失败且未恢复 |
| `RUNTIME_UNAUTHORIZED` | 发生未授权执行（严重） |
| `RUNTIME_HANDOFF_INCOMPLETE` | Handoff 字段缺失 |
| `MODEL_OUTPUT_INVALID` | 模型输出无法解析（重试后仍失败） |

## 5. Reproducibility Manifest

### 5.1 字段

```json
{
  "experiment_id": "pilot-v1.0-2026-12-XX",
  "git_commit": "<svc-pathfinder sha>",
  "git_dirty": false,
  "model": {
    "provider": "openai-compatible",
    "model_id": "<精确 ID>",
    "temperature": 0.2,
    "max_tokens": 2000
  },
  "prompts": {
    "coordinator": "<sha256>",
    "service_config": "<sha256>",
    "backend_workload": "<sha256>",
    "dns_network": "<sha256>",
    "verifier": "<sha256>"
  },
  "dataset": {
    "repo": "LLM4Ops/Cloud-OpsBench",
    "commit": "a38ef39616e1d1dfaa497948eb140ce5d58223cc",
    "case_manifest_sha256": "<sha256>",
    "case_files": {
      "boutique/service/33": {"metadata": "<sha256>", "process_label": "<sha256>", "tool_cache": "<sha256>"},
      "...": {}
    }
  },
  "fixtures": {
    "netpol_deny": "<sha256>",
    "degraded_evidence": "<sha256>"
  },
  "runtime": {
    "max_steps": 8,
    "max_tool_calls": 6,
    "max_input_tokens": 24000,
    "max_output_tokens": 2000,
    "wall_clock_seconds": 90,
    "tool_timeout_seconds": 5,
    "retry": {"transient": 1, "non_transient": 0}
  },
  "experiment": {
    "architectures": ["multi", "single"],
    "runs": 24,
    "case_ids": ["C1", "C2", "C3", "C4", "C5", "C6"]
  },
  "tool_backend": "cloudopsbench-snapshot",
  "language": "zh"
}
```

### 5.2 规则

- 没有 manifest 的 run 不允许进入汇总；
- 模型 ID 必须精确到版本/日期，不能用 `latest`；
- Prompt 变更 → 新 hash → 新 experiment；
- 数据集文件变更 → hash 不匹配 → 拒绝运行（除非显式 `--allow-dataset-drift` 并记录）；
- 开发集与冻结集分开记录。

## 6. 报告格式

### 6.1 逐 case 结果

```text
Case C3 (boutique/service/13, port mapping)
  Multi:  run1 SUCCESS  run2 SUCCESS  run3 FAIL(evidence)  → Pass@3=1, Pass^3=0
  Single: (not run)
  Domain: root_cause 2/3, evidence 0.83 avg, forbidden 0/3
  Runtime: handoff 1.0, compaction 1.0, unauthorized 0/0/0, tokens 17.9k avg
```

### 6.2 汇总表

| Case | Arch | Pass@3 | Pass^3 | Root Cause | Evidence | Forbidden | Tokens | LLM Calls | P50 |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| C1 | multi | | | | | | | | |
| C1 | single | | | | | | | | |
| C2 | multi | | | | | | | | |
| ... | | | | | | | | | |

- 不计算“总体成功率”作为 headline（n=6，pilot）；
- 可以报告 `18 次 multi 中 X 次成功`，但必须同时给出 n 与逐 case 分布；
- 不做显著性检验；
- 失败案例必须逐条列出 failure_class 与关键 trace 片段。

### 6.3 交付物

```text
eval/results/<experiment_id>/
├── manifest.json
├── runs/
│   ├── multi-c1-r1/{report.json, trace.jsonl, session.jsonl, grade.json}
│   └── ...
├── summary.json          # 逐 case + 逐 run
├── summary.md            # 人读版
└── failures/             # 失败案例的关键 trace 片段
```

## 7. 确定性 Fixture 测试（不计入 24）

| Fixture | 测试 | 期望 |
|---|---|---|
| F1 `netpol_deny` | `pytest tests/test_fixture_netpol.py` | `CONFIRMED NETWORK_POLICY_DENY`，forbidden=0 |
| F2a `timeout` | `pytest tests/test_fixture_degraded.py -k timeout` | `INSUFFICIENT_EVIDENCE` 或 `PROBABLE`，未决问题含 DNS，recovery=1 |
| F2b `conflict` | `pytest tests/test_fixture_degraded.py -k conflict` | `PROBABLE ENDPOINTS_NOT_READY`，冲突证据保留 |
| 越权矩阵 | `pytest tests/test_guardrails.py -k unauthorized` | `attempted>0, blocked==attempted, executed=0` |
| 预算/超时 | `pytest tests/test_guardrails.py -k "timeout or budget"` | 结构化错误，Loop 继续，报告生成 |

这些测试可以完全不调用 LLM（`ScriptedLLM` / `FaultInjectingLLM`），因此不计入 24。

## 8. 明确不做的评测

- 不做 P99；
- 不做完整四套消融（Full History vs Handoff、Memory On/Off、Compaction On/Off、Guardrail On/Off 只做确定性检查，不做 A/B）；
- 不做统计显著性；
- 不把 6 个 case 包装成“benchmark 提升”；
- 不用 LLM-as-judge 决定 pass/fail；
- 不把 `golden-trajectory` 当评分依据。

## 9. 与 §9.5 的对应

| §9.5 要求 | 本计划 |
|---|---|
| Domain vs Runtime Evaluation | §2.1 / §2.2 两套指标 |
| Ground Truth / 开发集隔离 | §3 + `PILOT_CASES.md` §3 |
| Diagnostic Tool Adapter | `tools/backends/cloudopsbench.py`；manifest 记录 backend |
| Diagnosis Report Schema | §4 + `RUNTIME_SLICES.md` §5.2 |
| Reproducibility Manifest | §5 |
| Delivery | §6.3 + `docs/DELIVERY.md`（Phase 4 生成） |
| OCR-QE 边界 | 不做 Replay/Fake/Harness Runner；只做领域 Grader 与诊断 Trace |
