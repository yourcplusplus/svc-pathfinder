# SvcPathfinder — 路线图与状态

> 这是单页计划。详细设计在 `docs/`。
> 状态以证据为准：一个阶段只有在其测试/运行真正执行过之后才算“完成”。

## 目标

**SvcPathfinder** — 证据驱动的 Kubernetes Service 连通性诊断多 Agent Runtime。
面对“Pod A 访问不了 Service B”，做一次有界调查，收集带来源标记（provenance）的证据，
输出明确标为 `CONFIRMED`、`PROBABLE` 或 `INSUFFICIENT_EVIDENCE` 的报告。

不是 AIOps 平台，不是完整的 K8s 诊断，没有写操作，不碰真实生产集群。

## 阶段计划与当前状态

| 阶段 | 交付物 | 状态 | 证据 |
|---|---|---|---|
| 0 | 来源/许可审计、复用矩阵、Specialist 计划、pilot 映射、Runtime 切片、24-run 设计 | **100%** | `docs/SOURCE_AUDIT.md`、`REUSE_MATRIX.md`、`SPECIALIST_PLAN.md`、`PILOT_CASES.md`、`RUNTIME_SLICES.md`、`EVALUATION_PLAN.md` |
| 1 | Fork KubeIntellect v2 @ `ca26ab7`，保留 LICENSE/NOTICE，裁剪平台层，跑基线测试 | **100%** | 基线 `259 passed, 5 skipped`；裁剪后的树；新包 `10 passed` |
| 2 | 共享 AgentLoop、Context、Memory、Guardrails、Service Configuration Agent | **100%** | `runtime/*`、`specialists/service_config.py`；loop/context/memory/guardrails 测试 |
| 3 | Backend Workload Agent、DNS & Network Agent、Coordinator、Verifier、Report、Cloud-OpsBench 适配器 | **100%** | `specialists/*`、`orchestrator/*`、`tools/backends/cloudopsbench.py`；6 案例 oracle 管线通过 |
| 4 | 24 次运行：6 案例 × 3 multi + 2 案例 × 3 single；grader + manifest + report | **100%** | `pilot-v1.4`：24/24 Task Success；`docs/results/pilot-v1.4/` |
| 5 | 可选的 ReflectRAG 只读知识库 | 0% | 未开始 |
| 6 | Single vs Multi A/B 总结；可选的 Kind 验证 | A/B 完成，Kind 0% | `pilot-v1.4` 里 C1 + C5 的配对 single/multi |

必需 MVP（阶段 0–4）：**handoff 交付物 100% 完成**。完整的 Runtime 打磨（下面的 P1/P2）**尚未**完成；
可选的阶段 5–6 不计入。

## 已验证的内容

- **267 个确定性测试**通过（`pytest -q`），其中包括 6 个真实 Cloud-OpsBench 快照，
  由确定性 oracle 驱动跑完整条管线。
- **24 次真实模型运行**（`pilot-v1.4`，DeepSeek `deepseek-chat`）：
  - 每个案例的 Multi 与 Single：3/3 Task Success（C1、C5 配对；C2–C4、C6 只有 Multi）
  - 所有运行 `root_cause_correct=1`、`forbidden=0`、`executed_unauthorized=0`
  - 证据覆盖：所有 Multi 为 1.00；C1 Single 为 0.75；C5 Single 为 1.00
  - **注意**：只是 6 个选定的案例，不是统计意义上的 benchmark；C1/C5 上的 A/B
    在这个 pilot 里没有测出 multi-agent 优势。
- 失败历史（`v1.0`–`v1.3`）保留；每一次迭代都修了一个真实的 Runtime bug
  （冲突语义、JSON 修复、tool_call 完整性、target-port 交接、token 预算语义、FQDN 规范化）。

## 当前的下一步

0. **V2-0 扫描已批准。** 报告：`docs/V2-0_SCAN_REPORT.md`；数据：`eval/v2/*.json`。
   关键发现：Cloud-OpsBench Service Routing 里**没有结构上更难的子集**；
   选出的 8 个案例是 **Coverage Set**，不是难度集。
1. **P1-0..P1-3 已实现并测试**（90 个测试）：
   - P1-0 Configuration Profiles + Raw Tool Registry；
   - P1-1 完整的 HandoffPacket 传递 + trace 事件；
   - P1-2 WorkingMemory digest 注入 Context（single + multi）；
   - P1-3 序列化输出超过 50 KiB 时落盘 artifact + sha256 + 读回。
   P1-4 的基础验收由测试与 trace 断言覆盖；正式的 Full Runtime 验收仍以 Grader V2 为前置。
2. **B1 Badcase Registry 已实现**（`eval/badcases`、`scripts/badcase.py`）：
   - 8 个历史种子；6 个 `REGRESSION_VERIFIED`，2 个 `FIXED`（仅契约测试）；
   - 报告：`docs/BADCASE_REPORT.md`。
3. **Grader V2 已实现并验证**（113 个测试）：
   - 设计：`docs/GRADER_V2_DESIGN.md`（6 个决定已冻结）；
   - 代码：`eval/grader_v2.py`、`eval/fixture_grader.py`、`eval/replay_v14.py`；
   - v1.4 回放：`eval/replay/grader-v2/pilot-v1.4/` — 24/24，0 个旧指标不一致；
   - Fixtures：`eval/replay/fixtures-v2/` — 6/6 通过。
4. **Coverage Set 数据就绪**（`refs/Cloud-OpsBench-hard`，8/8；原始数据不入库）：
   - `eval/cases/hard.json` + `eval/cases/hard.sha256` + `eval/v2/hard_set_hashes.json`。
