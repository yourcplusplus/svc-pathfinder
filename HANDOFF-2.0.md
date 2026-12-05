# HANDOFF — SvcPathfinder 2.0

> 新对话的第一权威来源是**本地 Git 仓库 + 本文档 + 项目文档**，不是聊天记录。
> 旧对话（1.0–1.4）保留为决策档案；本文件只记录可验证的工程事实与下一步门槛。

## 0. 新对话启动检查（必须先做）

```bash
cd /home/haoliang26/projects/svc-pathfinder
git status
git log --oneline -10
.venv/bin/python -m pytest -q
.venv/bin/python scripts/badcase.py --root eval/badcases verify
```

然后阅读：

- `docs/ARCHITECTURE.md`
- `docs/EVALUATION_V2_DESIGN.md`
- `docs/V2-0_SCAN_REPORT.md`
- `docs/BADCASE_REPORT.md`
- `docs/DELIVERY.md`
- `ROADMAP.md`
- `docs/PROGRESS.md`

如果文档与 `git log` / `pytest` 结果不一致，**以仓库实际状态为准**，先列差异，不要直接改代码。

## 1. 项目定位

SvcPathfinder — Evidence-grounded Multi-Agent Runtime for Kubernetes Service Connectivity Diagnosis。

边界：只做集群内 Service Connectivity；只读；不做完整 K8s、不做 AIOps 平台、不做自动修复、不接生产集群。

## 2. 冻结基线（不可覆盖）

| 项 | 值 |
|---|---|
| v1.4 结果 | `pilot-v1.4`，24/24 Task Success；结果提交 `af06501` |
| v1.4 代码修复 | `8c6d4f1`（预算/FQDN）等；v1.0–v1.3 失败历史保留 |
| V2-0 扫描 | commit `41cbc89`；91/91 Service Routing 案例 |
| Evaluation V2 设计冻结 | commit `07753da` |
| P1 + B1 首版 | commit `d47e6cb` |
| Badcase test evidence + reconcile + HANDOFF | commit `ce28852`（交接时 HEAD） |
| 原始失败记录 | `eval/results/pilot-v1.0`–`v1.3` 保留，不删除 |
| grader-v2 回放 | `eval/replay/grader-v2/pilot-v1.4/`（commit `937fe54`），不覆盖 |
| 第一批测量修正 | 分支 `batch1-measurement`，合入 main；设计见 `docs/EVALUATION_V2_DESIGN.md`「第一批测量修正」 |

## 3. 已完成

| 模块 | 状态 | 证据 |
|---|---|---|
| Phase 0–3 Runtime | 完成 | `docs/SOURCE_AUDIT.md` 等；90 tests |
| v1.4 Pilot | 完成 | `eval/results/pilot-v1.4/`；24/24；C1/C5 单/多均 3/3 |
| V2-0 91-case scan | 完成 | `docs/V2-0_SCAN_REPORT.md`, `eval/v2/*.json` |
| Coverage Set | 完成（8 个） | `eval/v2/hard_set_candidates.json` |
| P1-0 Profiles + Raw Registry | 完成 | `runtime/profiles.py`, `tools/registry.py`, `tests/test_profiles.py` |
| P1-1 完整 HandoffPacket | 完成 | `HandoffBuilder.from_results`, `tests/test_handoff.py` |
| P1-2 WorkingMemory → Context | 完成 | `runtime/context.py`, `tests/test_context.py` |
| P1-3 Artifact 50 KiB | 完成 | `runtime/artifacts.py`, `tests/test_artifacts.py` |
| B1 Badcase Registry | 完成（最小） | `eval/badcases`, `scripts/badcase.py`, `docs/BADCASE_REPORT.md` |
| BC-001–008 | 6 VERIFIED / 2 FIXED | 见 `eval/badcases/index.jsonl` |
| Grader V2（修订 2.1） | 完成 | `eval/grader_v2.py`；`eval/replay/grader-v2.1/pilot-v1.4/`：24/24，closure 相对 grader-v2 不变 |
| Grader V2（修订 2.2） | 完成 | 诊断与证据分离：`diagnosis_success` / `team_evidence_coverage` 为主指标，`citation_coverage` 只报告；门槛三条；`eval/replay/grader-v2.2/pilot-v1.4/`：24/24，恒等式成立；`docs/GRADER_V2_DESIGN.md` §19 |
| 第一批：严格引用 | 完成 | 报告只引用 finding 的证据；`tests/test_report_citation.py` |
| 第一批：UNAVAILABLE 拆分 | 完成 | `net_dns_lookup` / `wl_get_events` 的能力缺失不生成证据；`tests/test_tool_status_unavailable.py` |
| 第一批：DNS 可达性 | 完成 | `net_get_dns_config` 的 kind = `dns`；Runner 预检可达性矩阵；`UNREACHABLE` 不开跑 |
| 第一批：Prompt 对等 | 完成 | Enhanced Single 对齐 Specialist 清单；Vanilla sha256 固定；`eval/v2/prompt_hashes.json` |
| 第一批：Stage 1 runner | 完成 | `eval/stage1.py`：失败策略、熔断、续跑守卫、轮转、本地 badcase；`tests/test_stage1.py` |

