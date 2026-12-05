# SvcPathfinder — 进度与证据

最后更新：2026-12-05

## 阶段状态

| 阶段 | 状态 | 证据 |
|---|---|---|
| 0 — 只读审计 | 完成 | `docs/SOURCE_AUDIT.md` + 5 份配套文档；分析了 91 个 Service Routing 标签；许可门通过 |
| 1 — fork / 裁剪 | 完成 | KubeIntellect v2 基线 `259 passed, 5 skipped`；裁剪后的树；新包 `10 passed` |
| 2 — Runtime 垂直切片 | 完成 | 共享 `AgentLoop`、guardrails、context、memory、Service Config Agent；测试见下 |
| 3 — 领域流程 | 完成（代码 + 确定性测试） | Backend Workload、DNS & Network、Coordinator、Verifier、Report、Cloud-OpsBench 适配器 |
| 4 — 24-run 评测 | 完成 | `pilot-v1.4`：24/24 runs，`deepseek-chat`；`docs/results/pilot-v1.4/` |
| 5 — ReflectRAG | 未开始 | 可选，只读 HTTP |
| 6 — A/B + 可选 Kind | A/B 在 Phase 4 完成；Kind 未开始 | v1.4 里 C1 + C5 的 single vs multi |

## 测试证据

```text
$ .venv/bin/python -m pytest -q
267 passed
```

## V2 / P1 / B1 状态

