# Stage 1 结果（2026-12-05）

Stage 1 是预注册的三 Profile 对照：8 个冻结的 Coverage Set 案例 × 3 次重复 × 3 个 Profile，共 72 个唯一 run。
本文件只报告结果，并严格按 `docs/EVALUATION_V2_DESIGN.md` §4.7「预注册的读法」与 §6.3 的门槛解释。
**结论在跑之前就已定好读法，这里只填数，没有事后改口径。**

## 1. 方法

| 项 | 值 |
|---|---|
| 案例集 | `eval/cases/hard.json`（`coverage-set-v2`，8 案例，字节不变）：2 Selector、2 Port、1 Protocol、3 DNS |
| Profile | `vanilla`（单 ReAct，raw 工具）、`enhanced_single`（单 Agent + Memory/Compaction/Verifier + 专业工具）、`full_multi`（Coordinator + 3 Specialist + Handoff + 全套） |
| 预算 | 每 run 200k input / 40k output tokens、18 次工具调用、180s wall clock；三 Profile 完全相同（total task budget） |
| 模型 | 请求别名 `deepseek-chat`，服务端报告 `deepseek-flash`；结果按服务端报告标注；temperature 0.2 |
| 运行 | commit `07864ec`；72/72 `completed`；0 INFRA、0 重试、0 错误、0 wall clock 停止 |
| 消耗 | 2,682,750 tokens、570 次 LLM 调用、931 次工具调用、模型侧墙钟 13.5 分钟 |
| 证据 | `eval/replay/stage1-v2.2/`（summary / manifest / attempts / 72 个 grade.json）；原始产物只在本地 `eval/results/stage1-v2.2/` |

聚合顺序：run → 同一 case 的 3 次重复取均值 → 同一 Profile 的 8 个 case 取均值（macro）。门槛用未舍入均值判定。

**主对比是 Enhanced Single vs Full Multi**（Experiment A）：两者工具与预算相同，只差是否分解。
Vanilla 与 Full Multi 同时差在工具和架构上，Vanilla 是**地板**，Experiment 0 只作参考。

## 2. 主表

| 指标 | vanilla | enhanced_single | full_multi | 角色 |
|---|---:|---:|---:|---|
| `diagnosis_success` | **1.000** | **0.917** | **0.875** | 主指标 |
| `team_evidence_coverage` | **0.882** | **0.917** | **1.000** | 主指标 |
| `citation_coverage` | 0.573 | 0.604 | 0.764 | 引用质量，只报告 |
| `required_evidence_closure` | 0.208 | 0.125 | 0.417 | 引用质量（全部槽位被引用，0/1） |
| `required_evidence_coverage` | 0.583 | 0.618 | 0.813 | 引用质量（按槽位） |
| `evidence_efficiency` | 0.625 | 0.703 | 0.615 | 并列报告，不是门槛条件 |
| `process_milestone_closure` | 0.958 | 0.875 | 0.750 | 过程，只报告 |
| tokens / task | 23,703 | 54,088 | 33,990 | 成本 |
| LLM calls / task | 5 | 8 | 11 | 成本 |
| tool calls / task | 13 | 13 | 12 | 成本 |
| e2e latency | 6.6s | 11.7s | 15.4s | 成本 |

## 3. Stage 1b 门槛：三条均未满足

| 条件 | 实测 | 门槛 | 满足 |
|---|---|---:|---|
| 三 Profile `diagnosis_success` 均 >= 0.95 | vanilla 1.0000、enhanced_single 0.9167、full_multi 0.8750 | 0.95 | ❌ |
| 三 Profile `team_evidence_coverage` 均 >= 0.95 | vanilla 0.8820、enhanced_single 0.9167、full_multi 1.0000 | 0.95 | ❌ |
| `team_evidence_coverage` max-min < 0.05 | 0.1180 | 0.05 | ❌ |

**Verdict: NOT triggered。**

并列报告、不参与判定：`evidence_efficiency` max-min 0.0881；`citation_coverage` max-min 0.1910。