## 4. 当前配置

三种 Profile（`runtime/profiles.py`）：

| Profile | Agent | Tools | Memory | Compaction | Verifier | Handoff |
|---|---|---|---|---|---|---|
| `vanilla` | Single | Raw | none | none（固定 fallback） | ❌ | ❌ |
| `enhanced_single` | Single | Professional | digest | deterministic | ✅ | ❌ |
| `full_multi` | Coordinator + Specialists | Professional | digest | deterministic | ✅ | ✅ |

Raw Registry 排除：`svc_match_selector`, `net_assess_dns`, `net_evaluate_policy`。

## 5. Coverage Set（8 个公开案例）

来源：`eval/v2/hard_set_candidates.json`；分布 2 Selector + 2 Port + 1 Protocol + 3 DNS。

```text
boutique/service/34   selector  currencyservice        19.3
boutique/service/36   selector  productcatalogservice  19.3
boutique/service/16   port      cartservice            18.7
boutique/service/9    port      adservice              18.2
boutique/service/30   protocol  redis-cart             19.1
trainticket/service/20 dns      ts-assurance-service   17.3
trainticket/service/35 dns      ts-train-service       17.3
trainticket/service/23 dns      ts-contacts-service    16.8
```

关键结论：**Cloud-OpsBench Service Routing 没有结构上更难的子集**；当前 6 个 Regression 已在中位数以上。Coverage Set 不是 Hard Benchmark；Protocol 只有 1 个公开案例，只能作 case study。

## 6. Fixtures（5 计分 + 1 控制）

`netpol_deny`, `backend_not_ready`, `evidence_missing`, `evidence_conflict`, `tool_failure` 为计分；`no_fault` 为控制组，单独统计 False Positive Root Cause Rate。Fixture 用 ScriptedLLM 走正常 `LLMClient.complete()`，不计入 72 runs。

## 7. Stage 1（尚未执行）

72 个唯一 run：

```text
Vanilla Baseline   24
Enhanced Single    24
Full Multi         24
```

- Experiment 0：Vanilla vs Full Multi（48 logical，共享 24）
- Experiment A：Enhanced Single vs Full Multi（48 logical，共享 24）
- Full Multi run 的 `experiment_membership: ["0","A"]`，统计只算一次
- 主指标：`required_evidence_closure`、`evidence_efficiency`
- 结果/安全：Task Success、`root_cause_correct`、Unsupported Claim、Forbidden
  （`joint_rca_correct` 在公开案例上退化，Handoff 指标只作 wiring check，均不进主表）
- 成本：Tokens/Task、Tool Calls/Task、Latency
- task wall clock **180s**（2026-12-05 预注册修订；v1.4 pipeline 仍是 90s）
- Profile 顺序按 rep 轮转：V→E→F / E→F→V / F→V→E
- 开跑前预检：可达性矩阵，任何 Profile 的 team coverage 上限（按 case 平均的可达 kind 份额）< 0.95 即 `UNREACHABLE`，不开跑
- 检查点：`--stop-after N`，先跑 24 个看接线，再续跑 48 个
- 失败策略、熔断、INFRA 处理、续跑守卫：`docs/EVALUATION_V2_DESIGN.md` §6.2「Stage 1 运行协议」

Stage 1b 预注册触发（同时满足）：

```text
三 Profile diagnosis_success >= 0.95
三 Profile team_evidence_coverage >= 0.95
team_evidence_coverage max-min < 0.05
```

成本差异不阻止 Stage 1b，也不预设方向。若 diagnosis_success 饱和但 team_evidence_coverage 有差异，直接报告差异。`citation_coverage` 与 `evidence_efficiency` 不是门槛条件。门槛未触发时如实报告卡在哪一条，不改指标、案例、门槛或 Prompt（预注册的读法见 `docs/EVALUATION_V2_DESIGN.md` §4.7）。

门槛用未舍入均值判定；标记 INFRA 的 run 不进主指标，另报敏感性。

## 8. 未完成 / 风险

