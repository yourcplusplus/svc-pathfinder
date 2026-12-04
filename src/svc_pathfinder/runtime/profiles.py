"""Execution profiles for evaluation V2.

Profiles are explicit configuration, not three copies of the runtime. They define
which mechanisms are enabled and which tool registry is visible to the LLM.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Literal


class ProfileName(StrEnum):
    VANILLA = "vanilla"
    ENHANCED_SINGLE = "enhanced_single"
    FULL_MULTI = "full_multi"


@dataclass(frozen=True)
class Profile:
    name: ProfileName
    agent_mode: Literal["single", "multi"]
    tool_profile: Literal["raw", "professional"]
    memory_mode: Literal["none", "digest"]
    compaction_mode: Literal["none", "deterministic"]
    verifier_enabled: bool
    handoff_enabled: bool
    context_window: int = 32_000
    max_steps: int = 16
    max_tool_calls: int = 18
    max_total_input_tokens: int = 200_000
    max_total_output_tokens: int = 40_000

    def flags(self) -> dict[str, object]:
        return asdict(self)

    @property
    def is_single(self) -> bool:
        return self.agent_mode == "single"


PROFILES: dict[ProfileName, Profile] = {
    ProfileName.VANILLA: Profile(
        name=ProfileName.VANILLA,
        agent_mode="single",
        tool_profile="raw",
        memory_mode="none",
        compaction_mode="none",
        verifier_enabled=False,
        handoff_enabled=False,
    ),
    ProfileName.ENHANCED_SINGLE: Profile(
        name=ProfileName.ENHANCED_SINGLE,
        agent_mode="single",
        tool_profile="professional",
        memory_mode="digest",
        compaction_mode="deterministic",
        verifier_enabled=True,
        handoff_enabled=False,
    ),
    ProfileName.FULL_MULTI: Profile(
        name=ProfileName.FULL_MULTI,
        agent_mode="multi",
        tool_profile="professional",
        memory_mode="digest",
        compaction_mode="deterministic",
        verifier_enabled=True,
        handoff_enabled=True,
    ),
}


def get_profile(name: str | ProfileName) -> Profile:
    try:
        return PROFILES[ProfileName(name)]
    except (ValueError, KeyError) as exc:
        raise ValueError(f"unknown profile {name!r}") from exc