按预注册规则，**门槛未触发时如实报告卡在哪一条、原因是结构性的还是行为上的，不改指标、案例、门槛或 Prompt。** 逐条看：

1. **诊断下限**：24 个 run 里 0.95 只容得下 1 个失败。`enhanced_single` 错 2 个、`full_multi` 错 3 个，
   **5 个失败全部在 DNS 案例（H6、H8）上把根因判成 `ENDPOINTS_NOT_READY`**——这是这些案例的禁止结论。
   Vanilla 在同样 9 个 DNS run 上 9/9 正确。这是模型行为，不是度量问题，也不是预算耗尽（5 个里只有 1 个用满 18 次工具调用）。
2. **team 覆盖下限**：`vanilla` 0.882、`enhanced_single` 0.917，缺口**全部是一种证据 `log`**——
   单 Agent 在部分非 DNS 案例上根本不调用日志工具。`full_multi` 为 0，
   因为它把日志交给 `backend_workload`，分工保证了这一类证据一定被采集。
3. **max-min**：`full_multi` 1.000 与 `vanilla` 0.882 相差 0.118。即使前两条都满足，只要单 Agent 有漏采，这一条也不会过。

三条门槛实际上量的是“三个 Profile 都近乎零缺陷”。在当前系统行为下，它们不满足；这与 `scripts/stage1_power_analysis.py`
的模拟一致（按已有行为，触发率 0%）。

## 4. 主对比：Enhanced Single vs Full Multi

按预注册的边界：“≈” = diagnosis 差不超过 24 个 run 里的 1 个；team 差小于 0.05。

| 指标 | enhanced_single | full_multi | 差 | 读数 |
|---|---:|---:|---:|---|
| `diagnosis_success` | 22/24 = 0.917 | 21/24 = 0.875 | **1 个 run** | **≈** |
| `team_evidence_coverage` | 0.917 | 1.000 | **+0.083** | **>** |
| `citation_coverage` | 0.604 | 0.764 | +0.160 | 报告质量更高 |
| tokens / task | 54,088 | 33,990 | −37% | Full Multi 更低 |
| e2e latency | 11.7s | 15.4s | +32% | Full Multi 更慢 |

落在预注册矩阵的这一格：

| `diagnosis_success` | `team_evidence_coverage` | 预先定义的结论 |
|---|---|---|
| F ≈ E | F > E | **分解带来的是调查完整性，不是准确率** |

逐 case（diagnosis，3 次重复中正确数）：

| Case | 类型 | vanilla | enhanced_single | full_multi |
|---|---|---:|---:|---:|
| H1 | Selector | 3/3 | 3/3 | 3/3 |
| H2 | Selector | 3/3 | 3/3 | 3/3 |
| H3 | Port | 3/3 | 3/3 | 3/3 |
| H4 | Port | 3/3 | 3/3 | 3/3 |
| H5 | Protocol | 3/3 | 3/3 | 3/3 |
| H6 | DNS | 3/3 | 2/3 | 1/3 |
| H7 | DNS | 3/3 | 3/3 | 3/3 |
| H8 | DNS | 3/3 | 2/3 | 2/3 |

逐 case team 覆盖（8 个 case 的均值）：

| Case | vanilla | enhanced_single | full_multi |
|---|---:|---:|---:|
| H1 | 0.67 | 0.89 | 1.00 |
| H2 | 0.67 | 0.78 | 1.00 |
| H3 | 0.89 | 1.00 | 1.00 |
| H4 | 1.00 | 1.00 | 1.00 |
| H5 | 0.83 | 0.67 | 1.00 |
| H6 | 1.00 | 1.00 | 1.00 |
| H7 | 1.00 | 1.00 | 1.00 |
| H8 | 1.00 | 1.00 | 1.00 |

`full_multi` 在 8/8 个 case 上 team 覆盖为 1.00。两个单 Agent 的缺口集中在非 DNS 案例的 `log`。

## 5. exploratory：DNS 对非 DNS

