"""Runtime configuration. All budgets are explicit so a run is reproducible."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class RuntimeConfig:
    model_id: str = "unset"
    temperature: float = 0.2

    max_steps: int = 8
    max_tool_calls: int = 6
    max_input_tokens: int = 24_000          # per LLM context budget
    max_total_input_tokens: int = 200_000   # cumulative run budget
    max_total_output_tokens: int = 40_000   # cumulative run budget
    max_output_tokens: int = 2000           # per LLM response
    wall_clock_seconds: int = 90

    tool_timeout_seconds: int = 5
    retry_transient: int = 1

    context_window: int = 32_000
    compaction_threshold_pct: float = 0.75

    dataset_root: Path = field(default_factory=lambda: Path("refs/Cloud-OpsBench-pilot"))
    artifacts_dir: Path = field(default_factory=lambda: Path("artifacts"))

    @classmethod
    def from_env(cls) -> "RuntimeConfig":
        return cls(
            model_id=os.getenv("SVCPATH_MODEL_ID", "unset"),
            temperature=float(os.getenv("SVCPATH_TEMPERATURE", "0.2")),
            max_output_tokens=int(os.getenv("SVCPATH_MAX_OUTPUT_TOKENS", "2000")),
            max_steps=int(os.getenv("SVCPATH_MAX_STEPS", "8")),
            max_tool_calls=int(os.getenv("SVCPATH_MAX_TOOL_CALLS", "6")),
            max_input_tokens=int(os.getenv("SVCPATH_MAX_INPUT_TOKENS", "24000")),
            max_total_input_tokens=int(os.getenv("SVCPATH_MAX_TOTAL_INPUT_TOKENS", "200000")),
            max_total_output_tokens=int(os.getenv("SVCPATH_MAX_TOTAL_OUTPUT_TOKENS", "40000")),
            wall_clock_seconds=int(os.getenv("SVCPATH_WALL_CLOCK_SECONDS", "90")),
            tool_timeout_seconds=int(os.getenv("SVCPATH_TOOL_TIMEOUT_SECONDS", "5")),
            retry_transient=int(os.getenv("SVCPATH_RETRY_TRANSIENT", "1")),
            context_window=int(os.getenv("SVCPATH_CONTEXT_WINDOW", "32000")),
            compaction_threshold_pct=float(os.getenv("SVCPATH_COMPACTION_THRESHOLD_PCT", "0.75")),
            dataset_root=Path(os.getenv("SVCPATH_DATASET_ROOT", "refs/Cloud-OpsBench-pilot")),
            artifacts_dir=Path(os.getenv("SVCPATH_ARTIFACTS_DIR", "artifacts")),
        )
