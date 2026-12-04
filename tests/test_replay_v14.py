import hashlib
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