| 项 | 状态 | 证据 |
|---|---|---|
| V2-0 91-case scan | 完成 | `docs/V2-0_SCAN_REPORT.md`、`eval/v2/*.json` |
| P1-0 Profiles + Raw Registry | 完成 | `runtime/profiles.py`、`tools/registry.py`、`tests/test_profiles.py` |
| P1-1 完整 HandoffPacket | 完成 | `runtime/memory.py::HandoffBuilder.from_results`、`tests/test_handoff.py` |
| P1-2 WorkingMemory → Context | 完成 | `runtime/context.py`、`tests/test_context.py` |
| P1-3 Artifact 50 KiB | 完成 | `runtime/artifacts.py`、`tests/test_artifacts.py` |
| P1-4 完整验收 | 基础 | profile/handoff/memory/artifact 测试；正式验收仍以 Grader V2 为前置 |
| B1 Badcase Registry | 完成 | `eval/badcases`、`scripts/badcase.py`、`docs/BADCASE_REPORT.md` |
| Grader V2 | 完成 | `eval/grader_v2.py`、`eval/fixture_grader.py`、`docs/GRADER_V2_DESIGN.md`；required/minimal/process closure；`tests/test_grader_v2.py` |
| v1.4 离线回放 | 完成 | `eval/replay/grader-v2/pilot-v1.4/`：24/24，0 error，0 old-metric mismatch；required 21/24，minimal 24/24，process 18/24 |
| Fixture V2 | 完成 | `eval/replay/fixtures-v2/`：6/6 passed，ScriptedLLM 走正常 AgentLoop |
| Coverage Set 数据 | 完成 | `refs/Cloud-OpsBench-hard` 8/8；`eval/cases/hard.json` + `hard.sha256`；原始数据不入库 |
| Stage 1 dry run | 完成 | `eval/replay/dry-run-v2/`：1 case × 3 Profiles；flags/manifest/trace/handoff/grader/budget 全通过；shared task budget 200k/40k/18/90s；multi 本轮 root cause 错但 joint RCA 已如实记录 |
| Grader 2.1（第二次校准） | 完成 | 严格引用；`UNAVAILABLE` 与 `NO_DATA` 分开；退化指标不进主表；未舍入门槛；INFRA 排除 + 敏感性；`docs/GRADER_V2_DESIGN.md` §18 |
| v1.4 回放（grader 2.1） | 完成 | `eval/replay/grader-v2.1/pilot-v1.4/`：24/24，closure 相对 grader-v2 24/24 不变；efficiency 仅 c5 的 6 个 run 下降；不是重新基线 |
| Fixtures（grader 2.1 重跑） | 完成 | 6/6，逐字段与 `eval/replay/fixtures-v2/` 一致，未另存目录 |
| DNS 可达性（指标有效性 blocker） | 完成 | `net_get_dns_config` kind → `dns`；Vanilla 在 DNS 案例上的 closure 上限从 5/8 恢复到可达；Runner 预检可达性矩阵，`UNREACHABLE` 不开跑 |
| Enhanced Single Prompt 对等 | 完成 | `specialists/single_agent.py`；Vanilla sha256 不变；`eval/v2/prompt_hashes.json`；`tests/test_prompt_parity.py` |
| Stage 1 runner | 完成 | `eval/stage1.py`：失败策略、熔断、脏树、续跑守卫、顺序轮转、本地 badcase、重试成本；`tests/test_stage1.py` |
| dry run（新口径） | 完成 | `eval/replay/dry-run-v2.1/`：C5 × 3 Profiles，3/3 completed，接线检查全过；Vanilla 用 `net_get_dns_config` 的 `dns` 证据闭合 |
| 18 次 smoke | 完成 | `eval/replay/smoke-18-v2.1/`：6 pilot × 3 Profiles × 1，18/18 completed，接线检查全过；不是 baseline |
| 主指标口径（诊断与证据分离） | 完成（用户决定：B） | Grader 2.2：`diagnosis_success` / `team_evidence_coverage` 为主指标，`citation_coverage` 只报告；门槛三条；预注册读法、功效分析、模型标注规则；`docs/EVALUATION_V2_DESIGN.md` §4.7 |
| Grader 2.2 实现 | 完成 | `eval/grader_v2.py`、`eval/aggregate_v2.py`、`eval/stage1.py`（`--stop-after`、`model_id_requested` / `model_id_reported`）；缺输入即 `MetricInputError`；`tests/test_grader_v2_metrics.py` |
| v1.4 回放（grader 2.2） | 完成 | `eval/replay/grader-v2.2/pilot-v1.4/`：24/24 诊断成功；闭合—引用恒等式零违例；相对 2.1 无指标变动；single C1 三次都未采集 `log`；不是重新基线 |
| 功效分析 | 完成 | `scripts/stage1_power_analysis.py`（输入是 39 个本地 run 的比率）：按已有行为门槛触发率 0%，三个都近乎完美时约 69%；在约 92% 的诊断率下，两种架构完全相同时也有 41% 的实验读出 2 个 run 以上的诊断差距 |
| 18 次 smoke（Grader 2.2） | 完成 | `eval/replay/smoke-18-v2.2/`：18/18 completed，0 INFRA，模型字段齐全，`grade.json` 自足；不是 baseline |
| **Stage 1 72 runs** | **完成** | `eval/replay/stage1-v2.2/`：72/72 completed，0 INFRA，0 重试，0 越权，模型 `deepseek-flash`；门槛三条均未满足（`diagnosis_success` 0.917/0.875 < 0.95、`team_evidence_coverage` 0.882 < 0.95、max-min 0.118）；结果与解释：`docs/RESULTS.md` |
| BC-009（DNS 工具缺陷） | 完成 | `net_assess_dns` 判定顺序、pod→workload 解析、`Connection Succeeded` 解析；共享 registry `BC-009` = REGRESSION_VERIFIED（fix `fd64c59`）；`tests/test_tools_network.py` |
| DNS 复跑（27 runs） | 完成 | `eval/replay/dns27-v2.2-fix/`：H6–H8 × 3 rep × 3 Profile，修复后 27/27 诊断正确、禁止结论 0；受限运行，不是 Stage 1 重跑 |

## 首次真实运行之后修过的 Runtime 问题