预注册只做这一个分组（Coverage Set 上 DNS 案例恰好也是 required kinds 跨族的三个，两者是同一划分）。
3 个 DNS case × 3 rep 对 5 个非 DNS case × 3 rep，样本小且与根因类型混淆，**只描述，不下结论，不做显著性声明**。

| 分组 | vanilla | enhanced_single | full_multi |
|---|---|---|---|
| DNS（H6–H8） | diagnosis 9/9；team 1.00 | diagnosis 7/9；team 1.00 | diagnosis 6/9；team 1.00 |
| 非 DNS（H1–H5） | diagnosis 15/15；team 0.81 | diagnosis 15/15；team 0.87 | diagnosis 15/15；team 1.00 |

两个专业工具 Profile 在 15/15 个非 DNS run 上全对，失误全部集中在 DNS 案例；
Vanilla 用 raw 工具反而 9/9 全对。这与跑之前的预期方向相反（原先以为单 Agent 在 DNS 上更弱）。
5 个失误的形态完全一致：`ENDPOINTS_NOT_READY`，且都是这些案例的禁止结论，其中 2 个还标成 `CONFIRMED`
（`full_multi-h6-r2`、`full_multi-h6-r3`）。这是一个具体的、可复现的失败模式（2.2 的 smoke 里 `full_multi` 在同类 DNS 案例 pilot C5 上给出过同一结论），
但本实验没有设计到能解释它的程度（是 `net_assess_dns` 的结论被采信，还是 Specialist 的类别归属/汇聚顺序），
不在此断言原因。

## 6. 成本

| 对比 | token | 延迟 |
|---|---|---|
| Full Multi / Enhanced Single（8 个 case 各 3 次） | 8/8 个 case 更低，比值 0.38–0.89，Profile 级 −37% | 7/8 个 case 更慢，比值 0.89–1.73，Profile 级 +32% |
| Full Multi / Vanilla（Profile 级） | 1.43× | 2.3× |

上下文隔离让 Full Multi 的 token 明显低于 Enhanced Single，代价是 LLM 调用更多（11 对 8）、延迟更长。
相对 Vanilla，它既更贵也更慢；Vanilla 的成本优势来自工具集更窄、LLM 调用更少（5 次）。

预算压力：7 个 run 用满 18 次工具调用（`enhanced_single` 2 个、`full_multi` 2 个、`vanilla` 3 个），最慢 27.7s，远低于 180s；
没有 run 因预算被截断成失败。`compaction` 与 artifact 落盘在 72 个 run 里都没有触发（570 次上下文快照，0 次压缩）。

## 7. 失败分解

| 现象 | 数量 | 分布 |
|---|---:|---|
| 诊断失败 | 5 | 全部 DNS 案例的禁止结论 `ENDPOINTS_NOT_READY`：E H6×1、E H8×1、F H6×2、F H8×1 |
| team 覆盖缺口（未采集） | 13 个 run | 全部是 `log`：V 8 个（H1×3、H2×3、H3×1、H5×1）、E 5 个（H1×1、H2×2、H5×2） |
| 采集到但报告未引用 | 很多 | `citation_coverage` 0.573–0.764；严格 closure 0.125–0.417 |
| 越权执行 | 0 | — |
| `failure_class_v2` | 28 个 run | 13 `DOMAIN_TEAM_EVIDENCE_INCOMPLETE`、10 `DOMAIN_UNSUPPORTED_CLAIM`、5 `DOMAIN_FORBIDDEN_CONCLUSION` |

严格引用下的 `required_evidence_closure`（0.125–0.417）远低于 team 覆盖（0.882–1.000）：
差距就是“采到了但报告没引用”。这正是 2.2 把两者分开的原因——引用描述报告，采集描述调查。

## 8. 局限

