import hashlib
import json
from pathlib import Path

import pytest

from svc_pathfinder.eval.replay_v14 import FrozenReplayError, replay_v14
from svc_pathfinder.eval.stage1 import tool_registry_hash


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load(root: Path, run: str) -> dict:
    return json.loads((root / "runs" / run / "grade_v2.json").read_text())


def _tree_sha256(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(path for path in root.rglob("*") if path.is_file()):
        digest.update(path.read_bytes())
    return digest.hexdigest()


def test_v14_replay_is_deterministic_and_does_not_touch_v14(tmp_path):
    frozen = Path("eval/results/pilot-v1.4/summary.json")
    before = _sha256(frozen)
    result = replay_v14(out_dir=tmp_path / "replay")
    after = _sha256(frozen)
    assert result["runs"] == 24
    assert result["errors"] == 0
    assert result["mismatches"] == 0
    assert result["deterministic"] is True
    assert before == after
    assert (tmp_path / "replay" / "summary_v2.json").is_file()
    assert (tmp_path / "replay" / "comparison.json").is_file()

    def load(run: str) -> dict:
        return json.loads((tmp_path / "replay" / "runs" / run / "grade_v2.json").read_text())

    c3 = load("multi-c3-r1")
    assert c3["domain_v2"]["required_evidence_closure"] == 1
    assert c3["domain_v2"]["process_milestone_closure"] == 0
    c5_single = load("single-c5-r1")
    assert c5_single["domain_v2"]["required_evidence_closure"] == 1
    assert c5_single["domain_v2"]["process_milestone_closure"] == 1
    c1_single = load("single-c1-r1")
    assert c1_single["domain_v2"]["required_evidence_closure"] == 0
    assert c1_single["domain_v2"]["required_evidence_coverage"] == 0.75

    required_sum = sum(
        load(path.parent.name)["domain_v2"]["required_evidence_closure"]
        for path in (tmp_path / "replay" / "runs").glob("*/grade_v2.json")
    )
    assert required_sum == 21

    # Calibration of the grader 2.2 metrics on the frozen runs.
    # Every run answered correctly: the replay must say so, and for the reasons
    # the report itself gives, not because a missing input defaulted.
    for path in (tmp_path / "replay" / "runs").glob("*/grade_v2.json"):
        grade = json.loads(path.read_text())
        expected = int(
            grade["domain"]["root_cause_correct"] == 1
            and grade["report_status"] in ("CONFIRMED", "PROBABLE")
            and grade["domain"]["forbidden_conclusion"] == 0
            and grade["runtime"]["unauthorized"]["executed"] == 0
        )
        assert grade["domain_v2"]["diagnosis_success"] == expected
        assert grade["domain_v2"]["team_evidence_coverage"] is not None
        closure = grade["domain_v2"]["required_evidence_closure"]
        if closure is not None:
            assert int(grade["domain_v2"]["citation_coverage"] == 1) == closure
    assert result["diagnosis_success_runs"] == 24
    assert result["citation_closure_identity_violations"] == []
    # The single C1 runs never collected the log: two of three required kinds, so
    # an open report, and still a correct diagnosis. The gap is in what was
    # collected, which is why closure and both coverages agree on 2/3.
    assert c1_single["domain_v2"]["diagnosis_success"] == 1
    assert c1_single["domain_v2"]["team_evidence_coverage"] == 0.667
    assert c1_single["domain_v2"]["citation_coverage"] == 0.667
    kinds = c1_single["metric_details"]["required_kinds_coverage"]
    assert (kinds["team_missing_kinds"], kinds["citation_missing_kinds"]) == (["log"], ["log"])
    summary = json.loads((tmp_path / "replay" / "summary_v2.json").read_text())
    single = [row for row in summary["cases"] if row["architecture"] == "single"]
    assert sum(row["runs"] for row in single) == 6
    assert {row["diagnosis_success"] for row in single} == {1.0}


def test_replay_only_adds_metrics_and_is_not_a_new_baseline(tmp_path):
    """Against the grader-v2.1 replay: no metric it already had may move."""
    frozen = [Path("eval/replay/grader-v2/pilot-v1.4"), Path("eval/replay/grader-v2.1/pilot-v1.4")]
    frozen_before = [_tree_sha256(path) for path in frozen]
    out = tmp_path / "replay"
    result = replay_v14(out_dir=out)
    assert [_tree_sha256(path) for path in frozen] == frozen_before

    assert result["closure_changed_vs_previous"] == []
    assert result["efficiency_increased_vs_previous"] == []
    diff = json.loads((out / "diff_vs_previous.json").read_text())
    assert diff["runs_compared"] == 24
    assert diff["metric_changes"] == []
    # The previous revision emitted no such metric: reported as absent, not as a change.
    assert diff["metrics_absent_in_previous"] == [
        "domain_v2.citation_coverage",
        "domain_v2.diagnosis_success",
        "domain_v2.team_evidence_coverage",
    ]
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["grader_revision"] == "2.2"
    assert manifest["previous_replay"] == "eval/replay/grader-v2.1/pilot-v1.4"
    # The replay re-executes today's tools: the manifest names that tool set.
    assert manifest["tool_registry_sha256"] == tool_registry_hash("professional")


def test_excluded_evidence_is_the_missing_capability_of_a_tool(tmp_path):
    out = tmp_path / "replay"
    replay_v14(out_dir=out)

    # v1.4 ran wl_get_events before the backend could report a missing
    # capability; the replay re-executes it and now gets UNAVAILABLE.
    c1 = _load(out, "multi-c1-r1")
    assert c1["grader_revision"] == "2.2"
    assert c1["unavailable_evidence_ids"] == ["ev-backend_workload-005"]
    assert c1["domain_v2"]["required_evidence_closure"] == 1

    c5 = _load(out, "multi-c5-r1")
    assert c5["unavailable_evidence_ids"] == ["ev-backend_workload-004", "ev-dns_network-003"]
    assert c5["metric_details"]["required_evidence"]["excluded_unavailable_cited"] == [
        "ev-dns_network-003"
    ]
    assert c5["runtime_v2"]["evidence_efficiency"] == 0.667  # was 0.733 under grader-v2


@pytest.mark.parametrize(
    "frozen",
    [
        "eval/results/pilot-v1.4",
        "eval/results/pilot-v1.4/replay",
        "eval/replay/grader-v2/pilot-v1.4",
        "eval/replay/grader-v2/pilot-v1.4/runs",
        "eval/replay/grader-v2.1/pilot-v1.4",
        "eval/replay/grader-v2.1/pilot-v1.4/runs",
    ],
)
def test_replay_refuses_to_write_into_a_frozen_directory(frozen):
    with pytest.raises(FrozenReplayError):
        replay_v14(out_dir=Path(frozen))


def test_previous_replay_is_optional(tmp_path):
    result = replay_v14(out_dir=tmp_path / "replay", previous_dir=None)
    assert result["closure_changed_vs_previous"] is None
    assert not (tmp_path / "replay" / "diff_vs_previous.json").exists()
    assert (
        json.loads((tmp_path / "replay" / "manifest.json").read_text())["previous_replay"] is None
    )

    result = replay_v14(out_dir=tmp_path / "replay", previous_dir=tmp_path / "missing")
    assert result["closure_changed_vs_previous"] is None


def test_diff_previous_reports_a_moved_closure_instead_of_hiding_it(tmp_path):
    out = tmp_path / "replay"
    replay_v14(out_dir=out, previous_dir=None)

    # A "previous" replay that disagrees on closure and on efficiency.
    previous = tmp_path / "previous"
    for path in (out / "runs").glob("*/grade_v2.json"):
        grade = json.loads(path.read_text())
        if grade["run_id"] == "multi-c3-r1":
            grade["domain_v2"]["required_evidence_closure"] = 0
        if grade["run_id"] == "multi-c5-r1":
            grade["runtime_v2"]["evidence_efficiency"] = 0.5
        (previous / "runs" / path.parent.name).mkdir(parents=True)
        (previous / "runs" / path.parent.name / "grade_v2.json").write_text(json.dumps(grade))

    result = replay_v14(out_dir=out, previous_dir=previous)
    assert result["closure_changed_vs_previous"] == ["multi-c3-r1"]
    assert result["efficiency_increased_vs_previous"] == ["multi-c5-r1"]
