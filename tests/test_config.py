import svc_pathfinder
from svc_pathfinder.config import RuntimeConfig


def test_version():
    assert svc_pathfinder.__version__ == "0.1.0"


def test_runtime_config_defaults_are_explicit():
    cfg = RuntimeConfig()
    assert cfg.max_steps == 8
    assert cfg.max_tool_calls == 6
    assert cfg.tool_timeout_seconds == 5
    assert 0 < cfg.compaction_threshold_pct < 1
