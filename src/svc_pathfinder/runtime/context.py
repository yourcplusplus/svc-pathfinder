"""Context assembly, budgeting, truncation, and deterministic compaction."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from svc_pathfinder.runtime.memory import WorkingMemory
from svc_pathfinder.runtime.schema import Evidence

_KEYWORD_RE = re.compile(
    r"error|warning|failed|failure|timeout|refused|unavailable|pending|"
    r"crashloop|oomkilled|backoff|imagepull|nxdomain|servfail|denied|not ready",
    re.IGNORECASE,
)


def estimate_tokens(text: str) -> int:
    """Cheap, stable estimate: ~4 chars per token. Never used for billing."""
    return max(1, len(text) // 4)


def truncate_tool_output(text: str, max_chars: int = 2000) -> tuple[str, bool]:
    """Head + keyword + tail truncation. Returns (text, truncated)."""
    if len(text) <= max_chars:
        return text, False

    lines = text.splitlines()
    if not lines:
        return "", False

    is_table = bool(lines) and "NAME" in lines[0].upper()
    if is_table:
        keep = lines[:1] + lines[1:31]
        kept_ids = {i for i, _ in enumerate(lines[:31])}
        for i, line in enumerate(lines[31:], start=31):
            if _KEYWORD_RE.search(line):
                keep.append(line)
                kept_ids.add(i)
        keep += lines[-10:]
    else:
        head = lines[:40]
        tail = lines[-80:]
        head_ids = set(range(len(head)))
        tail_ids = set(range(max(0, len(lines) - 80), len(lines)))
        keyword_lines = [
            line
            for i, line in enumerate(lines)
            if i not in head_ids and i not in tail_ids and _KEYWORD_RE.search(line)
        ][:20]
        keep = head + keyword_lines + tail

    trimmed = "\n".join(keep)
    if len(trimmed) > max_chars:
        trimmed = trimmed[:max_chars]
    omitted = len(text) - len(trimmed)
    return f"{trimmed}\n...[truncated {omitted} chars; full output in artifact]", True


class ContextProfile(BaseModel):
    system_budget_tokens: int = 1500
    evidence_max_items: int = 8
    evidence_summary_chars: int = 240
    tool_output_max_chars: int = 2000
    history_tail_messages: int = 8
    digest_max_chars: int = 1500


class ContextSnapshot(BaseModel):
    layers: dict[str, int]
    total_tokens: int
    kept_evidence_ids: list[str]
    dropped_messages: int
    compacted: bool
    digest_hash: str


def _message_text(message: dict[str, Any]) -> str:
    content = message.get("content", "")
    if isinstance(content, list):
        return json.dumps(content, ensure_ascii=False)
    return str(content)


def _compact_digest(dropped: list[dict[str, Any]], evidence_ids: list[str]) -> str:
    lines = ["[compacted history]"]
    tool_names: list[str] = []
    for msg in dropped:
        role = msg.get("role")
        text = _message_text(msg).strip()
        if role == "user" and text:
            lines.append(f"- objective: {text[:200].replace(chr(10), ' ')}")
        elif role == "tool":
            tool_names.append(str(msg.get("name", "tool")))
            first = text.splitlines()[0][:160] if text else ""
            if first:
                lines.append(f"- {msg.get('name', 'tool')}: {first}")
        elif role == "assistant" and text:
            lines.append(f"- assistant: {text[:160].replace(chr(10), ' ')}")
    if tool_names:
        lines.append(f"- tools used: {', '.join(sorted(set(tool_names)))}")
    if evidence_ids:
        lines.append(f"- retained evidence ids: {', '.join(evidence_ids)}")
    return "\n".join(lines)


@dataclass
class ContextBundle:
    messages: list[dict[str, Any]]
    snapshot: ContextSnapshot


class ContextAssembler:
    def __init__(self, profile: ContextProfile | None = None, context_window: int = 32_000,
                 compaction_threshold_pct: float = 0.75) -> None:
        self.profile = profile or ContextProfile()
        self.context_window = context_window
        self.compaction_threshold_pct = compaction_threshold_pct

    def _evidence_block(self, evidence: list[Evidence]) -> tuple[str, list[str]]:
        items = evidence[-self.profile.evidence_max_items :]
        kept = [e.id for e in items]
        if not items:
            return "## Evidence\n(none yet)", kept
        lines = ["## Evidence (cite by id)"]
        for e in items:
            summary = e.summary[: self.profile.evidence_summary_chars]
            lines.append(f"[{e.id}] ({e.kind}, {e.trust_level}) {summary}")
        return "\n".join(lines), kept

    def build(
        self,
        *,
        system_prompt: str,
        task_text: str,
        history: list[dict[str, Any]],
        evidence: list[Evidence],
        working_memory: WorkingMemory | None = None,
    ) -> ContextBundle:
        evidence_block, kept_ids = self._evidence_block(evidence)
        working_block = ""
        if working_memory is not None:
            working_block = "## Working Memory\n" + working_memory.digest()
        system = system_prompt[: self.profile.system_budget_tokens * 4]
        user = "\n\n".join(part for part in (task_text, working_block, evidence_block) if part)

        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        messages += history

        total = sum(estimate_tokens(_message_text(m)) for m in messages)
        threshold = int(self.context_window * self.compaction_threshold_pct)
        dropped = 0

        if total > threshold and len(history) > self.profile.history_tail_messages:
            keep_tail = history[-self.profile.history_tail_messages :]
            dropped_msgs = history[: -len(keep_tail)]
            dropped = len(dropped_msgs)
            existing_ids = [e.id for e in evidence]
            digest = _compact_digest(dropped_msgs, existing_ids)
            digest = digest[: self.profile.digest_max_chars]
            messages = [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
                {"role": "assistant", "content": digest},
            ] + keep_tail
            total = sum(estimate_tokens(_message_text(m)) for m in messages)

        layers = {
            "system": estimate_tokens(system),
            "task": estimate_tokens(task_text),
            "working": estimate_tokens(working_block),
            "evidence": estimate_tokens(evidence_block),
            "history": sum(estimate_tokens(_message_text(m)) for m in history),
        }
        digest_hash = hashlib.sha256(
            json.dumps(messages, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()[:16]
        snapshot = ContextSnapshot(
            layers=layers,
            total_tokens=total,
            kept_evidence_ids=kept_ids,
            dropped_messages=dropped,
            compacted=dropped > 0,
            digest_hash=digest_hash,
        )
        return ContextBundle(messages=messages, snapshot=snapshot)
