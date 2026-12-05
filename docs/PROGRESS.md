# SvcPathfinder — Progress & Evidence

Last updated: 2026-12-05

## Phase status

| Phase | Status | Evidence |
|---|---|---|
| 0 — read-only audit | done | `docs/SOURCE_AUDIT.md` + 5 companion docs; 91 Service Routing labels analyzed; license gate passed |
| 1 — fork / prune | done | KubeIntellect v2 baseline `259 passed, 5 skipped`; pruned tree; new package `10 passed` |
| 2 — runtime vertical slice | done | shared `AgentLoop`, guardrails, context, memory, Service Config Agent; tests below |
| 3 — domain workflow | done (code + deterministic tests) | Backend Workload, DNS & Network, Coordinator, Verifier, Report, Cloud-OpsBench adapter |
| 4 — 24-run evaluation | done | `pilot-v1.4`: 24/24 runs, `deepseek-chat`; `eval/results/pilot-v1.4/summary.md` |
| 5 — ReflectRAG | not started | optional, read-only HTTP |
| 6 — A/B + optional Kind | A/B done in Phase 4; Kind not started | C1 + C5 single vs multi in v1.4 |

## Test evidence

```text
$ .venv/bin/python -m pytest -q
238 passed
```

## V2 / P1 / B1 status

| 项 | 状态 | 证据 |
|---|---|---|
| V2-0 91-case scan | done | `docs/V2-0_SCAN_REPORT.md`, `eval/v2/*.json` |
| P1-0 Profiles + Raw Registry | done | `runtime/profiles.py`, `tools/registry.py`, `tests/test_profiles.py` |
| P1-1 full HandoffPacket | done | `runtime/memory.py::HandoffBuilder.from_results`, `tests/test_handoff.py` |
| P1-2 WorkingMemory → Context | done | `runtime/context.py`, `tests/test_context.py` |
| P1-3 Artifact 50 KiB | done | `runtime/artifacts.py`, `tests/test_artifacts.py` |
| P1-4 Full acceptance | basic | profile/handoff/memory/artifact tests; Grader V2 still pending |
| B1 Badcase Registry | done | `eval/badcases`, `scripts/badcase.py`, `docs/BADCASE_REPORT.md` |
| Grader V2 | done | `eval/grader_v2.py`, `eval/fixture_grader.py`, `docs/GRADER_V2_DESIGN.md`; required/minimal/process closure; `tests/test_grader_v2.py` |
| v1.4 offline replay | done | `eval/replay/grader-v2/pilot-v1.4/`：24/24，0 error，0 old-metric mismatch；required 21/24，minimal 24/24，process 18/24 |
| Fixture V2 | done | `eval/replay/fixtures-v2/`：6/6 passed，ScriptedLLM through normal AgentLoop |
| Coverage Set 数据 | done | `refs/Cloud-OpsBench-hard` 8/8；`eval/cases/hard.json` + `hard.sha256`；原始数据不入库 |
| Stage 1 dry run | done | `eval/replay/dry-run-v2/`：1 case × 3 Profiles；flags/manifest/trace/handoff/grader/budget 全通过；shared task budget 200k/40k/18/90s；multi 本轮 root cause 错但 joint RCA 已如实记录 |
| Grader 2.1（第二次校准） | done | 严格引用；`UNAVAILABLE` 与 `NO_DATA` 分开；退化指标不进主表；未舍入门槛；INFRA 排除 + 敏感性；`docs/GRADER_V2_DESIGN.md` §18 |
| v1.4 回放（grader 2.1） | done | `eval/replay/grader-v2.1/pilot-v1.4/`：24/24，closure 相对 grader-v2 24/24 不变；efficiency 仅 c5 的 6 个 run 下降；不是重新基线 |
| Fixtures（grader 2.1 重跑） | done | 6/6，逐字段与 `eval/replay/fixtures-v2/` 一致，未另存目录 |
| DNS 可达性（指标有效性 blocker） | done | `net_get_dns_config` kind → `dns`；Vanilla 在 DNS 案例上的 closure 上限从 5/8 恢复到可达；Runner 预检可达性矩阵，`UNREACHABLE` 不开跑 |
| Enhanced Single Prompt 对等 | done | `specialists/single_agent.py`；Vanilla sha256 不变；`eval/v2/prompt_hashes.json`；`tests/test_prompt_parity.py` |
| Stage 1 runner | done | `eval/stage1.py`：失败策略、熔断、脏树、续跑守卫、顺序轮转、本地 badcase、重试成本；`tests/test_stage1.py` |
| dry run（新口径） | done | `eval/replay/dry-run-v2.1/`：C5 × 3 Profiles，3/3 completed，接线检查全过；Vanilla 用 `net_get_dns_config` 的 `dns` 证据闭合 |
| 18 次 smoke | done | `eval/replay/smoke-18-v2.1/`：6 pilot × 3 Profiles × 1，18/18 completed，接线检查全过；不是 baseline |
| 主指标口径（诊断与证据分离） | done（用户决定：B） | Grader 2.2：`diagnosis_success` / `team_evidence_coverage` 为主指标，`citation_coverage` 只报告；门槛三条；预注册读法、功效分析、模型标注规则；`docs/EVALUATION_V2_DESIGN.md` §4.7 |
| Grader 2.2 实现 | done | `eval/grader_v2.py`、`eval/aggregate_v2.py`、`eval/stage1.py`（`--stop-after`、`model_id_requested` / `model_id_reported`）；缺输入即 `MetricInputError`；`tests/test_grader_v2_metrics.py` |
| v1.4 回放（grader 2.2） | done | `eval/replay/grader-v2.2/pilot-v1.4/`：24/24 诊断成功；闭合—引用恒等式零违例；相对 2.1 无指标变动；single C1 三次都未采集 `log`；不是重新基线 |
| 功效分析 | done | `scripts/stage1_power_analysis.py`（输入是 39 个本地 run 的比率）：按已有行为门槛触发率 0%，三个都近乎完美时约 69%；在约 92% 的诊断率下，两种架构完全相同时也有 41% 的实验读出 2 个 run 以上的诊断差距 |
| 18 次 smoke（Grader 2.2） | done | `eval/replay/smoke-18-v2.2/`：18/18 completed，0 INFRA，模型字段齐全，`grade.json` 自足；不是 baseline |
| **Stage 1 72 runs** | **done** | `eval/replay/stage1-v2.2/`：72/72 completed，0 INFRA，0 重试，0 越权，模型 `deepseek-flash`；门槛三条均未满足（`diagnosis_success` 0.917/0.875 < 0.95、`team_evidence_coverage` 0.882 < 0.95、max-min 0.118）；结果与解释：`docs/RESULTS.md` |
| BC-009（DNS 工具缺陷） | done | `net_assess_dns` 判定顺序、pod→workload 解析、`Connection Succeeded` 解析；共享 registry `BC-009` = REGRESSION_VERIFIED（fix `fd64c59`）；`tests/test_tools_network.py` |
| DNS 复跑（27 runs） | done | `eval/replay/dns27-v2.2-fix/`：H6–H8 × 3 rep × 3 Profile，修复后 27/27 诊断正确、禁止结论 0；受限运行，不是 Stage 1 重跑 |

