import json
import subprocess
from pathlib import Path

import pytest

from svc_pathfinder.eval.badcase import BadcaseRegistry, redact_text

ROOT = Path("eval/badcases")


def _write_run(path: Path, *, success: int, status: str, root: str | None) -> None:
    path.mkdir(parents=True, exist_ok=True)
    grade = {
        "run_id": path.name,
        "case_id": "boutique/service/33",
        "case_key": "C1",
        "architecture": "multi",
        "domain": {"task_success": success},
        "runtime": {"unauthorized": {"executed": 0}},
        "report_status": status,
        "failure_class": None if success else "DOMAIN_WRONG_ROOT_CAUSE",
    }
    report = {
        "status": status,
        "root_cause": {"category": root} if root else None,
        "incident_summary": "checkout cannot reach payments",
        "investigation_trace": [],
    }
    (path / "grade.json").write_text(json.dumps(grade))
    (path / "report.json").write_text(json.dumps(report))


def test_seed_registry_verifies():
    registry = BadcaseRegistry(ROOT)
    assert registry.verify() == []
    # The eight seeds stay; later verified badcases may be added beside them.
    assert {f"BC-00{index}" for index in range(1, 9)} <= {
        row.badcase_id for row in registry.load()
    }


def test_capture_skips_success(tmp_path):
    run = tmp_path / "run"
    _write_run(run, success=1, status="CONFIRMED", root="SERVICE_SELECTOR_MISMATCH")
    assert BadcaseRegistry(tmp_path / "registry").capture(run) is None


def test_capture_skips_expected_insufficient(tmp_path):
    run = tmp_path / "run"
    _write_run(run, success=0, status="INSUFFICIENT_EVIDENCE", root=None)
    case = {
        "case_id": "boutique/service/33",
        "acceptable_status": ["INSUFFICIENT_EVIDENCE"],
        "root_cause": "SERVICE_SELECTOR_MISMATCH",
    }
    assert BadcaseRegistry(tmp_path / "registry").capture(run, case=case) is None


def test_capture_dedupes_signature(tmp_path):
    registry = BadcaseRegistry(tmp_path / "registry")
    run = tmp_path / "run"
    _write_run(run, success=0, status="PROBABLE", root="SERVICE_PORT_MISMATCH")
    first = registry.capture(run)
    second = registry.capture(run)
    assert first is not None and second is not None
    assert first.badcase_id == second.badcase_id
    assert second.occurrence_count == 2
    assert len(registry.load()) == 1


def test_capture_missing_grade(tmp_path):
    run = tmp_path / "crashed"
    run.mkdir()
    (run / "error.json").write_text(json.dumps({"error": "boom"}))
    row = BadcaseRegistry(tmp_path / "registry").capture(run)
    assert row is not None
    assert row.failure_stage == "runner_crash"


def test_lifecycle_requires_commit_and_test(tmp_path):
    registry = BadcaseRegistry(tmp_path / "registry")
    run = tmp_path / "run"
    _write_run(run, success=0, status="PROBABLE", root="SERVICE_PORT_MISMATCH")
    row = registry.capture(run)
    registry.triage(
        row.badcase_id,
        category="domain",
        root_cause="wrong root cause",
        expected_behavior="selector mismatch",
    )
    registry.reproduce(row.badcase_id)
    with pytest.raises(ValueError):
        registry.link_fix(row.badcase_id, commit="deadbeef", test="tests/test_loop.py::test_happy_path_executes_tool_and_returns_finding")

    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    node = "tests/test_loop.py::test_happy_path_executes_tool_and_returns_finding"
    registry.link_fix(row.badcase_id, commit=head, test=node)
    with pytest.raises(ValueError):
        registry.promote(row.badcase_id)
    registry.record_test(
        row.badcase_id,
        commit=head,
        test=node,
        passed=True,
        command="pytest -q " + node,
        output_sha256="deadbeef",
    )
    registry.promote(row.badcase_id)
    assert registry.verify() == []


def test_redacts_api_keys():
    assert "sk-" not in redact_text("key sk-abcdef1234567890")
    assert "[REDACTED]" in redact_text("Authorization: Bearer abcdef")