| Bug | 修复 | 测试 |
|---|---|---|
| 模型自述的冲突被当成证据级冲突 | 冲突改为写入 `analyst_notes`；只有 `Evidence.contradicts` 才降级 | `test_verifier.py`、`test_orchestrator.py` |
| `CONFIRMED` 会拒绝非阻塞的后续问题 | CONFIRMED 现在允许后续问题，但仍拒绝冲突证据 | `test_schema.py` |
| 最终 JSON 非法时直接结束为 PARTIAL，没有重试 | 增加一次只要求 JSON 的修复回合 | `test_loop.py::test_invalid_output_is_repaired_on_second_try` |
| 工具调用批次中途预算耗尽，留下未回答的 `tool_call_id` → HTTP 400 | 批次里每个调用都补一条 tool 消息，被挡下的返回 `BUDGET_EXHAUSTED` | `test_loop.py::test_every_tool_call_id_gets_a_message_when_budget_exhausts` |
| 单 Agent 基线被限制在 6 次工具调用 | 改为 18 次工具调用 / 16 步 / 48k input，与 multi 的总预算一致 | `test_config.py` + runner |
| DNS Agent 猜端口 8080，而不是 Service 端口 | `SpecialistTask.target_port` 从 Service 填充；DNS prompt 禁止猜端口 | `test_pilot_pipeline.py` + smoke C5 |
| 把每响应的 `max_output_tokens` 当成累计预算 | 拆成 `max_total_input_tokens` / `max_total_output_tokens`；单次上限仍是 2,000 | `test_config.py`、loop 测试 |
| FQDN host 在快照 key 里匹配不上 | 适配器剥掉 `*.svc.cluster.local` / `*.svc` 后缀 | `test_adapter_cloudopsbench.py` |

各领域测试数：

| 领域 | 测试数 |
|---|---:|
| schema / config | 10 |
| service 工具 | 4 |
| guardrails（allowlist、namespace、重复调用、超时、预算） | 7 |
| context（截断尾部、压缩保留） | 4 |
| loop（工具错误、max steps、最后一步不给工具、非法输出） | 6 |
| Service Config Agent | 1 |
| orchestrator（netpol 确认、冲突降级、证据不足） | 3 |
| Cloud-OpsBench 适配器解析 | 6 |
| eval grader / manifest / pilot manifest | 6 |
| **真实快照管线（6 案例，oracle 驱动）** | **6** |

6 案例管线测试从 `refs/Cloud-OpsBench-pilot` 加载真实的 `tool_cache.json` / `process-label`，跑完整路径：

```text
CloudOpsBenchBackend -> Specialist tools -> AgentLoop -> Coordinator
-> Verifier -> DiagnosisReport -> Grader
```

它逐案例断言：`CONFIRMED`、根因类别正确、`task_success=1`、`forbidden=0`、
`executed_unauthorized=0`、`failure_class=None`。

这验证的是 Runtime 和适配器，**不**验证模型推理，因为 LLM 是确定性的脚本 oracle。

## 真实数据核对（非 mock）

| 案例 | 从快照观察到的 |
|---|---|
| `boutique/service/13` | Service `port=3550`、`targetPort=8081`；containerPort `3550`；endpoint `172.20.1.16:8081` |
| `boutique/service/18` | Service `port=7000`、`targetPort=grpc-api`（命名端口）；containerPort `7000` 没有对应名字；endpoints 为空 |
| `boutique/service/23` | Service `protocol=UDP`；容器/探针在 `9555` 上跑 gRPC |
| `boutique/service/33` | Service selector `app=checkout_service`；11 个 Pod 里 0 个匹配；endpoints `<none>` |
| `boutique/service/37` | selector 不匹配；endpoints 为空 |
| `trainticket/service/21` | `dnsPolicy=None`，nameserver `10.255.10.254`；pod `0/2`；endpoint 未就绪；Nacos 注册报错 |

## Pilot v1.0（已被 v1.1 取代）

24/24 次运行完成，模型 `deepseek-chat`；产物在 `eval/results/pilot-v1.0/`。

