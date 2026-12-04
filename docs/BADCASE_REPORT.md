# Badcase Registry — Audit & Acceptance Report

日期：2026-12-04
状态：**B1 最小闭环已实现；6 个历史问题有回归保护，2 个仅 FIXED（契约测试，不含模型行为）**。

## 1. 审计结论（实现前）

只读检查：

```text
grep -RIn "badcase|bad case|BC-[0-9]"  -> 0 命中
find eval -maxdepth 3 -type d           -> 只有 results/ 与 v2/
find . -iname '*regress*'               -> 无
runner: write_run()                     -> 只写 report/grade/trace，无失败归档
```

实现前只有：历史失败运行、trace/report/grade、部分修复测试、v1.4 Regression Set。
**没有 Badcase ID、索引、生命周期、fix/test 强制关联。**

## 2. 实现内容

| 能力 | 文件 | 验收 |
|---|---|---|
| Registry / 生命周期 / signature | `src/svc_pathfinder/eval/badcase.py` | `tests/test_badcase_registry.py` |
| CLI | `scripts/badcase.py` | `capture/triage/reproduce/link-fix/promote/verify/list` |
| 自动捕获 | `eval/runner.py` | 失败 grade 或异常 run 写 incoming；测试覆盖 success skip / dedupe / missing grade |
| 历史种子 | `eval/badcases/curated/BC-001..008` | `scripts/badcase.py verify` → `ok: true` |
| 文档 | `eval/badcases/README.md` | 生命周期、signature、数据策略 |

验证：

```text
$ .venv/bin/python scripts/badcase.py --root eval/badcases verify
{"ok": true, "errors": []}

$ .venv/bin/python -m pytest -q
90 passed
```

## 3. BC-001–BC-008 状态

| ID | 问题 | 来源 | Fix commit | 回归证据 | 状态 |
|---|---|---|---|---|---|
| BC-001 | 模型自述 contradiction 被当证据冲突 | historical_run | `8f6a0fe` | `tests/test_verifier.py::test_evidence_level_conflict_downgrades_to_probable` | **REGRESSION_VERIFIED** |
| BC-002 | 非法 JSON 无 repair turn | historical_run | `8f6a0fe` | `tests/test_loop.py::test_invalid_output_is_repaired_on_second_try` | **REGRESSION_VERIFIED** |
| BC-003 | tool_call_id 未全部响应 → HTTP 400 | historical_run | `dee432a` | `tests/test_loop.py::test_every_tool_call_id_gets_a_message_when_budget_exhausts` | **REGRESSION_VERIFIED** |
| BC-004 | DNS Agent 猜端口 8080 | historical_run | `0ab5c4c` | `tests/test_target_port.py::test_task_text_carries_target_port` | FIXED（契约测试；模型行为未证明） |
| BC-005 | Single-Agent 被 6 次 tool call 卡死 | historical_run | `dee432a` | `tests/test_budgets.py::test_single_profile_allows_more_than_six_tool_calls` | **REGRESSION_VERIFIED** |
| BC-006 | per-response output token 被当累计预算 | historical_run | `8c6d4f1` | `tests/test_budgets.py::test_cumulative_output_budget_is_not_the_per_call_limit` | **REGRESSION_VERIFIED** |
| BC-007 | FQDN 未归一化 | historical_run | `8c6d4f1` | `tests/test_adapter_cloudopsbench.py::test_adapter_normalizes_fqdn_host` | **REGRESSION_VERIFIED** |
| BC-008 | DNS 工具顺序浪费预算 | historical_run | `8c6d4f1` | `tests/test_target_port.py::test_dns_prompt_prioritizes_assessment_and_target_port` | FIXED（prompt 契约；模型排序未证明） |

统计：**6 REGRESSION_VERIFIED，2 FIXED-only**。

### 为什么 BC-004 / BC-008 不是 VERIFIED

- BC-004 的测试证明 `target_port` 进入 task 文本与 DNS prompt，不证明模型一定使用它；
- BC-008 的测试证明 prompt 顺序、工具 allowlist 和 7 次预算，不证明模型不会先调 policy；
- 两者都需要固定模型配置的 **Model Evaluation** 才能验证行为，不能伪装成稳定单测。

## 4. 验收清单

| 要求 | 状态 |
|---|---|
| 自动捕获非预期失败 | ✅ 失败 grade + 异常 run；预期行为跳过 |
| 规范化 signature + 去重 + occurrence_count | ✅ |
| 只保存引用与摘要 | ✅ |
| 覆盖 Runner 崩溃 / 无 grade.json | ✅ `runner_crash` |
| BC-001–008 种子，真实来源/commit/test | ✅；2 个标 FIXED |
| BC-008 补确定性回归 | ✅ prompt 契约测试（不等同模型行为） |
| 区分 deterministic / model_eval | ✅ `regression_kind` |
| Promotion 人工审核 + 四类目标隔离 | ✅ CLI `promote` + `promoted_target` |
| Secret redaction | ✅ `redact_text` + 测试 |
| 不引入数据库/服务/Dashboard | ✅ JSONL + 文件 + CLI |

## 5. 仍未覆盖

1. Stage 1 尚未运行，自动捕获只在测试中验证；真实 72-run 失败捕获待 Stage 1。
2. Model Evaluation 类型的 Badcase（BC-004/008 的行为层）还没有固定模型配置的评测记录。
3. `promote` 要求 `FIXED` + 存在的 `fix_commit` + 存在的测试节点 + `test_evidence.passed`；它本身不执行 pytest，CI 负责执行并记录 output hash。
4. 没有 Web UI；按设计不需要。

## 6. 使用方式

```bash
# 自动捕获一次失败 run
python scripts/badcase.py capture --run eval/results/<exp>/runs/<run>

# 人工 triage + 复现
python scripts/badcase.py triage --id BC-009 --category runtime \
  --root-cause "..." --expected-behavior "..."
python scripts/badcase.py reproduce --id BC-009

# 修复后关联 commit 与测试
python scripts/badcase.py link-fix --id BC-009 \
  --commit <sha> --test tests/test_xxx.py::test_yyy

# 人工审核后提升
python scripts/badcase.py promote --id BC-009 --target runtime_regression

# 校验所有状态/链接
python scripts/badcase.py verify
```
