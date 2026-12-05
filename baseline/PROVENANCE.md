# 基线来源说明

- 上游：`https://github.com/MSKazemi/KubeIntellect`
- Commit：`ca26ab71f6a2be62162aa047d959a03051ed1451`（2026-12-04，release/v2.9.1）
- 许可：MIT，Copyright (c) 2026 Mohsen Seyedkazemi Ardebili（见仓库根目录 `LICENSE`）
- 为审计导入：`v2/app`（45 个 Python 文件，7,373 行）与 `v2/tests`（14 个文件，288 个测试函数）
- 基线测试证据：`259 passed, 5 skipped` — 日志在 `artifacts/logs/phase1-baseline-pytest.log`
  - 5 个被跳过的模块依赖一个上游已在 `cb3dd1c` 移除的树外 `evaluation/` harness

## 导入的代码后来怎样了

导入的 v2 树只作为 fork 基线使用。基线提交之后，它已从工作树中移除；
具体的复用/重写/删除决定见 `docs/REUSE_MATRIX.md`。SvcPathfinder 不包含 v2 的平台层
（FastAPI/SSE/Postgres/CLI）、通用 K8s playbook，也不包含 kubectl/helm/Prometheus/Loki 工具。
