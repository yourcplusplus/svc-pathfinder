"""Shared specialist specification."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SpecialistSpec:
    name: str
    objective: str
    system_prompt: str
    allowed_tools: frozenset[str]
    max_steps: int = 8
    max_tool_calls: int = 6
