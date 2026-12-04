# Third-party notices

SvcPathfinder is an independent MIT project. This file records what was read,
what was reused, and what was not copied. It is intentionally conservative:
"design reference" means no source code was copied.

## Code reused

| Project | License | What was reused | Where |
|---|---|---|---|
| [KubeIntellect v2](https://github.com/MSKazemi/KubeIntellect) @ `ca26ab71f6a2be62162aa047d959a03051ed1451` | MIT (Copyright (c) 2026 Mohsen Seyedkazemi Ardebili) | Fork baseline: coordinator → specialists → synthesis workflow shape, structured finding/RCA idea, test-isolation approach. The platform layer and generic K8s playbooks were deleted. | `LICENSE`, `NOTICE`, `baseline/PROVENANCE.md`; remaining schemas are rewritten |

## Design references (no code copied)

| Project | License | What was studied |
|---|---|---|
| [HolmesGPT](https://github.com/robusta-dev/holmesgpt) @ `b213f8741f4eee52b5f1a25ef93ab160931c560c` | Apache-2.0 | `max_steps` loop shape, context-window compaction trigger, LLM summarization of old history, structured tool result status, repeated-tool-call safeguard, fail-closed approval |
| [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness) @ `841f76d3c51966375ebed9b25512ebce4ac02079` | MIT | Agent/Tool/Session/Scope boundaries, append-only event log, tool pipeline with pre-execute approval and post-execute freeze, `ToolRestriction {allow, deny}` semantics |
| [Pi](https://github.com/badlogic/pi-mono) @ `203feefb97725c489576acdab3669b173778442d` | MIT | Tiny agent loop, error-as-tool-result, head/tail truncation with spill-to-file, append-only JSONL session |
| [K8sGPT](https://github.com/k8sgpt-ai/k8sgpt) @ `97faaf4c6df2cb3d3508d9b606a91d0e8466578f` | Apache-2.0 | Analyzer result shape (`kind`, `name`, `parentObject`, failure text), service/pod/netpol check ideas |
| [Claude Code](https://code.claude.com/docs) | Documentation only | Memory hierarchy, compaction behavior, permission/hook behavior — public docs only, no source |
| [OpsLens](https://github.com/) local ref `df4e06d342533db6a619967ca8bbf6d2263453f7` | **No license file** | Read-only research. No code, structure, or implementation detail was copied. |

## Datasets

| Dataset | License | Use |
|---|---|---|
| [Cloud-OpsBench](https://github.com/LLM4Ops/Cloud-OpsBench) @ `a38ef39616e1d1dfaa497948eb140ce5d58223cc` | MIT (repository; Copyright (c) 2026 Yilun Wang) | Pilot case labels and process annotations. Raw snapshots are **not redistributed** with SvcPathfinder. |

Cloud-OpsBench embeds trimmed third-party application source (Online Boutique;
upstream `GoogleCloudPlatform/microservices-demo`, Apache-2.0) without shipping
the upstream license/notice files. SvcPathfinder therefore does not vendor
`benchmark/**/code/`, `tool_cache.json`, or `k8s_states.json`. Evaluation reads
them from a local `refs/Cloud-OpsBench` checkout and records their hashes.

## Explicitly not used

- OpsLens code or structure (no license).
- HolmesGPT `tool_calling_llm.py` or any complete HolmesGPT module.
- OpenCodeReview-QE's Messages-strict Replay, Fake LLM/MCP providers, or Harness Runner.
- Cordis (not introduced anywhere in this project).
