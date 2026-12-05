# V2-0 扫描产物

来源：Cloud-OpsBench `a38ef39616e1d1dfaa497948eb140ce5d58223cc`（Service Routing 子集，91 个案例）。

输入**只在本地**：`refs/Cloud-OpsBench-labels/<system>/<case>/{metadata.json,milestone.json}`。
原始 benchmark 数据不入库，也不再分发。

jsDelivr 是主镜像（raw.githubusercontent 当时不可达；GitHub API 每小时 60 次的限额对 182 个文件太低）。
有一个文件 `trainticket/37` 的 milestone 超过 jsDelivr 的 50 MB 包限制，由抓取脚本通过 GitHub contents API 单独获取。

## 复现

```bash
# 1. 抓取 91 个 metadata 与 process-label milestone（小文件）。
bash scripts/v2_fetch_labels.sh /home/haoliang26/projects/refs/Cloud-OpsBench-labels

# 2. 跑确定性扫描。
.venv/bin/python scripts/v2_scan.py \
  --labels-root /home/haoliang26/projects/refs/Cloud-OpsBench-labels \
  --out eval/v2 \
  --report docs/V2-0_SCAN_REPORT.md
```

## 产物

| 文件 | 含义 |
|---|---|
| `case_scores.json` | 每个案例的结构指标与分数 |
| `source_hashes.json` | 用到的每个 metadata/milestone 的 sha256 |
| `hard_set_candidates.json` | 8 个覆盖案例 + 6 个 fixture 规格 + 选择元数据 |
| `fixture_specs.json` | 只有 fixture 定义 |
| `tool_availability.json` | benchmark 工具 → 本项目工具的映射 |
| `stage1_config.json` | 72-run Stage 1 配置与 Manifest 规则 |
| `scan_summary.json` | 聚合统计 + 回归案例对比 |

`docs/V2-0_SCAN_REPORT.md` 是给人读的报告。

## 关键发现

72 个在范围内的案例在结构上同质：3–4 个 milestone、4–6 个工具、分数 16.0–19.3。
6 个回归案例已经在中位数之上（5/6）。Cloud-OpsBench Service Routing 里**没有结构上更难的子集**；
选出的 8 个案例是 **Coverage Set**，难度必须来自对抗性 fixture / 注入。