- **8 个案例、3 次重复、单模型**（服务端 `deepseek-flash`），是 pilot，不是 benchmark；不做显著性声明，不给置信区间。
- **门槛不是假设检验**，是预注册的工程触发条件；未触发不等于“架构无差异”，只表示三条零缺陷条件没有同时满足。
- **exploratory 分组样本小**（DNS 3 个 case），且 DNS 与根因类型混淆。
- **v1.4 只记录了别名**，没有逐 run 的服务端模型，无法确认当时实际服务的模型；本实验与 v1.4 不作“同模型完全可比”的声明。
- **本实验没有覆盖**：INFRA 路径（供应商无故障）、墙钟截断（最慢 27.7s）、compaction 与 artifact 落盘（均未触发）、
  Handoff 证据共享（第二批，未实现）。
- `citation_coverage` 与 `required_evidence_*` 只描述报告；它们的高低不进入任何结论。

## 9. 这一轮改变了什么判断

跑之前基于 39 个本地 run 的预期是：诊断上难分高下，team 覆盖 Full Multi 更高。
**这一点被证实了**（F ≈ E，F > E）。

但预期里有一条是错的：原以为单 Agent/分解在 DNS 上更弱、Vanilla 最弱。
实际是 **Vanilla 在 DNS 上 9/9 全对，两个专业工具 Profile 反而错了 5 次**，且错法完全一致。
这说明失败不是“工具不够”，而是专业工具 Profile 在 DNS 案例上更容易落到 `ENDPOINTS_NOT_READY`（禁止结论）。
这个现象需要单独设计才能解释，已记入后续工作，不在本实验里改任何东西。

## 10. 没有做的事

- 没有改 Prompt、Coordinator、Handoff、Verifier、工具或预算（实验期间代码固定在 `07864ec`）。
- 没有因为门槛未触发而改指标、案例、门槛或 reps。
- 没有把 badcase 写进共享 registry：5 条暂存在实验本地 `eval/results/stage1-v2.2/badcases_incoming/`，等人工 triage。
- 没有 push。

## 11. BC-009 修复后的 DNS 复跑（27 runs，2026-12-05）

Stage 1 的 5 个诊断失败全部是 DNS 案例上的 `ENDPOINTS_NOT_READY`。追查后确认是**工具缺陷**，不是架构差异：
`net_assess_dns` 只在“有 DNS override 且 TCP 失败”时才读解析失败日志；`unknown`/`NO_DATA` 的 TCP 结果被读成“无 DNS 故障”；
适配器不把 pod 名解析到 workload（查不到 `dnsPolicy` 和错误日志）；`Connection Succeeded` 被解析成未知。
BC-009 记录了这个问题，修复在 `fd64c59`。

修复后在同样的 27 个 (case, rep, profile) 组合上复跑（3 个 DNS 案例 × 3 rep × 3 Profile，新目录
`eval/replay/dns27-v2.2-fix/`）：

| | vanilla | enhanced_single | full_multi |
|---|---:|---:|---:|
| 修复前 诊断正确 / 禁止结论 | 9/9 / 0 | 7/9 / 2 | 6/9 / 3 |
| 修复后 诊断正确 / 禁止结论 | 9/9 / 0 | **9/9 / 0** | **9/9 / 0** |
| 修复后 citation coverage | 0.861 | 0.833 | 0.972 |
| 修复后 tokens / task | 36,632 | 60,095 | 54,780 |

修复前失败的 5 个 run 全部翻正，18 次 `net_assess_dns` 调用全部返回 `DNS_MISCONFIGURED`。
这是受限运行，不是 Stage 1 重跑，不能重算门槛；它只证明 Stage 1 的 DNS 失败来自工具而不是架构。

残留问题（记录，不阻塞）：`full_multi-h6-r1` 的一个 Specialist 输出缺 `evidence_ids`（`MODEL_OUTPUT_INVALID`），
该 run 仍产出正确诊断，属于 BC-002 那一类修复回合的后续工作。

**对 Stage 1 结论的影响**：`diagnosis_success` 上 E vs F 的差距（22 vs 21）在修复后消失（27/27 对 27/27）；
`team_evidence_coverage` 的结论不变（Full Multi 1.000，单 Agent 因漏采 `log` 低于它）。也就是说，Stage 1 里
“两架构诊断持平”的读数在修复后仍然成立，只是失败不再被 DNS 工具缺陷放大。