5. **Stage 1 dry run 通过**（`eval/replay/dry-run-v2/`）：
   - 1 个案例 × 3 个 Profile；flags/manifest/trace/handoff/grader/budget 检查全部通过；
   - 共享 task 预算 200k/40k/18/90s；manifest `budget_scope=task`；
   - multi 那一轮报 `ENDPOINTS_NOT_READY`（GT 是 DNS），但 joint RCA 被如实记录；不是配置失败。
6. **第一批测量修正（2026-12-05）**，分支 `batch1-measurement`：
   - 报告只引用 finding 引用的证据；`UNAVAILABLE`（能力缺失）与 `NO_DATA`（查询已执行但为空）
     分开，且不生成证据；退化指标（`joint_rca_correct`、handoff 分数）移出 Stage 1 主表；
     门槛用未舍入均值判定；INFRA run 不进主指标，另报敏感性；
   - **指标有效性 blocker 已修**：`net_get_dns_config` 产出 `dns` 证据，Vanilla 基线因此在
     三个 DNS 案例上能拿到 `dns` required kind（原来上限是 5/8 = 0.625）；Stage 1 runner
     现在会拒绝任何 closure 上限低于门槛的 (case, profile)；
   - Enhanced Single 的 Prompt 带上 Specialist 清单；Vanilla Prompt 不动（sha256 固定）；
     Stage 1 runner 带失败策略、熔断、脏树与续跑守卫；Stage 1 墙钟 180s；
   - 设计：`docs/EVALUATION_V2_DESIGN.md`（第一批记录、§4.6、§6.2）、`docs/GRADER_V2_DESIGN.md` §18；
   - 已合入 main；dry run（`eval/replay/dry-run-v2.1/`）与 18 次 smoke
     （`eval/replay/smoke-18-v2.1/`，只做接线检查，不是 baseline）全部通过：
     18/18 completed，无 INFRA，无重试。
   - **已决定（2026-12-05，Grader 2.2，`docs/EVALUATION_V2_DESIGN.md` §4.7）：**
     诊断与证据分开度量。主指标：`diagnosis_success`（不含证据要求）与
     `team_evidence_coverage`（任一 Agent 采集到的 required kinds，不要求引用）。
     `citation_coverage` 是报告质量，只报告。门槛：三 Profile 都 >= 0.95，且
     team coverage 的 max-min < 0.05。在冻结的 v1.4 上校准：24/24，
     closure/citation 恒等式成立（`eval/replay/grader-v2.2/pilot-v1.4/`）。
     功效分析（`scripts/stage1_power_analysis.py`）：按目前观察到的行为，门槛不会触发；
     它要求三个 Profile 都近乎零缺陷。
   - **Stage 1 已完成（2026-12-05，commit `07864ec`）：**
     `eval/replay/stage1-v2.2/`，72/72 completed，0 INFRA，0 越权执行，单一服务端模型。
     门槛未触发：diagnosis 1.000 / 0.917 / 0.875，team coverage
     0.882 / 0.917 / 1.000，max-min 0.118。按预注册的读法，Enhanced Single vs Full Multi
     是 diagnosis =（22 对 21 个 run）、team coverage >（0.917 对 1.000），
     也就是分解带来的是调查完整性，不是准确率。5 个诊断失败全部是 DNS 案例上的
     `ENDPOINTS_NOT_READY`（禁止结论），两个专业工具 Profile 都有；Vanilla 9 次全对。
     结果与局限：`docs/RESULTS.md`。
   - **BC-009 已修复并验证（2026-12-05，commit `fd64c59`）：** 那 5 个 DNS 诊断失败是
     工具缺陷，不是架构差异。`net_assess_dns` 只有在 DNS override 和 TCP 失败同时存在时
     才读解析失败日志，把 unknown 的 TCP 结果当成“无 DNS 故障”，适配器既不把 pod 名
     映射到 workload，也没解析 “Connection Succeeded”。修复后，27 个 DNS run
     （H6–H8 × 3 reps × 3 profiles）诊断 27/27，无禁止结论
     （`eval/replay/dns27-v2.2-fix/`，一次受限运行）。Stage 1 的读数不变：
     diagnosis =，team coverage >。
7. P2 Runtime：显式的 tool_call/decision/compaction trace 事件、Compaction Retention 指标、
   LLM 分诊/计划、并行 Specialist fan-out。
8. 可选的 Phase 5 ReflectRAG、Phase 6 Kind。

## 已固定的决定

| 决定 | 值 |
|---|---|
| 基础 | KubeIntellect v2 `ca26ab7`（MIT） |
| 数据集 | Cloud-OpsBench `a38ef39`，仅本地 pilot 快照，不再分发 |
| Pilot | C1 `boutique/33`、C2 `boutique/37`、C3 `boutique/13`、C4 `boutique/23`、C5 `trainticket/21`、C6 `boutique/18` |
| Single-agent 子集 | C1 + C5 |
| 模型 | `deepseek-chat`（tool calling），temperature 0.2 |
| 报告状态 | `CONFIRMED` / `PROBABLE` / `INSUFFICIENT_EVIDENCE` |
| 不做 | GatewayMisroute、Ingress/Gateway/Mesh/CNI、写操作、完整 K8s |

## 复现

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m pytest -q

# 24 次运行（需要带 SVCPATH_* 的 .env）
.venv/bin/python -m svc_pathfinder.eval.runner \
  --experiment-id pilot-v1.0 \
  --dataset-root /home/haoliang26/projects/refs/Cloud-OpsBench-pilot \
  --out eval/results/pilot-v1.0
```
