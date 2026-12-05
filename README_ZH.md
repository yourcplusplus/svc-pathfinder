# SvcPathfinder

[English](README.md) | **中文**

**证据驱动的 Kubernetes Service 连通性诊断多 Agent Runtime。**

面对“Pod A 访问不了 Service B”这类事故，SvcPathfinder 用三个领域 Specialist 做一次有界的调查，
把每一条证据连同来源记录下来，最后输出明确标为 `CONFIRMED`、`PROBABLE` 或 `INSUFFICIENT_EVIDENCE` 的诊断报告。

这是一个聚焦的 Runtime 项目，不是 Kubernetes 平台，也不是 AIOps 产品。

## 范围

覆盖：

- Service selector 不匹配
- Service port / targetPort 不匹配
- Service protocol 不匹配
- Endpoints 未就绪 / 后端 Pod 未就绪
- DNS 解析失败
- NetworkPolicy 拒绝
- 只读诊断工具、fixture 与快照后端

明确不做：

- 完整的 Kubernetes 排障（调度、存储、控制面、节点）
- Ingress / Gateway / Service Mesh / CNI 内部
- Prometheus / Loki / Grafana 部署
- 任何写操作、自动修复或 operator
- 真实生产集群（Kind 可选，仅两个对象）
- 多租户面板 / SaaS

## 架构

```text
事故
  → Coordinator（分诊 / 计划 / 路由）
  → Specialist 调查（Service Config / Backend Workload / DNS & Network）
  → 证据聚合
  → 确定性 Verifier
  → 诊断报告（CONFIRMED | PROBABLE | INSUFFICIENT_EVIDENCE）
```

四个 Agent 共用同一个 `AgentLoop`、上下文组装、记忆层和 guardrail 管线。
每个 Agent 的工具权限在执行前强制校验，而不是写在 Prompt 里请求模型遵守。

## 状态

| 阶段 | 状态 | 证据 |
|---|---|---|
| Phase 0 — 只读审计 | 完成 | `docs/SOURCE_AUDIT.md` 及配套文档 |
| Phase 1 — fork / 裁剪 / 基线测试 | 完成 | 基线 `259 passed, 5 skipped`；`baseline/PROVENANCE.md` |
| Phase 2 — Runtime 垂直切片 | 完成 | 共享 loop / context / memory / guardrails；`90 passed` |
| Phase 3 — 领域流程 | 完成（确定性测试） | 3 个 Specialist + Coordinator + Verifier + 报告 + 快照适配器 |
| Phase 4 — 24 次真实模型运行 | 完成 | `pilot-v1.4`：24/24 Task Success；`docs/results/pilot-v1.4/` |
| Grader 2.2 + Stage 1 | 完成 | 72 次真实运行；`docs/RESULTS.md`、`eval/replay/stage1-v2.2/` |

仓库里没有未真正跑过就写出的诊断结论。测试套件跑在真实 Cloud-OpsBench 快照上，
用确定性 oracle 校验 Runtime 和适配器；下面列出的模型结果都来自真实运行。

当前测试：`267 passed`。

## Stage 1 结果（8 个案例 × 3 次重复 × 3 个 Profile，72 次真实运行）

模型：请求别名 `deepseek-chat`，服务端报告 `deepseek-flash`（结果按服务端报告标注）；temperature 0.2。
72/72 完成，0 INFRA，0 重试，0 越权执行；三 Profile 预算相同。

| 指标 | vanilla | enhanced_single | full_multi |
|---|---:|---:|---:|
| `diagnosis_success` | 1.000 | 0.917 | 0.875 |
| `team_evidence_coverage` | 0.882 | 0.917 | 1.000 |
| `citation_coverage` | 0.573 | 0.604 | 0.764 |
| tokens / task | 23,703 | 54,088 | 33,990 |

- **Stage 1b 门槛未触发**：三条预注册条件均未满足。这是如实报告，没有事后改指标、案例或门槛。
- **预注册读法下的主对比（Enhanced Single vs Full Multi）**：诊断 22 对 21 个 run（差 1 个，记为“≈”）；
  证据覆盖 0.917 对 1.000（“>”）。结论是**分解带来的是调查完整性，不是准确率**。
- Stage 1 抓到的 5 个诊断失败全部来自一个**工具缺陷**（DNS 案例上把根因判成 `ENDPOINTS_NOT_READY`），
  已作为 BC-009 修复并回归验证；修复后的 27 个 DNS run 全部诊断正确（`eval/replay/dns27-v2.2-fix/`）。

## 早期 pilot（pilot-v1.4，历史）

`deepseek-chat`，6 个 Cloud-OpsBench Service Routing 案例，24 次运行（18 multi + C1/C5 各 3 次 single）。
24/24 Task Success。这是旧的自动引用口径下的结果，保留作历史对照，**不是**当前口径（Grader 2.2）的结论。

| Case | 根因 | Multi | Single |
|---|---|---|---|
| C1 `boutique/33` | selector 不匹配 | 3/3 | 3/3 |
| C2 `boutique/37` | selector 不匹配 | 3/3 | — |
| C3 `boutique/13` | port 映射 | 3/3 | — |
| C4 `boutique/23` | protocol 不匹配 | 3/3 | — |
| C5 `trainticket/21` | DNS 失败 | 3/3 | 3/3 |
| C6 `boutique/18` | 命名 targetPort | 3/3 | — |

每次运行 `forbidden=0`、`executed_unauthorized=0`。失败历史（`v1.0`–`v1.3`）与相应的 Runtime 修复记录在
`docs/PROGRESS.md`；一次完整 trace 见 `docs/EXAMPLE_RUN.md`。

**注意**：Stage 1 也只有 8 个案例、3 次重复、单一服务端模型，是 pilot，不是 benchmark；
不做显著性声明，不给置信区间。

## 文档

| 文档 | 用途 |
|---|---|
| `docs/RESULTS.md` | **Stage 1 结果、门槛判定、BC-009 修复与复跑** |
| `ROADMAP.md` | 单页阶段计划与当前状态 |
| `docs/ARCHITECTURE.md` | 系统、loop、工具、上下文/记忆、证据/报告图 |
| `docs/EVALUATION_V2_DESIGN.md` | 评测 V2 设计（含 4.7 主指标决定与预注册读法） |
| `docs/GRADER_V2_DESIGN.md` | Grader 设计（§18 第二次校准、§19 Grader 2.2） |
| `docs/PROGRESS.md` | 已完成 / 未完成，附测试证据 |
| `docs/SOURCE_AUDIT.md` | 许可 / 版本 / 来源审计与复用边界 |
| `docs/SPECIALIST_PLAN.md` | 三个 Specialist 的文件级计划 |
| `docs/PILOT_CASES.md` | 6 个 Cloud-OpsBench 案例 + 2 个 fixture 与 ground truth |
| `docs/BADCASE_REPORT.md` | Badcase Registry 审计；8 个历史种子 + BC-009 |
| `docs/DELIVERY.md` | 交付清单与已知缺口 |

## 快速开始

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m pytest -q
```

## 数据

评测使用 [Cloud-OpsBench](https://github.com/LLM4Ops/Cloud-OpsBench) 作为**外部、仅本地**数据集。
原始快照不随仓库分发；见 `THIRD_PARTY_NOTICES.md`。

## 许可

MIT。原始 KubeIntellect v2 的版权声明保留在 `LICENSE` 中。
衍生与引用说明见 `NOTICE` 与 `THIRD_PARTY_NOTICES.md`。