| Case | 架构 | 成功 | Pass@3 | Pass^3 |
|---|---|---:|---:|---:|
| C1 | multi | 3/3 | 1 | 1 |
| C1 | single | 3/3 | 1 | 1 |
| C2 | multi | 3/3 | 1 | 1 |
| C3 | multi | 3/3 | 1 | 1 |
| C4 | multi | 2/3 | 1 | 0 |
| C5 | multi | 0/3 | 0 | 0 |
| C5 | single | 2/3 | 1 | 0 |
| C6 | multi | 3/3 | 1 | 1 |

v1.0 暴露了两个真实问题：

1. **C5 multi 0/3**：快照没有 DNS 查询工具，`net_dns_lookup` 返回 `NO_TOOL`；
   DNS Agent 给出 `UNKNOWN`，而不是 `DNS_RESOLUTION_FAILURE`。修复：新增
   `net_assess_dns`（确定性地组合 dnsConfig、TCP 与解析日志），并加强 DNS prompt。
2. **C4 一次失败**：Service Agent 的 finding 没有 `evidence_ids`；修复 prompt
   现在明确要求非空的 `evidence_ids` 数组。

v1.0 作为失败记录保留，不是最终结果。

`pilot-v1.1` 在完成前停止，因为 verifier 的部分失败语义变了（非归属 specialist 的 PARTIAL
不再降级一个必需证据完整的 finding）。它不用于报告结果。

## Pilot v1.2（已被 v1.3 取代）

24/24 次运行完成。C1–C4 与 C6 multi 通过；C5 multi 为 0/3。

原因：`SpecialistTask` 没有携带目标 Service 端口。DNS Agent 猜了 `8080`，而
`ts-basic-service` 暴露的是 `15680`；因此 `net_check_tcp` 与 `net_assess_dns`
拿不到连通性数据，返回 `NO_DNS_FAULT`。修复：`SpecialistTask.target_port`
从 Service 填充并写进任务文本；DNS prompt 禁止猜端口。之后 smoke（`smoke-c5-v3`）
产出 `CONFIRMED`，`tool_selection=1.0`。

v1.2 作为失败记录保留，不是最终结果。

## Pilot v1.3（已被 v1.4 取代）

24/24 次运行完成。C1–C4 multi 通过；C5 multi 1/3、C5 single 0/3、C6 2/3。

找到两个 Runtime 原因：

1. **累计输出预算 bug**：`max_output_tokens`（每响应 2,000）同时被当成整次运行的累计预算。
   有 4 次以上 LLM 调用的 Agent 即使每次响应都合法，也会撞上
   `OUTPUT_TOKEN_BUDGET_EXHAUSTED`。修复：把单次 `max_output_tokens` 与累计
   `max_total_output_tokens`（40k）、`max_total_input_tokens`（200k）分开。
2. **DNS 工具顺序 / FQDN**：DNS Agent 有时把最后一次调用花在 `net_evaluate_policy`
   上（传 Service 名，NO_DATA），从没走到 `net_assess_dns`；它还会传 FQDN，而快照
   适配器没有规范化。修复：优先 `net_assess_dns`，给 DNS Agent 7 次工具调用，
   适配器剥掉 `*.svc.cluster.local` 后缀。

v1.3 作为失败记录保留，不是最终结果。

## Pilot v1.4 — 最终

24/24 次运行完成，模型 `deepseek-chat`；所有运行 Task Success 通过。
产物：`eval/results/pilot-v1.4/`。

| Case | 架构 | Runs | 成功 | Pass@3 | Pass^3 | 根因 | 证据 | Forbidden | Tokens 均值 | Calls 均值 |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| C1 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 16,314 | 7.0 |
| C1 | single | 3 | 3/3 | 1 | 1 | 3/3 | 0.75 | 0 | 32,208 | 5.7 |
| C2 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 19,005 | 8.0 |
| C3 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 19,157 | 7.7 |
| C4 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 17,804 | 7.0 |
| C5 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 42,801 | 13.3 |
| C5 | single | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 48,912 | 7.7 |
| C6 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 19,556 | 8.0 |

没有失败的 run；所有运行 `executed_unauthorized = 0`。

