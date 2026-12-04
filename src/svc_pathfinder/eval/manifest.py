"""Reproducibility manifest.

A run without a manifest is not allowed into the summary report.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.runtime.profiles import Profile
from svc_pathfinder.specialists.backend_workload import SYSTEM_PROMPT as BACKEND_PROMPT
from svc_pathfinder.specialists.dns_network import SYSTEM_PROMPT as DNS_PROMPT
from svc_pathfinder.specialists.service_config import SYSTEM_PROMPT as SERVICE_PROMPT


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str | None:
    p = Path(path)
    if not p.is_file():
        return None
    return sha256_bytes(p.read_bytes())


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode())


def _case_hashes(dataset_root: Path, case_id: str) -> dict[str, str | None]:
    base = dataset_root / "benchmark" / case_id
    label = dataset_root / "process-label" / case_id / "milestone.json"
    return {
        "metadata": sha256_file(base / "metadata.json"),
        "tool_cache": sha256_file(base / "tool_cache.json"),
        "k8s_states": sha256_file(base / "raw_data" / "k8s_states.json"),
        "process_label": sha256_file(label),
    }


def build_manifest(
    *,
    experiment_id: str,
    model_id: str,
    config: RuntimeConfig,
    case_manifest_path: str | Path,
    dataset_root: str | Path,
    case_ids: list[str],
    fixtures: list[str | Path],
    git_commit: str = "unknown",
    tool_backend: str = "cloudopsbench-snapshot",
    profile: Profile | None = None,
) -> dict[str, Any]:
    dataset_root = Path(dataset_root)
    case_manifest = Path(case_manifest_path)
    return {
        "experiment_id": experiment_id,
        "git_commit": git_commit,
        "model": {
            "provider": "openai-compatible",
            "model_id": model_id,
            "temperature": config.temperature,
            "max_tokens": config.max_output_tokens,
        },
        "prompts": {
            "service_config": sha256_text(SERVICE_PROMPT),
            "backend_workload": sha256_text(BACKEND_PROMPT),
            "dns_network": sha256_text(DNS_PROMPT),
        },
        "dataset": {
            "repo": "LLM4Ops/Cloud-OpsBench",
            "commit": "a38ef39616e1d1dfaa497948eb140ce5d58223cc",
            "case_manifest_sha256": sha256_file(case_manifest),
            "case_files": {cid: _case_hashes(dataset_root, cid) for cid in case_ids},
        },
        "fixtures": {str(Path(f).name): sha256_file(f) for f in fixtures},
        "runtime": {
            "max_steps": config.max_steps,
            "max_tool_calls": config.max_tool_calls,
            "max_input_tokens": config.max_input_tokens,
            "max_total_input_tokens": config.max_total_input_tokens,
            "max_output_tokens": config.max_output_tokens,
            "max_total_output_tokens": config.max_total_output_tokens,
            "wall_clock_seconds": config.wall_clock_seconds,
            "tool_timeout_seconds": config.tool_timeout_seconds,
            "retry_transient": config.retry_transient,
            "context_window": config.context_window,
            "compaction_threshold_pct": config.compaction_threshold_pct,
        },
        "tool_backend": tool_backend,
    }


def write_manifest(path: str | Path, manifest: dict[str, Any]) -> None:
    Path(path).write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