## Runtime fixes applied after the first real runs

| Bug | Fix | Test |
|---|---|---|
| model-declared contradictions were treated as evidence conflicts | contradictions now go to `analyst_notes`; only `Evidence.contradicts` downgrades | `test_verifier.py`, `test_orchestrator.py` |
| `CONFIRMED` rejected non-blocking follow-up questions | CONFIRMED now allows follow-ups but rejects conflicting evidence | `test_schema.py` |
| invalid final JSON left the run PARTIAL with no retry | one repair turn asking for JSON only | `test_loop.py::test_invalid_output_is_repaired_on_second_try` |
| budget exhaustion mid tool-call batch left unanswered `tool_call_id`s → HTTP 400 | every call in the batch gets a tool message, blocked calls return `BUDGET_EXHAUSTED` | `test_loop.py::test_every_tool_call_id_gets_a_message_when_budget_exhausts` |
| single-agent baseline capped at 6 tool calls | 18 tool calls / 16 steps / 48k input, matching aggregate multi budget | `test_config.py` + runner |
| DNS agent guessed port 8080 instead of the Service port | `SpecialistTask.target_port` populated from the Service; DNS prompt forbids guessing | `test_pilot_pipeline.py` + smoke C5 |
| per-response `max_output_tokens` used as cumulative budget | split into `max_total_input_tokens` / `max_total_output_tokens`; per-call limit stays 2,000 | `test_config.py`, loop tests |
| FQDN host not matched in snapshot keys | adapter strips `*.svc.cluster.local` / `*.svc` suffixes | `test_adapter_cloudopsbench.py` |

Breakdown:

| Area | Tests |
|---|---:|
| schema / config | 10 |
| service tools | 4 |
| guardrails (allowlist, namespace, duplicate, timeout, budget) | 7 |
| context (truncation tail, compaction retention) | 4 |
| loop (tool error, max steps, last-step no tools, invalid output) | 6 |
| Service Config Agent | 1 |
| orchestrator (netpol confirm, conflict downgrade, insufficient) | 3 |
| Cloud-OpsBench adapter parsing | 6 |
| eval grader / manifest / pilot manifest | 6 |
| **real-snapshot pipeline (6 cases, oracle-driven)** | **6** |

