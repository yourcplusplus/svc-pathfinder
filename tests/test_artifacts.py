import pytest

from svc_pathfinder.runtime.artifacts import ArtifactStore, serialize_tool_data
from svc_pathfinder.runtime.guardrails import (
    CapabilityRegistry,
    RepeatedCallGuard,
    RunBudget,
    ToolExecutor,
    ToolGuard,
)
from svc_pathfinder.runtime.schema import EvidenceKind, ToolStatus, TrustLevel
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.contracts import DiagnosticTool, GetServiceArgs, ToolResult
from svc_pathfinder.tools.registry import ToolRegistry
from pathlib import Path
import svc_pathfinder

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures" / "dev"


class BigTool(DiagnosticTool):
    name = "big_tool"
    description = "returns a large payload"
    args_model = GetServiceArgs
    evidence_kind = EvidenceKind.LOG

    def run(self, backend, args):
        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary="large payload",
            source=backend.source,
            trust_level=TrustLevel.UNTRUSTED,
            data={"log": "x" * 60_000},
        )


class SmallTool(DiagnosticTool):
    name = "small_tool"
    description = "returns a small payload"
    args_model = GetServiceArgs
    evidence_kind = EvidenceKind.LOG

    def run(self, backend, args):
        return ToolResult(
            status=ToolStatus.SUCCESS,
            summary="small payload",
            source=backend.source,
            trust_level=TrustLevel.UNTRUSTED,
            data={"log": "x" * 100},
        )


def _executor(tmp_path, tool) -> tuple[ToolExecutor, ArtifactStore]:
    registry = ToolRegistry([tool])
    guard = ToolGuard(
        CapabilityRegistry({"service_config": frozenset({tool.name})}),
        registry,
        incident_namespace="shop",
    )
    budget = RunBudget(
        max_steps=2,
        max_tool_calls=2,
        max_input_tokens=10000,
        max_output_tokens=10000,
        wall_clock_seconds=10,
    )
    store = ArtifactStore(tmp_path / "artifacts")
    executor = ToolExecutor(
        FixtureBackend(FIXTURES / "selector_mismatch"),
        registry,
        guard,
        budget,
        RepeatedCallGuard(),
        artifacts=store,
        run_id="run-1",
    )
    return executor, store


def test_serialize_uses_utf8_bytes():
    payload = serialize_tool_data({"message": "中文"})
    assert payload == json_bytes({"message": "中文"})


def json_bytes(obj) -> bytes:
    import json

    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


@pytest.mark.asyncio
async def test_large_output_spills_to_artifact(tmp_path):
    executor, _ = _executor(tmp_path, BigTool())
    execution = await executor.execute(
        "service_config", "big_tool", {"namespace": "shop", "name": "payments"}
    )
    assert execution.record.status == ToolStatus.SUCCESS
    assert execution.evidence is not None
    assert execution.evidence.artifact_ref
    assert execution.evidence.payload_digest
    ref = Path(execution.evidence.artifact_ref)
    assert ref.is_file()
    assert ref.read_bytes()
    assert execution.result.artifact_sha256


@pytest.mark.asyncio
async def test_small_output_has_no_artifact(tmp_path):
    executor, _ = _executor(tmp_path, SmallTool())
    execution = await executor.execute(
        "service_config", "small_tool", {"namespace": "shop", "name": "payments"}
    )
    assert execution.evidence is not None
    assert execution.evidence.artifact_ref is None
    assert execution.evidence.payload_digest is None
