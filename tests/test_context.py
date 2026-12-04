from svc_pathfinder.runtime.context import (
    ContextAssembler,
    estimate_tokens,
    truncate_tool_output,
)
from svc_pathfinder.runtime.memory import WorkingMemory
from svc_pathfinder.runtime.schema import Evidence, EvidenceKind, ResourceRef, TrustLevel


def _evidence(i: int) -> Evidence:
    return Evidence(
        id=f"ev-{i}",
        kind=EvidenceKind.SERVICE_CONFIG,
        source="svc_get_service",
        resource=ResourceRef(kind="Service", namespace="shop", name="payments"),
        trust_level=TrustLevel.SNAPSHOT,
        summary=f"observation {i}",
    )


def test_estimate_tokens_is_stable():
    assert estimate_tokens("abcd" * 10) == 10
    assert estimate_tokens("") == 1


def test_truncate_keeps_tail_error():
    lines = [f"line {i}" for i in range(400)]
    lines[380] = "2026-01-01 ERROR connection refused by backend"
    text = "\n".join(lines)
    trimmed, truncated = truncate_tool_output(text, max_chars=1000)
    assert truncated is True
    assert "ERROR connection refused" in trimmed
    assert "truncated" in trimmed


def test_truncate_noop_when_short():
    text = "short output"
    trimmed, truncated = truncate_tool_output(text)
    assert trimmed == text
    assert truncated is False


def test_compaction_keeps_evidence_ids_and_reduces_history():
    assembler = ContextAssembler(context_window=200, compaction_threshold_pct=0.5)
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": "x" * 100}
        for i in range(20)
    ]
    bundle = assembler.build(
        system_prompt="s" * 200,
        task_text="t" * 100,
        history=history,
        evidence=[_evidence(1), _evidence(2)],
    )
    assert bundle.snapshot.compacted is True
    assert bundle.snapshot.dropped_messages > 0
    assert "ev-1" in bundle.snapshot.kept_evidence_ids
    assert "ev-2" in bundle.snapshot.kept_evidence_ids
    assert any("compacted history" in str(m.get("content")) for m in bundle.messages)


def test_working_memory_digest_is_in_context():
    assembler = ContextAssembler(context_window=32_000)
    working = WorkingMemory(objective="explain why payments is unreachable")
    working.add_evidence("ev-1")
    working.add_todo("check endpoints")
    bundle = assembler.build(
        system_prompt="system",
        task_text="task",
        history=[],
        evidence=[_evidence(1)],
        working_memory=working,
    )
    user = bundle.messages[1]["content"]
    assert "## Working Memory" in user
    assert "explain why payments is unreachable" in user
    assert "ev-1" in user
    assert bundle.snapshot.layers["working"] > 0