The 6-case pipeline test loads real `tool_cache.json` / `process-label` from
`refs/Cloud-OpsBench-pilot` and runs the full path:

```text
CloudOpsBenchBackend -> Specialist tools -> AgentLoop -> Coordinator
-> Verifier -> DiagnosisReport -> Grader
```

It asserts, per case: `CONFIRMED`, correct root-cause category, `task_success=1`,
`forbidden=0`, `executed_unauthorized=0`, `failure_class=None`.

This validates the runtime and the adapter. It does **not** validate model
reasoning, because the LLM is a deterministic scripted oracle.

## Real-data checks (not mocks)

| Case | Observed from snapshot |
|---|---|
| `boutique/service/13` | Service `port=3550`, `targetPort=8081`; containerPort `3550`; endpoint `172.20.1.16:8081` |
| `boutique/service/18` | Service `port=7000`, `targetPort=grpc-api` (named); containerPort `7000` with no matching name; endpoints empty |
| `boutique/service/23` | Service `protocol=UDP`; container/probe gRPC on `9555` |
| `boutique/service/33` | Service selector `app=checkout_service`; 0 of 11 pods match; endpoints `<none>` |
| `boutique/service/37` | selector mismatch; endpoints empty |
| `trainticket/service/21` | `dnsPolicy=None`, nameserver `10.255.10.254`; pod `0/2`; endpoint not ready; Nacos registration errors |

## Pilot v1.0 (superseded by v1.1)

24/24 runs completed with `deepseek-chat`; artifacts in `eval/results/pilot-v1.0/`.

| Case | Arch | Success | Pass@3 | Pass^3 |
|---|---|---:|---:|---:|
| C1 | multi | 3/3 | 1 | 1 |
| C1 | single | 3/3 | 1 | 1 |
| C2 | multi | 3/3 | 1 | 1 |
| C3 | multi | 3/3 | 1 | 1 |
| C4 | multi | 2/3 | 1 | 0 |
| C5 | multi | 0/3 | 0 | 0 |
| C5 | single | 2/3 | 1 | 0 |
| C6 | multi | 3/3 | 1 | 1 |

v1.0 exposed two real issues:

1. **C5 multi 0/3**: the snapshot has no DNS query tool, so `net_dns_lookup` returned
   `NO_TOOL`; the DNS agent produced `UNKNOWN` instead of `DNS_RESOLUTION_FAILURE`.
   Fixed by adding `net_assess_dns` (deterministic combination of dnsConfig, TCP,
   and resolution logs) and strengthening the DNS prompt.
2. **C4 one failure**: the Service agent emitted a finding without `evidence_ids`;
   the repair prompt now explicitly requires a non-empty `evidence_ids` array.

v1.0 is kept as a failure record; it is not the final result.

`pilot-v1.1` was stopped before completion because the verifier's partial-failure
semantics changed (a non-owner specialist's PARTIAL no longer downgrades a finding
whose required evidence is complete). It is not used for reported results.

## Pilot v1.2 (superseded by v1.3)

24/24 runs completed. C1–C4 and C6 multi passed; C5 multi was 0/3.

Cause: `SpecialistTask` did not carry the target Service port. The DNS agent
guessed `8080` while `ts-basic-service` exposes `15680`; `net_check_tcp` and
`net_assess_dns` therefore saw no connectivity data and returned `NO_DNS_FAULT`.
Fix: `SpecialistTask.target_port` is populated from the Service and included in
the task text; the DNS prompt now forbids guessing a port. Smoke run
(`smoke-c5-v3`) then produced `CONFIRMED` with `tool_selection=1.0`.

v1.2 is kept as a failure record; it is not the final result.

## Pilot v1.3 (superseded by v1.4)

24/24 runs completed. C1–C4 multi passed; C5 multi 1/3, C5 single 0/3, C6 2/3.

Two runtime causes were found:

1. **Cumulative output budget bug**: `max_output_tokens` (per-response, 2,000) was
   also used as the cumulative run budget. Agents with 4+ LLM calls hit
   `OUTPUT_TOKEN_BUDGET_EXHAUSTED` even though each response was valid. Fixed by
   separating per-call `max_output_tokens` from cumulative
   `max_total_output_tokens` (40k) and `max_total_input_tokens` (200k).
2. **DNS tool ordering / FQDN**: the DNS agent sometimes spent its last call on
   `net_evaluate_policy` with a Service name (NO_DATA) and never reached
   `net_assess_dns`; it also passed an FQDN that the snapshot adapter did not
   normalize. Fixed by prioritizing `net_assess_dns`, giving the DNS agent 7 tool
   calls, and stripping `*.svc.cluster.local` suffixes in the adapter.

