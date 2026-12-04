"""Shared specialist specification."""

from __future__ import annotations

from dataclasses import dataclass

from svc_pathfinder.runtime.schema import RootCauseCategory


@dataclass(frozen=True)
class SpecialistSpec:
    name: str
    objective: str
    system_prompt: str
    allowed_tools: frozenset[str]
    max_steps: int = 8
    max_tool_calls: int = 6
    # Root-cause categories this specialist may claim. A finding outside this set
    # is kept as an open question instead, so it can never outrank the specialist
    # that owns the cause. None means unrestricted (single-agent baselines).
    allowed_categories: frozenset[RootCauseCategory] | None = None
