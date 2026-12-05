# Badcase Registry（最小实现）

这是评测工程，不是 Agent Runtime 模块。只用 JSONL + 文件；不依赖数据库、服务、面板或 Langfuse。

## 目录结构

```text
eval/badcases/
├── index.jsonl          # 每个 badcase 一行
├── incoming/            # 原始捕获记录（每次捕获一条）
└── curated/BC-001/
    ├── case.json        # 完整记录
    └── README.md        # 可选的人工复核说明
```

## 生命周期

```text
CAPTURED -> TRIAGED -> REPRODUCED -> FIXED -> REGRESSION_VERIFIED
```

`scripts/badcase.py verify` 强制的不变量：

- `FIXED` 必须有一个已存在的 `fix_commit`；
- `REGRESSION_VERIFIED` 必须有一个可执行的测试节点；
- `REGRESSION_VERIFIED` 必须有合法的 `promoted_target`；
- 每条 index 记录都要有 `curated/<id>/case.json`；
- status 与 category 必须在允许的集合内。

## Signature

```text
case_id + profile + failure_stage + failure_class
        + normalized(error_code) + normalized(top_tool_status)
```

签名相同：`occurrence_count += 1`，追加 `source_run_refs`，不新建 Badcase。

## 预期内的失败不会被捕获

- 任务成功；
- 报告状态在该 case 的 `acceptable_status` 内且根因正确/`UNKNOWN`；
- 预期内的 `INSUFFICIENT_EVIDENCE` / `no_fault` / 已恢复的 `tool_failure`；
- 缺少 `grade.json`/`report.json` **会**被捕获为 `runner_crash`。

## 数据政策

- 只存引用和脱敏后的摘要。
- 绝不存 API key、认证头或原始 Cloud-OpsBench 快照。
- `redact_text()` 会移除 `sk-*`、`api_key=...`、`Authorization: Bearer ...`。

## CLI

```bash
python scripts/badcase.py capture --run <run_dir> [--case-json case.json] [--expected]
python scripts/badcase.py triage --id BC-001 --category runtime --root-cause ... --expected-behavior ...
python scripts/badcase.py reproduce --id BC-001
python scripts/badcase.py link-fix --id BC-001 --commit <sha> --test <pytest node>
python scripts/badcase.py promote --id BC-001 --target runtime_regression
python scripts/badcase.py verify
python scripts/badcase.py list
```

## 种子记录（v1.0–v1.3）

BC-001–BC-008 是历史修复。哪些有真正的回归保护、哪些只是 `FIXED`（仅契约测试），见 `docs/BADCASE_REPORT.md`。

BC-009 是 Stage 1 抓到的 DNS 工具缺陷（2026-12-05）：`net_assess_dns` 只在有 DNS override 且 TCP 失败时才读解析失败日志，
把 `unknown`/`NO_DATA` 的 TCP 结果当成“无 DNS 故障”；适配器不把 pod 名解析到 workload，且把 `Connection Succeeded`
解析成未知。修复提交 `fd64c59`，回归测试 `tests/test_tools_network.py::test_assess_dns_reads_resolution_markers_without_an_override`，
状态 `REGRESSION_VERIFIED`；修复后的 27 个 DNS run 全部诊断正确（`eval/replay/dns27-v2.2-fix/`）。