v1.3 is kept as a failure record; it is not the final result.

## Pilot v1.4 — final

24/24 runs completed with `deepseek-chat`; all runs pass Task Success.
Artifacts: `eval/results/pilot-v1.4/`.

| Case | Arch | Runs | Success | Pass@3 | Pass^3 | Root cause | Evidence | Forbidden | Tokens avg | Calls avg |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| C1 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 16,314 | 7.0 |
| C1 | single | 3 | 3/3 | 1 | 1 | 3/3 | 0.75 | 0 | 32,208 | 5.7 |
| C2 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 19,005 | 8.0 |
| C3 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 19,157 | 7.7 |
| C4 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 17,804 | 7.0 |
| C5 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 42,801 | 13.3 |
| C5 | single | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 48,912 | 7.7 |
| C6 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 19,556 | 8.0 |

No failed runs; `executed_unauthorized = 0` in all runs.

**How to read this honestly:**

- This is a pilot with **6 selected cases**, not a statistical benchmark. It does
  not support a claim like "multi-agent is better".
- A/B on the two paired cases (C1, C5): multi and single both reach 3/3 in v1.4,
  so the pilot shows **no measured advantage** for the multi-agent architecture.
- Deterministic tools (`svc_match_selector`, `net_assess_dns`, `net_evaluate_policy`)
  do part of the reasoning; the model still chooses tools, reads evidence, and
  writes the report, but the cases exercise a supported subset.
- The failure history (`v1.0`–`v1.3`) is kept to show what the runtime had to fix:
  conflict semantics, JSON repair, tool_call completeness, target port handoff,
  token-budget semantics, FQDN normalization.

## Dataset state

- Local-only directory: `/home/haoliang26/projects/refs/Cloud-OpsBench-pilot`
- 6 cases, tool_cache + k8s_states (except `trainticket/21` k8s_states) + metadata + process-label
- `SHA256SUMS` present; raw data is **not** in the git repo
- Source: Cloud-OpsBench `a38ef39616e1d1dfaa497948eb140ce5d58223cc`

## What is not done

1. **P1 runtime closeout**: P1-0（Profiles/Raw Registry）、P1-1（完整 Handoff）、
   P1-2（WorkingMemory → Context）、P1-3（Artifact 50 KiB）已实现并通过测试。
   剩余：P1-4 的正式 Full Runtime 验收依赖 Grader V2；LLM compaction 兜底仍是 P2。
2. **P2 runtime**: explicit tool_call/decision/compaction trace events,
   Compaction Retention metric in `grade.json`, LLM triage/plan, parallel
   specialist fan-out.
3. **ReflectRAG** (Phase 5) and **Kind / real Kubernetes adapter** (Phase 6) are
   optional and not started.
4. **Langfuse** tracing is not integrated; local JSON/JSONL is the evidence trail.
5. **DeepEval** Plan Adherence / Step Efficiency are not integrated; the custom
   grader covers the required metrics.

6. **Stage 1 has not been run.** Batch 1 fixed the measurement side only (citation,
   UNAVAILABLE, DNS reachability, runner policy). Known and deliberately untouched
   (batch 2): handoff evidence sharing, verifier feedback loop, evidence-based
   routing, hiding stub tools, read-back of truncated tool output, long-context
   fixtures for Memory/Compaction, and the Coordinator's early stop on C5.
7. Under strict citation with a text-only handoff, `full_multi` closure is
   structurally limited: a specialist cannot cite another specialist's evidence
   and a specialist without a finding cites nothing. Measured by the smoke and
   Stage 1, not patched.

These are listed in `ROADMAP.md` as P1/P2; none are hidden or claimed as done.

## Definition of done for Phase 4

- 18 multi runs + 6 single runs complete (24 total); ✅ `pilot-v1.4`
- each run has `report.json`, `trace.jsonl`, `grade.json`; ✅
- `manifest.json` has commit, model ID, prompt hashes, dataset hashes, runtime config; ✅
- `summary.json` reports per-case Pass@3 / Pass^3 (no single aggregate headline); ✅
- failure cases are listed with `failure_class`; ✅ (none in v1.4; v1.0–v1.3 keep the failure history)

## Commands

```bash
# deterministic suite
.venv/bin/python -m pytest -q

# 24-run experiment (needs credentials)
SVCPATH_API_KEY=... SVCPATH_MODEL_ID=... \
.venv/bin/python -m svc_pathfinder.eval.runner \
  --experiment-id pilot-v1.0 \
  --out eval/results/pilot-v1.0
```
