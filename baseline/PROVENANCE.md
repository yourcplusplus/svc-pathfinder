# Baseline provenance

- Upstream: `https://github.com/MSKazemi/KubeIntellect`
- Commit: `ca26ab71f6a2be62162aa047d959a03051ed1451` (2026-12-04, release/v2.9.1)
- License: MIT, Copyright (c) 2026 Mohsen Seyedkazemi Ardebili (see repository root `LICENSE`)
- Imported for audit: `v2/app` (45 Python files, 7,373 lines) and `v2/tests` (14 files, 288 test functions)
- Baseline test evidence: `259 passed, 5 skipped` — log at `artifacts/logs/phase1-baseline-pytest.log`
  - the 5 skipped modules depend on an out-of-tree `evaluation/` harness removed upstream in `cb3dd1c`

## What happened to the imported code

The imported v2 tree was used only as a fork baseline. After the baseline commit it was
removed from the working tree; see `docs/REUSE_MATRIX.md` for the exact reuse/rewrite/delete
decisions. No v2 platform layer (FastAPI/SSE/Postgres/CLI), no generic K8s playbooks, and no
kubectl/helm/Prometheus/Loki tools are part of SvcPathfinder.
