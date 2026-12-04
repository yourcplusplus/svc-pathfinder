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
- 主指标：Evidence Closure、Evidence Efficiency
- 结果/安全：Task Success、Joint RCA、Unsupported Claim、Forbidden
- 成本：Tokens/Task、Tool Calls/Task、Latency

Stage 1b 预注册触发（同时满足）：

```text
三 Profile Task Success >= 0.95
三 Profile Evidence Closure >= 0.95
Evidence Closure max-min < 0.05
Evidence Efficiency max-min < 0.05
```

成本差异不阻止 Stage 1b。若 Task Success 饱和但 Evidence Closure/Efficiency 有差异，直接报告差异。

## 8. 未完成 / 风险

| 项 | 状态 |
|---|---|
| P1-4 完整 Full Runtime 验收 | 基础通过；需 Grader V2 后正式验收 |
| Grader V2 | 未实现：Evidence Closure、Evidence Efficiency、Joint RCA、Unsupported Claim、Abstention、FP Rate、Context Retention |
| Badcase 自动捕获 | 已接 Runner + `reconcile`；尚未被真实 Stage 1 失败触发 |
| BC-004 / BC-008 | 仅 FIXED（契约测试；模型行为未证明） |
| Compaction LLM 兜底 | 未实现；Full 使用 deterministic |
| 并行 fan-out | 未实现；Coordinator 顺序执行 |
| LLM triage/plan | 未实现；规则路由 |
| Knowledge Memory | `NullKnowledge`；ReflectRAG 未接 |
| 真实 K8s Adapter | 未实现；Fixture + Snapshot |
| Langfuse | 未接；**可选收尾，不是 Stage 1 前置** |

## 9. 下一步顺序

1. **Grader V2**（Stage 1 硬前置）。
2. **Stage 1 Dry Run**：1 case × 3 Profiles，3 runs，不计入 72。
3. **Stage 1 正式**：72 唯一 runs。
4. 根据结果决定 B–F 消融；Stage 1b 仅在阈值触发。
5. 最后可选 Langfuse exporter（本地 JSONL 仍是事实来源）。

## 10. 协作规则

- 中文交流，技术判断务实，不夸大成果。
- 区分：设计完成 / 代码实现 / 测试通过 / 真实运行验证。
- 不把历史方案与最新决策混淆。
- 不擅自扩大范围；不为了技术名词开发无价值模块。
- 任何“完成”必须有代码、测试、Trace 或实验数据。
- 先审计和评价，再决定是否修改。
- 不覆盖 `pilot-v1.4` / `af06501` / 冻结评测集。
- 本地数据是唯一实验事实来源；Langfuse 只是可选观测副本。
