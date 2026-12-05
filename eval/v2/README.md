# V2-0 scan artifacts

**English** | [中文](README_ZH.md)

Source: Cloud-OpsBench `a38ef39616e1d1dfaa497948eb140ce5d58223cc`
(Service Routing subset, 91 cases).

Inputs are **local-only**: `refs/Cloud-OpsBench-labels/<system>/<case>/{metadata.json,milestone.json}`.
Raw benchmark data is not committed and is not redistributed.

jsDelivr is the primary mirror (raw.githubusercontent was unreachable; the GitHub
API limit of 60/h is too low for 182 files). One file, `trainticket/37`
milestone, exceeds jsDelivr's 50 MB package limit and is fetched through the
GitHub contents API by the fetch script.

## Reproduce

```bash
# 1. Fetch 91 metadata + process-label milestones (small files).
bash scripts/v2_fetch_labels.sh /home/haoliang26/projects/refs/Cloud-OpsBench-labels

# 2. Run the deterministic scan.
.venv/bin/python scripts/v2_scan.py \
  --labels-root /home/haoliang26/projects/refs/Cloud-OpsBench-labels \
  --out eval/v2 \
  --report docs/V2-0_SCAN_REPORT.md
```

## Outputs

| File | Meaning |
|---|---|
| `case_scores.json` | per-case structural metrics + score |
| `source_hashes.json` | sha256 of every metadata/milestone used |
| `hard_set_candidates.json` | 8 coverage cases + 6 fixture specs + selection meta |
| `fixture_specs.json` | fixture definitions only |
| `tool_availability.json` | benchmark tool → our tool mapping |
| `stage1_config.json` | 72-run Stage 1 configuration and Manifest rules |
| `scan_summary.json` | aggregate stats + regression comparison |

`docs/V2-0_SCAN_REPORT.md` is the human-readable report.

## Key finding

The 72 in-scope cases are structurally homogeneous: 3–4 milestones, 4–6 tools,
score 16.0–19.3. The 6 regression cases are already at/above the median (5/6).
There is **no structurally harder subset** in Cloud-OpsBench Service Routing;
the 8 selected cases are a **Coverage Set**, and difficulty must come from
adversarial fixtures/injections.
