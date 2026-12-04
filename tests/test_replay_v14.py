import hashlib
import json
from pathlib import Path

from svc_pathfinder.eval.replay_v14 import replay_v14


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
        return json.loads(
            (tmp_path / "replay" / "runs" / run / "grade_v2.json").read_text()
        )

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