| 项 | 状态 |
|---|---|
| P1-4 完整 Full Runtime 验收 | 基础通过；正式验收待 Stage 1 |
| Grader V2 | 已实现并校准到 2.2（`docs/GRADER_V2_DESIGN.md` §18–§19） |
| Stage 1 72 runs | **完成**（2026-12-05） | `eval/replay/stage1-v2.2/`：72/72，0 INFRA，0 越权；门槛三条均未满足；E vs F：diagnosis 22 vs 21（≈），team 0.917 vs 1.000（>）；解读 `docs/RESULTS.md` |
| BC-009（DNS 工具缺陷） | **REGRESSION_VERIFIED** | `net_assess_dns` 先读日志证据、缺 TCP 数据返回 UNAVAILABLE；pod→workload；`Succeeded` 解析；fix `fd64c59`；DNS 复跑 27/27（`eval/replay/dns27-v2.2-fix/`） |
| 严格引用 + 文本交接 | Multi 的 closure 结构性受限：Specialist 引用不了别人的证据，没有 finding 的 Specialist 什么也不引用；smoke 如实测量，不改规则 |
| Handoff 证据共享 / Verifier 反馈回路 / 基于证据的路由 | 第二批，未做（Experiment B 的 treatment） |
| Compaction | 实测上下文最高约 5k token，低于 24k 阈值，公开案例上不触发；`context_retention` 恒 null |
| Badcase 自动捕获 | 已接 Runner + `reconcile`；尚未被真实 Stage 1 失败触发 |
| BC-004 / BC-008 | 仅 FIXED（契约测试；模型行为未证明） |
| Compaction LLM 兜底 | 未实现；Full 使用 deterministic |
| 并行 fan-out | 未实现；Coordinator 顺序执行 |
| LLM triage/plan | 未实现；规则路由 |
| Knowledge Memory | `NullKnowledge`；ReflectRAG 未接 |
| 真实 K8s Adapter | 未实现；Fixture + Snapshot |
| Langfuse | 未接；**可选收尾，不是 Stage 1 前置** |

## 9. 下一步顺序

1. 第一批测量修正合入 main（已完成）。
2. **dry run**（已完成）：`eval/replay/dry-run-v2.1/`，pilot C5 × 3 Profiles，用 Stage 1 runner；3/3 completed，接线检查全过。
3. **18 次 smoke**（已完成）：`eval/replay/smoke-18-v2.1/`，6 pilot × 3 Profiles × 1；18/18 completed，接线检查全过；**不是 baseline**。
4. **口径已决定（Grader 2.2）**：`diagnosis_success` / `team_evidence_coverage` 为主指标，`citation_coverage` 只报告（`docs/EVALUATION_V2_DESIGN.md` §4.7）。
   18 次 smoke 已用最终代码重跑（`eval/replay/smoke-18-v2.2/`）：18/18 completed，接线检查全过，**不是 baseline**。
5. **Stage 1 正式已完成**（72 唯一 runs，`eval/replay/stage1-v2.2/`）：门槛未触发，E vs F 为 diagnosis ≈ / team >。
   结果见 `docs/RESULTS.md`；下一步由用户决定 B–F 消融是否推进。
6. Langfuse 不接（用户明确要求）。

## 10. 协作规则

- 中文交流，技术判断务实，不夸大成果。
- 区分：设计完成 / 代码实现 / 测试通过 / 真实运行验证。
- 不把历史方案与最新决策混淆。
- 不擅自扩大范围；不为了技术名词开发无价值模块。
- 任何“完成”必须有代码、测试、Trace 或实验数据。
- 先审计和评价，再决定是否修改。
- 不覆盖 `pilot-v1.4` / `af06501` / 冻结评测集 / `eval/replay/grader-v2/` / `grader-v2.1/` / `grader-v2.2/` / `fixtures-v2/`，以及 `eval/replay/dry-run-v2/` 的 summary / manifest / grade（该目录的原始 run 文件已于 2026-12-05 按用户指示移出仓库）。
- 入库范围（用户 2026-12-05 决定）：实验只提交 `summary.json` / `summary.md` / `manifest.json` / `attempts.jsonl` 和每个 run 的 `grade.json`；
  **不提交** `report.json` / `trace.jsonl` / `observations` / artifact / 原始 `tool_cache` / `k8s_states`。Stage 1 runner 的 `--export-committable` 只拷这些。
- Stage 1 的 72 runs：先全量测试 + dry run + 18 次 smoke，与用户讨论后才启动（口径已定，用户已同意开跑）。从不 push。
- 本地数据是唯一实验事实来源；Langfuse 只是可选观测副本。