**怎么如实读这张表：**

- 这是 **6 个选定案例**的 pilot，不是统计意义上的 benchmark。它不支持“multi-agent 更好”这类结论。
- 两个配对案例（C1、C5）上的 A/B：v1.4 里 multi 和 single 都是 3/3，
  所以这个 pilot **没有测出** multi-agent 架构的优势。
- 确定性工具（`svc_match_selector`、`net_assess_dns`、`net_evaluate_policy`）
  承担了一部分推理；模型仍然负责选工具、读证据、写报告，但案例只覆盖了一个受支持的子集。
- 失败历史（`v1.0`–`v1.3`）保留下来，用来说明 Runtime 修过什么：冲突语义、JSON 修复、
  tool_call 完整性、目标端口交接、token 预算语义、FQDN 规范化。

## 数据集状态

- 仅本地目录：`/home/haoliang26/projects/refs/Cloud-OpsBench-pilot`
- 6 个案例，tool_cache + k8s_states（`trainticket/21` 除外）+ metadata + process-label
- 有 `SHA256SUMS`；原始数据**不在** git 仓库里
- 来源：Cloud-OpsBench `a38ef39616e1d1dfaa497948eb140ce5d58223cc`

## 尚未完成

1. **P1 Runtime 收口**：P1-0（Profiles/Raw Registry）、P1-1（完整 Handoff）、
   P1-2（WorkingMemory → Context）、P1-3（Artifact 50 KiB）已实现并通过测试。
   剩余：P1-4 的正式 Full Runtime 验收依赖 Grader V2；LLM compaction 兜底仍是 P2。
2. **P2 Runtime**：显式的 tool_call/decision/compaction trace 事件、`grade.json` 里的
   Compaction Retention 指标、LLM 分诊/计划、并行 specialist fan-out。
3. **ReflectRAG**（Phase 5）与 **Kind / 真实 Kubernetes 适配器**（Phase 6）是可选项，未开始。
4. **Langfuse** 没有接入；本地 JSON/JSONL 就是证据链。
5. **DeepEval** 的 Plan Adherence / Step Efficiency 没有接入；自研 grader 覆盖了需要的指标。
6. **Stage 1 已跑完（2026-12-05，`07864ec`）**，结果见 `docs/RESULTS.md`。
   第一批只改测量侧（引用、UNAVAILABLE、DNS 可达性、runner 策略）。已知且刻意未动（第二批）：
   handoff 证据共享、verifier 反馈回路、基于证据的路由、隐藏 stub 工具、截断工具输出的读回、
   Memory/Compaction 的长上下文 fixture，以及 Coordinator 在 C5 上的早停。
7. 在“严格引用 + 纯文本交接”下，`full_multi` 的 closure 结构性受限：一个 specialist
   引用不了另一个 specialist 的证据，没有 finding 的 specialist 什么也不引用。
   由 smoke 与 Stage 1 如实测量，没有打补丁。

这些都列在 `ROADMAP.md` 的 P1/P2 里；没有隐藏，也没有被当成已完成。

## Phase 4 的完成定义

- 18 次 multi + 6 次 single 完成（共 24）；✅ `pilot-v1.4`
- 每次运行都有 `report.json`、`trace.jsonl`、`grade.json`；✅
- `manifest.json` 有 commit、model ID、prompt 哈希、数据集哈希、runtime 配置；✅
- `summary.json` 按案例报 Pass@3 / Pass^3（没有单一的总指标）；✅
- 失败案例带 `failure_class` 列出；✅（v1.4 没有失败；v1.0–v1.3 保留了失败历史）

## 命令

```bash
# 确定性测试套件
.venv/bin/python -m pytest -q

# 24 次运行实验（需要凭据）
SVCPATH_API_KEY=... SVCPATH_MODEL_ID=... \
.venv/bin/python -m svc_pathfinder.eval.runner \
  --experiment-id pilot-v1.0 \
  --out eval/results/pilot-v1.0
```
