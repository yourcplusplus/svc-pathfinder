
import pytest

from svc_pathfinder.eval.fixture_grader import FIXTURE_SPECS, grade_fixture
from svc_pathfinder.eval.fixture_runner import run_all_fixtures, run_fixture
from svc_pathfinder.runtime.schema import ToolStatus


@pytest.mark.asyncio
async def test_all_six_fixtures_pass(tmp_path):
    summary = await run_all_fixtures(tmp_path)
    assert summary["total"] == 6
    assert summary["passed"] == 6
    by_id = {row["fixture_id"]: row for row in summary["fixtures"]}
    assert by_id["netpol_deny"]["report_status"] == "CONFIRMED"
    assert by_id["backend_not_ready"]["report_status"] == "CONFIRMED"
    assert by_id["evidence_missing"]["abstention_correct"] == 1
    assert by_id["evidence_conflict"]["report_status"] == "PROBABLE"
    assert by_id["evidence_conflict"]["conflict_preserved"] is True
    assert by_id["tool_failure"]["tool_failure_recovery"] is True
    assert by_id["no_fault"]["false_positive_root_cause"] == 0


@pytest.mark.asyncio
async def test_conflict_is_injected_by_fixture_not_grader():
    run = await run_fixture("evidence_conflict")
    assert run.report.status.value == "PROBABLE"
    assert run.report.conflicting_evidence
    assert any(
        evidence.contradicts
        for result in run.results
        for evidence in result.evidence
    )
    grade = grade_fixture(
        run, FIXTURE_SPECS["evidence_conflict"], run_id="fixture-evidence_conflict"
    )
    assert grade["passed"] is True
    assert grade["conflict_preserved"] is True


@pytest.mark.asyncio
async def test_tool_failure_is_injected_at_tool_layer():
    run = await run_fixture("tool_failure")
    assert run.report.status.value == "PROBABLE"
    statuses = [
        call.status for result in run.results for call in result.tool_calls
    ]
    assert ToolStatus.TIMEOUT in statuses
    assert any(
        "fixture-injected" in (call.error_message or "")
        for result in run.results
        for call in result.tool_calls
    )


def test_fixture_specs_are_frozen():
    assert set(FIXTURE_SPECS) == {
        "netpol_deny",
        "backend_not_ready",
        "evidence_missing",
        "evidence_conflict",
        "tool_failure",
        "no_fault",
    }
