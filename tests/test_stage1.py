"""Stage 1 runner: plan, manifests, resume, failure policy, breaker and badcase staging.

The model is replaced by ScriptedLLM and the backend by the packaged
``selector_mismatch`` fixture, so the runner's orchestration is exercised without
network access or Cloud-OpsBench snapshots.
"""

import json
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

import svc_pathfinder
from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.eval import runner as eval_runner
from svc_pathfinder.eval import stage1
from svc_pathfinder.eval.aggregate_v2 import (
    STAGE1B_THRESHOLDS,
    aggregate_stage1,
    decide_stage1b,
)
from svc_pathfinder.eval.badcase import BadcaseRegistry
from svc_pathfinder.eval.manifest import sha256_file
from svc_pathfinder.llm import LLMHTTPError, LLMTimeoutError
from svc_pathfinder.runtime.loop import LLMResponse, LLMToolCall, ScriptedLLM
from svc_pathfinder.runtime.schema import EvidenceKind
from svc_pathfinder.tools.backends.fixture import FixtureBackend
from svc_pathfinder.tools.network import NetGetDnsConfig

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures" / "dev"
PROFILES = ("vanilla", "enhanced_single", "full_multi")
MEMBERSHIP = {"vanilla": ["0"], "enhanced_single": ["A"], "full_multi": ["0", "A"]}

CASE = {
    "id": "T1",
    "case_id": "test/service/1",
    "system": "test",
    "namespace": "shop",
    "query": "checkout cannot reach payments",
    "target_service": "payments",
    "source_pod": None,
    "fault_object": "app/payments",
    "root_cause": "SERVICE_SELECTOR_MISMATCH",
    "required_evidence": [{"kind": "service_config", "description": "Service selector"}],
    "expected_tools": ["svc_get_service"],
    "forbidden_conclusions": ["DNS_RESOLUTION_FAILURE"],
    "acceptable_status": ["CONFIRMED", "PROBABLE"],
}
LABEL = {
    "milestones": [
        {
            "id": "M1",
            "admissible_tool_uses": [
                {
                    "tool_name": "GetResources",
                    "arguments": {
                        "namespace": "shop",
                        "resource_type": ["services", "service", "svc"],
                        "name": "payments",
                    },
                    "evidence_patterns": [],
                }
            ],
        }
    ],
    "completion_formula": "M1",
}
STAGE = {
    "stage": "stage1",
    "unique_runs": 6,
    "cases": 1,
    "reps": 2,
    "configs": {
        "vanilla": {"runs": 2},
        "enhanced_single": {"runs": 2},
        "full_multi": {"runs": 2, "shared_by": ["0", "A"]},
    },
    "experiments": {
        "0": {"configs": ["vanilla", "full_multi"]},
        "A": {"configs": ["enhanced_single", "full_multi"]},
    },
}


def _tool_step():
    return LLMResponse(
        tool_calls=[
            LLMToolCall(
                id="t1",
                name="svc_get_service",
                arguments={"namespace": "shop", "name": "payments"},
            )
        ]
    )


def _finding(agent, model=""):
    return LLMResponse(
        content=json.dumps(
            {
                "status": "SUCCESS",
                "findings": [
                    {
                        "hypothesis": "SERVICE_SELECTOR_MISMATCH",
                        "confidence": 0.93,
                        "explanation": "selector app=payments matches no pod",
                        "evidence_ids": [f"ev-{agent}-001"],
                    }
                ],
                "open_questions": [],
                "contradictions": [],
            }
        ),
        model=model,
    )


def _no_findings():
    return LLMResponse(
        content=json.dumps(
            {"status": "SUCCESS", "findings": [], "open_questions": [], "contradictions": []}
        )
    )


def _ok(profile, model=""):
    """One evidence-collecting call, then a finding; multi adds an idle specialist."""
    if profile == "full_multi":
        return ScriptedLLM([_tool_step(), _finding("service_config", model), _no_findings()])
    agent = "vanilla_agent" if profile == "vanilla" else "single_agent"
    return ScriptedLLM([_tool_step(), _finding(agent, model)])


def _invalid(profile):
    """Two invalid final answers per agent exhaust the single repair attempt."""
    return ScriptedLLM([LLMResponse(content="not json")] * (6 if profile == "full_multi" else 2))


class _HttpError:
    """A client that raises a plain exception, as the v1.x client did."""

    def __init__(self, message: str) -> None:
        self.message = message

    async def complete(self, messages, tools, tool_choice):
        raise RuntimeError(self.message)


class _TypedError:
    """A client raising the typed exceptions of ``svc_pathfinder.llm``."""

    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    async def complete(self, messages, tools, tool_choice):
        raise self.exc


DOWN = _HttpError("LLM HTTP 503: upstream unavailable")


class _FailMidway:
    """Answers the first call, then the provider fails: the attempt spent tokens."""

    def __init__(self, message: str) -> None:
        self.message = message
        self.calls = 0

    async def complete(self, messages, tools, tool_choice):
        self.calls += 1
        if self.calls == 1:
            return _tool_step()
        raise RuntimeError(self.message)


class Harness:
    """Scripted ``run_profile``: each (profile, rep) consumes one script per attempt."""

    def __init__(self, monkeypatch) -> None:
        self.sequences: dict[tuple[str, int], list] = {}
        self.calls: list[str] = []
        monkeypatch.setattr(
            stage1,
            "build_backend",
            lambda root, case_id: FixtureBackend(FIXTURES / "selector_mismatch"),
        )
        monkeypatch.setattr(stage1, "_client", lambda *args, **kwargs: None)
        monkeypatch.setattr(stage1, "_git_commit", lambda: "testcommit")
        monkeypatch.setattr(stage1, "dirty_paths", lambda *args, **kwargs: [])
        monkeypatch.setattr(stage1, "run_profile", self._run_profile)

    def script(self, profile: str, rep: int, *factories) -> None:
        self.sequences[(profile, rep)] = list(factories)

    def _llm(self, profile: str, rep: int):
        sequence = self.sequences.get((profile, rep))
        if not sequence:
            return _ok(profile)
        factory = sequence.pop(0) if len(sequence) > 1 else sequence[0]
        return factory(profile)

    async def _run_profile(self, profile_name, *, task, backend, client, config, run_id):
        rep = int(run_id.rsplit("-r", 1)[1])
        self.calls.append(run_id)
        return await eval_runner.run_profile(
            profile_name,
            task=task,
            backend=backend,
            client=self._llm(profile_name, rep),
            config=config,
            run_id=run_id,
        )


@pytest.fixture
def workspace(tmp_path):
    dataset = tmp_path / "dataset"
    case_dir = dataset / "benchmark" / CASE["case_id"]
    label_dir = dataset / "process-label" / CASE["case_id"]
    (case_dir / "raw_data").mkdir(parents=True)
    label_dir.mkdir(parents=True)
    (case_dir / "metadata.json").write_text(
        json.dumps({"namespace": "shop", "query": CASE["query"]})
    )
    (case_dir / "tool_cache.json").write_text("{}")
    (case_dir / "raw_data" / "k8s_states.json").write_text("{}")
    (label_dir / "milestone.json").write_text(json.dumps(LABEL))
    cases_path = tmp_path / "cases.json"
    cases_path.write_text(
        json.dumps(
            {
                "version": "test-set",
                "frozen": True,
                "dataset": {"repo": "test", "commit": "test", "root": str(dataset)},
                "cases": [CASE],
            }
        )
    )
    (tmp_path / "cases.sha256").write_text(f"{sha256_file(cases_path)}  cases.json\n")
    stage_path = tmp_path / "stage.json"
    stage_path.write_text(json.dumps(STAGE))
    return SimpleNamespace(
        dataset=dataset,
        cases=cases_path,
        stage=stage_path,
        out=tmp_path / "out",
        badcases=tmp_path / "badcases",
    )


async def _run(ws, *, retry_delays=(0, 0), config=None, **overrides):
    options = {
        "dataset_root": ws.dataset,
        "case_manifest_path": ws.cases,
        "stage_config_path": ws.stage,
        "out_dir": ws.out,
        "model_id": "scripted-model",
        "base_url": "http://unused",
        "api_key": "unused-key",
        "config": config or RuntimeConfig(),
        "badcase_root": ws.badcases,
        "retry_delays": retry_delays,
        "log": lambda _message: None,
        **overrides,
    }
    return await stage1.run_stage1(**options)


def _read(path: Path):
    return json.loads(path.read_text())


def _run_dir(ws, run_id: str) -> Path:
    return ws.out / "runs" / run_id


# ── plan ──────────────────────────────────────────────────────────────────────


def test_plan_matches_the_frozen_stage_config():
    stage_config = stage1.load_stage_config()
    manifest = stage1.load_case_manifest(stage1.DEFAULT_CASE_MANIFEST)
    profiles = list(stage_config["configs"])
    membership = stage1.membership_from_config(stage_config, profiles)
    plan = stage1.plan_runs(manifest["cases"], stage_config["reps"], profiles, membership)

    assert len(plan) == stage_config["unique_runs"] == 72
    assert Counter(item.profile for item in plan) == {profile: 24 for profile in profiles}
    assert Counter(item.case_key for item in plan) == {case["id"]: 9 for case in manifest["cases"]}
    assert len({item.run_id for item in plan}) == 72
    assert membership == MEMBERSHIP
    assert stage1.experiments_from_config(stage_config) == {
        "0": ("vanilla", "full_multi"),
        "A": ("enhanced_single", "full_multi"),
    }
    # Pre-registered budget and metric list match what the runner and the
    # aggregation enforce.
    assert stage_config["budget"]["wall_clock_seconds"] == 180
    assert "root_cause_correct" in stage_config["secondary_metrics"]
    assert "joint_rca_correct" not in stage_config["secondary_metrics"]


def test_profile_order_rotates_by_rep_and_arms_stay_together():
    plan = stage1.plan_runs([CASE], 3, list(PROFILES), MEMBERSHIP)
    order = [[item.run_id for item in plan[index : index + 3]] for index in range(0, len(plan), 3)]
    assert order == [
        ["vanilla-t1-r1", "enhanced_single-t1-r1", "full_multi-t1-r1"],
        ["enhanced_single-t1-r2", "full_multi-t1-r2", "vanilla-t1-r2"],
        ["full_multi-t1-r3", "vanilla-t1-r3", "enhanced_single-t1-r3"],
    ]
    assert stage1.profile_order(["vanilla"], 4) == ["vanilla"]


@pytest.mark.parametrize("reps", [0, -1])
def test_plan_rejects_non_positive_reps(reps):
    with pytest.raises(ValueError, match="reps must be >= 1"):
        stage1.plan_runs([CASE], reps, list(PROFILES), {})


def test_plan_rejects_an_empty_profile_list():
    with pytest.raises(ValueError, match="no profile"):
        stage1.plan_runs([CASE], 1, [], {})


@pytest.mark.parametrize(
    ("kwargs", "kind", "infra_kind"),
    [
        ({"http_status": 429, "error_kind": "http"}, "transient", "provider_unavailable"),
        ({"http_status": 408, "error_kind": "http"}, "transient", "provider_unavailable"),
        ({"http_status": 503, "error_kind": "http"}, "transient", "provider_unavailable"),
        ({"http_status": None, "error_kind": "connection"}, "transient", "provider_unavailable"),
        ({"http_status": None, "error_kind": "timeout"}, "transient", "provider_timeout"),
        ({"http_status": None, "error_kind": "transport"}, "transient", "provider_unavailable"),
        ({"http_status": 400, "error_kind": "http"}, "protocol", "model_protocol_error"),
        ({"http_status": 422, "error_kind": "http"}, "protocol", "model_protocol_error"),
        ({"http_status": 401, "error_kind": "http"}, "fatal", "fatal_http"),
        ({"http_status": 402, "error_kind": "http"}, "fatal", "fatal_http"),
        ({"http_status": 403, "error_kind": "http"}, "fatal", "fatal_http"),
        ({"http_status": 404, "error_kind": "http"}, "fatal", "fatal_http"),
    ],
)
def test_llm_failures_are_typed_into_retried_scored_and_fatal(kwargs, kind, infra_kind):
    failure = stage1.classify_llm_failure(error="LLM_ERROR: x", **kwargs)
    assert (failure.kind, failure.infra_kind, failure.http_status) == (
        kind,
        infra_kind,
        kwargs["http_status"],
    )


def test_run_state_distinguishes_complete_marked_incomplete_and_pending(tmp_path):
    assert stage1.run_state(tmp_path) == "pending"
    (tmp_path / "error.json").write_text("{}")
    assert stage1.run_state(tmp_path) == "pending"
    (tmp_path / "report.json").write_text("{}")
    assert stage1.run_state(tmp_path) == "needs_attention"
    for name in stage1.RUN_FILES:
        (tmp_path / name).write_text("{}")
    assert stage1.run_state(tmp_path) == "complete"
    # A marked run is terminal even though it has no report.
    (tmp_path / "grade.json").write_text(json.dumps({"stage1": {"outcome": "infra_failed"}}))
    assert stage1.run_state(tmp_path) == "infra_failed"


def test_frozen_case_manifest_hash_is_enforced(tmp_path):
    manifest = tmp_path / "cases.json"
    manifest.write_text("{}")
    (tmp_path / "cases.sha256").write_text(f"{sha256_file(manifest)}  cases.json\n")
    assert stage1.verify_case_manifest(manifest) == sha256_file(manifest)
    (tmp_path / "cases.sha256").write_text("0" * 64 + "  cases.json\n")
    with pytest.raises(ValueError, match="does not match"):
        stage1.verify_case_manifest(manifest)


def test_resume_guard_refuses_a_different_commit_prompt_set_or_plan():
    fresh = {
        "git_commit": "a",
        "hard_set_sha256": "h",
        "stage_config_sha256": "s",
        "model": {"model_id": "m"},
        "run_plan": [{"run_id": "x"}],
        "agent_prompts": {"vanilla": {"vanilla_agent": "p"}},
        "dataset": {"case_files": {}},
    }
    stage1._guard_resume(dict(fresh), fresh)
    with pytest.raises(ValueError, match="refusing to resume: manifest git_commit"):
        stage1._guard_resume({**fresh, "git_commit": "b"}, fresh)
    with pytest.raises(ValueError, match="refusing to resume: model_id"):
        stage1._guard_resume({**fresh, "model": {"model_id": "n"}}, fresh)
    with pytest.raises(ValueError, match="refusing to resume: run plan"):
        stage1._guard_resume({**fresh, "run_plan": []}, fresh)
    with pytest.raises(ValueError, match="refusing to resume: manifest agent_prompts"):
        stage1._guard_resume({**fresh, "agent_prompts": {}}, fresh)
    with pytest.raises(ValueError, match="refusing to resume: manifest dataset"):
        stage1._guard_resume({**fresh, "dataset": None}, fresh)


@pytest.mark.asyncio
async def test_dirty_tree_is_refused_unless_allowed(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    monkeypatch.setattr(stage1, "dirty_paths", lambda *args, **kwargs: ["src/x.py", "tests/y.py"])

    with pytest.raises(SystemExit, match="dirty tree.*src/x.py, tests/y.py"):
        await _run(workspace)
    assert harness.calls == []
    assert not workspace.out.exists()

    summary = await _run(workspace, allow_dirty=True)
    assert summary["run_counts"]["complete"] == 6


def test_config_comes_from_env_and_the_stage_budget_wins(monkeypatch):
    monkeypatch.setenv("SVCPATH_TEMPERATURE", "0.3")
    monkeypatch.setenv("SVCPATH_WALL_CLOCK_SECONDS", "90")
    monkeypatch.setenv("SVCPATH_MAX_OUTPUT_TOKENS", "1500")
    from_env = stage1.resolve_config(None, {})
    assert (from_env.temperature, from_env.wall_clock_seconds, from_env.max_output_tokens) == (
        0.3,
        90,
        1500,
    )
    staged = stage1.resolve_config(None, {"budget": {"wall_clock_seconds": 180}})
    assert (staged.wall_clock_seconds, staged.max_output_tokens) == (180, 1500)
    explicit = stage1.resolve_config(RuntimeConfig(), {"budget": {"wall_clock_seconds": 180}})
    assert (explicit.temperature, explicit.wall_clock_seconds) == (0.2, 180)
    assert stage1.llm_client_timeout_seconds() == 120


def test_dirty_paths_lists_changed_files_under_the_guarded_paths():
    dirty = stage1.dirty_paths()
    assert isinstance(dirty, list)
    assert all(not name.startswith(("eval/results", "docs")) for name in dirty)


# ── reachability: required kinds against what a profile can produce ───────────


class _SnapshotLikeBackend(FixtureBackend):
    """The fixture backend, declaring what a Cloud-OpsBench snapshot cannot answer."""

    def unsupported_tools(self):
        return frozenset({"net_dns_lookup", "wl_get_events"})


def _context(backend, required: list[str], key: str = "H6") -> stage1.CaseContext:
    case = {
        "id": key,
        "case_id": f"test/service/{key}",
        "required_evidence": [{"kind": k} for k in required],
    }
    return stage1.CaseContext(
        case=case,
        task=None,
        backend=backend,
        service_ports=[80],
        label=None,
        label_sha256=None,
        metadata_sha256=None,
    )


DNS_CASE = ["connectivity", "dns", "log", "pod_state"]


def test_a_dns_case_is_reachable_for_every_profile_including_vanilla():
    backend = _SnapshotLikeBackend(FIXTURES / "selector_mismatch")
    reach = stage1.reachability({"H6": _context(backend, DNS_CASE)}, list(PROFILES))

    assert reach["status"] == "ok"
    assert reach["threshold"] == 0.95
    assert {p: e["ceiling"] for p, e in reach["profiles"].items()} == {p: 1.0 for p in PROFILES}
    matrix = {entry["profile"]: entry for entry in reach["matrix"]}
    # dns comes from the DNS configuration observation; the NO_TOOL lookup is no producer.
    assert matrix["vanilla"]["producible"]["dns"] == ["net_get_dns_config"]
    assert matrix["enhanced_single"]["producible"]["dns"] == [
        "net_assess_dns",
        "net_get_dns_config",
    ]
    assert matrix["vanilla"]["producible"]["pod_state"] == [
        "svc_list_pods",
        "wl_check_readiness",
        "wl_get_pod",
        "wl_list_pods",
    ]
    assert all(entry["unreachable"] == [] for entry in reach["matrix"])


def test_reachability_catches_the_gap_the_old_dns_config_kind_left_for_vanilla(monkeypatch):
    # Before net_get_dns_config carried DNS evidence, only the professional
    # net_assess_dns could produce it: the raw profile could never close a DNS case.
    monkeypatch.setattr(NetGetDnsConfig, "evidence_kind", EvidenceKind.POD_STATE)
    backend = _SnapshotLikeBackend(FIXTURES / "selector_mismatch")
    contexts = {
        **{
            f"H{index}": _context(backend, ["service_config", "endpoint_state", "log"], f"H{index}")
            for index in (1, 2, 3, 4, 5)
        },
        "H6": _context(backend, DNS_CASE),
    }
    # The Coverage Set shape: five plain cases and three DNS cases.
    reach = stage1.reachability({**contexts, "H7": contexts["H6"], "H8": contexts["H6"]}, list(PROFILES))

    assert reach["status"] == "UNREACHABLE"
    assert reach["unreachable_profiles"] == ["vanilla"]
    vanilla = reach["profiles"]["vanilla"]
    # Each DNS case can still reach 3 of its 4 kinds: (5 + 3 x 0.75) / 8.
    assert vanilla["ceiling"] == 0.906
    assert vanilla["ceiling_exact"] == pytest.approx(0.90625)
    assert vanilla["blocked_cases"] == 3
    assert vanilla["unreachable_required_kinds"] == {
        "H6": ["dns"],
        "H7": ["dns"],
        "H8": ["dns"],
    }
    assert reach["profiles"]["enhanced_single"]["ceiling"] == 1.0
    assert (
        "vanilla {'H6': ['dns'], 'H7': ['dns'], 'H8': ['dns']}"
        in stage1._unreachable_detail(reach)
    )


def test_reachability_still_reports_a_gap_that_only_just_clears_the_floor(monkeypatch):
    # The pilot shape (one DNS case in six): (5 + 0.75) / 6 = 0.958 is above the
    # floor, so the experiment may start, but the blocked case is not hidden.
    monkeypatch.setattr(NetGetDnsConfig, "evidence_kind", EvidenceKind.POD_STATE)
    backend = _SnapshotLikeBackend(FIXTURES / "selector_mismatch")
    contexts = {
        **{
            f"H{index}": _context(backend, ["service_config", "endpoint_state", "log"], f"H{index}")
            for index in (1, 2, 3, 4, 5)
        },
        "H6": _context(backend, DNS_CASE),
    }
    reach = stage1.reachability(contexts, ["vanilla", "enhanced_single"])
    assert reach["status"] == "ok"
    vanilla = reach["profiles"]["vanilla"]
    assert vanilla["ceiling"] == 0.958
    assert (vanilla["blocked_cases"], vanilla["unreachable_required_kinds"]) == (
        1,
        {"H6": ["dns"]},
    )
    assert "vanilla {'H6': ['dns']}" in stage1._unreachable_detail(reach)


def test_reachability_ceiling_is_the_reachable_share_of_required_kinds():
    backend = _SnapshotLikeBackend(FIXTURES / "selector_mismatch")
    plain = ["service_config", "endpoint_state", "log"]

    def cases(*blocked):
        return {
            f"H{index}": _context(
                backend, plain + (["event"] if index in blocked else []), f"H{index}"
            )
            for index in range(1, 9)
        }

    # wl_get_events is a stub on this backend: the event kind can never be
    # collected. One case of eight losing one of four kinds leaves a route above
    # the floor: (7 + 0.75) / 8.
    reach = stage1.reachability(cases(6), ["vanilla"])
    assert reach["profiles"]["vanilla"]["ceiling"] == 0.969
    assert reach["profiles"]["vanilla"]["blocked_cases"] == 1
    assert reach["status"] == "ok"
    assert reach["unreachable_profiles"] == []
    assert reach["matrix"][5]["ceiling"] == 0.75

    # Two such cases do not: (6 + 2 x 0.75) / 8.
    reach = stage1.reachability(cases(6, 7), ["vanilla"])
    assert reach["profiles"]["vanilla"]["ceiling"] == 0.938
    assert reach["status"] == "UNREACHABLE"
    assert reach["unreachable_profiles"] == ["vanilla"]


def test_a_backend_that_declares_nothing_has_no_unsupported_tools():
    assert stage1.unsupported_tools(FixtureBackend(FIXTURES / "selector_mismatch")) == frozenset()
    assert stage1.producible_kinds("vanilla", FixtureBackend(FIXTURES / "selector_mismatch"))[
        "event"
    ] == ["wl_get_events"]


def test_specialist_allowlists_together_cover_the_profile_registry():
    for profile, tool_profile in (
        ("vanilla", "raw"),
        ("enhanced_single", "professional"),
        ("full_multi", "professional"),
    ):
        allowed = set().union(*(spec.allowed_tools for spec in stage1.profile_specs(profile)))
        registry = stage1.build_tool_registry(tool_profile)
        assert allowed <= registry.names()
        # Nothing in the registry is outside every agent's reach.
        assert {
            name
            for name in registry.names()
            if any(name in spec.allowed_tools for spec in stage1.profile_specs(profile))
        } == registry.names()


# ── execution ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_stage1_runs_every_profile_and_writes_v2_artifacts(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    for profile in PROFILES:
        for rep in (1, 2):
            harness.script(profile, rep, lambda name, p=profile: _ok(p, model="served-v3"))
    summary = await _run(workspace)

    assert summary["run_counts"] == {
        "expected": 6,
        "complete": 6,
        "infra_marked": 0,
        "model_protocol_errors": 0,
        "budget_timeouts": 0,
        "errors": 0,
        "needs_attention": 0,
        "pending": 0,
        "resumed": 0,
        "runs_with_retries": 0,
        "infra_failed_attempts": 0,
    }
    # Rep 1 runs V→E→F, rep 2 rotates to E→F→V.
    assert harness.calls == [
        "vanilla-t1-r1",
        "enhanced_single-t1-r1",
        "full_multi-t1-r1",
        "enhanced_single-t1-r2",
        "full_multi-t1-r2",
        "vanilla-t1-r2",
    ]
    assert summary["abort"] is None
    checks = summary["checks"]
    assert checks["runs_checked"] == 6
    for name in (
        "all_profile_flags_match",
        "all_manifests_ok",
        "all_traces_ok",
        "all_handoff_expected",
        "all_grades_ok",
        "all_within_budget",
        "budget_equal_across_profiles",
        "single_served_model",
    ):
        assert checks[name] is True, name
    assert checks["served_models"] == ["served-v3"]

    for profile in PROFILES:
        run_dir = _run_dir(workspace, f"{profile}-t1-r1")
        manifest = _read(run_dir / "manifest.json")
        grade = _read(run_dir / "grade.json")
        assert (run_dir / "observations.jsonl").is_file()
        assert manifest["experiment_membership"] == MEMBERSHIP[profile]
        assert manifest["profile"]["name"] == profile
        assert manifest["profile_flags"]["tool_profile"] == (
            "raw" if profile == "vanilla" else "professional"
        )
        assert manifest["grader_version"] == 2 and manifest["grader_revision"] == "2.2"
        assert manifest["budget_scope"] == "task"
        assert manifest["budget_profile"] == {
            "scope": "task",
            "input_tokens": 200000,
            "output_tokens": 40000,
            "tool_calls": 18,
            "wall_clock_seconds": 90,
        }
        assert 0 < manifest["budget_used"]["tool_calls"] <= 18
        assert manifest["hard_set_sha256"] == sha256_file(workspace.cases)
        assert manifest["hard_set_id"] == "test-set"
        assert manifest["label_sha256"] == sha256_file(
            workspace.dataset / "process-label" / CASE["case_id"] / "milestone.json"
        )
        assert manifest["repeats"] == 2 and manifest["run_count"] == 6
        assert (manifest["rep"], manifest["attempts"]) == (1, 1)
        assert isinstance(manifest["e2e_latency_ms"], int)
        assert manifest["random_seed"] is None
        assert manifest["response_models"] == ["served-v3"]
        assert (manifest["model_id_requested"], manifest["model_id_reported"]) == (
            "scripted-model",
            "served-v3",
        )
        assert grade["grader_version"] == 2 and grade["profile"] == profile
        assert grade["stage1"]["experiment_membership"] == MEMBERSHIP[profile]
        assert grade["stage1"]["outcome"] == "completed"
        assert (
            grade["stage1"]["cost"]["tool_calls_per_task"] == manifest["budget_used"]["tool_calls"]
        )
        assert grade["domain_v2"]["required_evidence_closure"] == 1
        assert grade["domain_v2"]["process_milestone_closure"] == 1
        assert grade["domain_v2"]["diagnosis_success"] == 1
        assert grade["domain_v2"]["team_evidence_coverage"] == 1
        assert grade["domain_v2"]["citation_coverage"] == 1
        # The grade carries the model identity on its own: it is what gets committed.
        assert (grade["stage1"]["model_id_requested"], grade["stage1"]["model_id_reported"]) == (
            "scripted-model",
            "served-v3",
        )
    # Every prompt an agent of the profile reads is hashed into its run manifest.
    vanilla = _read(_run_dir(workspace, "vanilla-t1-r1") / "manifest.json")
    assert set(vanilla["agent_prompts"]) == {"vanilla_agent"}
    multi = _read(_run_dir(workspace, "full_multi-t1-r1") / "manifest.json")
    assert set(multi["agent_prompts"]) == {"service_config", "backend_workload", "dns_network"}

    experiment = _read(workspace.out / "manifest.json")
    assert experiment["status"] == "complete"
    assert experiment["run_count"] == 6
    assert experiment["overrides"] == {}
    assert experiment["experiment_membership"] == MEMBERSHIP
    assert experiment["profile_order"] == [
        {"rep": 1, "order": ["vanilla", "enhanced_single", "full_multi"]},
        {"rep": 2, "order": ["enhanced_single", "full_multi", "vanilla"]},
    ]
    assert experiment["agent_prompts"]["full_multi"] == multi["agent_prompts"]
    assert experiment["model_id_requested"] == "scripted-model"
    assert experiment["model_id_reported"] == "served-v3"
    assert experiment["model_label"] == "served-v3"
    assert summary["experiment"]["model_id_requested"] == "scripted-model"
    assert summary["experiment"]["model_id_reported"] == "served-v3"
    assert summary["experiment"]["model_label"] == "served-v3"
    assert summary["experiment"]["served_models"] == ["served-v3"]
    assert experiment["runtime_config"]["wall_clock_seconds"] == 90
    assert experiment["llm_client_timeout_seconds"] == 120
    assert experiment["infra_call_latency_ms"] == 60_000
    assert len(experiment["run_plan"]) == 6
    assert len(experiment["invocations"]) == 1
    assert (workspace.out / "summary.md").is_file()
    assert summary["retry_cost"]["attempts"] == 0

    for profile in PROFILES:
        assert summary["aggregate"]["profiles"][profile]["runs"] == 2
    assert summary["aggregate"]["stage1b"]["complete"] is True
    assert summary["aggregate"]["infra"]["runs"] == 0
    # Successful runs are not badcases.
    assert BadcaseRegistry(workspace.badcases).load() == []


@pytest.mark.asyncio
async def test_model_output_is_never_retried_and_failures_become_badcases(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    harness.script("vanilla", 1, _invalid)
    summary = await _run(workspace)

    assert summary["run_counts"]["complete"] == 6
    assert summary["run_counts"]["infra_failed_attempts"] == 0
    failed = next(row for row in summary["rows"] if row["run_id"] == "vanilla-t1-r1")
    assert failed["task_success"] == 0
    assert failed["report_status"] == "INSUFFICIENT_EVIDENCE"
    assert (failed["outcome"], failed["attempts"]) == ("agent_error", 1)
    assert len(failed["agent_errors"]) == 1
    assert failed["agent_errors"][0].startswith("MODEL_OUTPUT_INVALID:")
    assert harness.calls.count("vanilla-t1-r1") == 1

    rows = BadcaseRegistry(workspace.badcases).load()
    assert len(rows) == 1
    assert rows[0].profile == "vanilla"
    assert rows[0].case_id == CASE["case_id"]
    assert rows[0].source_run_refs == [str(_run_dir(workspace, "vanilla-t1-r1"))]
    assert summary["badcases"] == [
        {
            "run_id": "vanilla-t1-r1",
            "badcase_id": "BC-001",
            "case_key": "T1",
            "profile": "vanilla",
            "failure_stage": "agent_loop",
        }
    ]


@pytest.mark.asyncio
async def test_transport_error_is_retried_logged_then_the_run_counts(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    limited = _TypedError(LLMHTTPError(429, "rate limited"))
    harness.script("enhanced_single", 2, lambda profile: limited, _ok)
    summary = await _run(workspace)

    assert summary["run_counts"]["complete"] == 6
    assert summary["run_counts"]["runs_with_retries"] == 1
    assert summary["run_counts"]["infra_failed_attempts"] == 1
    assert harness.calls.count("enhanced_single-t1-r2") == 2
    run_dir = _run_dir(workspace, "enhanced_single-t1-r2")
    grade = _read(run_dir / "grade.json")
    assert grade["stage1"]["attempts"] == 2
    assert grade["domain"]["task_success"] == 1
    # The discarded attempt is kept outside the run dir and in the attempt log.
    discarded = workspace.out / "failed_attempts" / "enhanced_single-t1-r2"
    assert (discarded / "attempt-1-trace.jsonl").is_file()
    assert "LLM HTTP 429: rate limited" in _read(discarded / "attempt-1.json")["error"]
    attempts = [
        json.loads(line) for line in (workspace.out / "attempts.jsonl").read_text().splitlines()
    ]
    assert Counter(entry["status"] for entry in attempts) == {"ok": 6, "error": 1}
    [(failed)] = [entry for entry in attempts if entry["status"] == "error"]
    assert (failed["retryable"], failed["failure_kind"], failed["infra_kind"]) == (
        True,
        "transient",
        "provider_unavailable",
    )
    assert (failed["http_status"], failed["kind"]) == (429, "llm_error")
    assert BadcaseRegistry(workspace.badcases).load() == []


@pytest.mark.asyncio
async def test_retry_cost_is_reported_apart_from_the_run_cost(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    down = _FailMidway("LLM HTTP 503: upstream unavailable")
    harness.script("vanilla", 1, lambda profile: down, _ok)
    summary = await _run(workspace)

    assert summary["run_counts"]["complete"] == 6
    retry_cost = summary["retry_cost"]
    assert retry_cost["attempts"] == 1
    # The discarded attempt is the only place its spending shows up.
    discarded = _read(workspace.out / "failed_attempts" / "vanilla-t1-r1" / "attempt-1.json")
    used = discarded["budget_used"]
    assert used["input_tokens"] > 0
    assert retry_cost["tokens"] == used["input_tokens"] + used["output_tokens"]
    assert retry_cost["tool_calls"] == used["tool_calls"] == 1
    assert set(retry_cost["by_profile"]) == {"vanilla"}
    graded = _read(_run_dir(workspace, "vanilla-t1-r1") / "grade.json")["stage1"]
    [(final)] = [
        entry
        for entry in map(json.loads, (workspace.out / "attempts.jsonl").read_text().splitlines())
        if entry["run_id"] == "vanilla-t1-r1" and entry["status"] == "ok"
    ]
    assert graded["cost"]["tokens_per_task"] == (
        final["budget_used"]["input_tokens"] + final["budget_used"]["output_tokens"]
    )
    assert graded["attempts"] == 2


@pytest.mark.asyncio
async def test_persistent_transport_error_is_marked_infra_and_stays_marked(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    harness.script("full_multi", 1, lambda profile: DOWN)

    first = await _run(workspace)
    counts = first["run_counts"]
    assert (counts["complete"], counts["infra_marked"], counts["errors"], counts["pending"]) == (
        5,
        1,
        0,
        0,
    )
    assert counts["infra_failed_attempts"] == 3
    assert harness.calls.count("full_multi-t1-r1") == stage1.MAX_ATTEMPTS == 3
    run_dir = _run_dir(workspace, "full_multi-t1-r1")
    assert stage1.run_state(run_dir) == "infra_failed"
    assert not (run_dir / "report.json").exists()
    grade = _read(run_dir / "grade.json")
    assert grade["stage1"]["outcome"] == "infra_failed"
    assert grade["stage1"]["infra_kind"] == "provider_unavailable"
    assert grade["domain"]["task_success"] is None  # nothing was measured
    assert grade["domain_v2"]["required_evidence_closure"] is None
    assert grade["domain_v2"]["diagnosis_success"] is None
    assert grade["domain_v2"]["team_evidence_coverage"] is None
    assert grade["stage1"]["attempts"] == 3
    assert _read(run_dir / "error.json")["attempts"][0]["kind"] == "llm_error"
    assert first["infra_runs"] == [
        {
            "run_id": "full_multi-t1-r1",
            "case_key": "T1",
            "case_id": CASE["case_id"],
            "profile": "full_multi",
            "rep": 1,
            "infra_kind": "provider_unavailable",
            "http_status": 503,
            "error": "LLM_ERROR: RuntimeError: LLM HTTP 503: upstream unavailable",
            "attempts": 3,
        }
    ]
    # Not a model badcase: there is nothing to triage.
    assert BadcaseRegistry(workspace.badcases).load() == []
    # The experiment is complete with the INFRA run listed, never silently dropped.
    aggregate = first["aggregate"]
    assert aggregate["profiles"]["full_multi"]["runs"] == 1
    assert aggregate["profiles"]["full_multi"]["infra_runs"] == 1
    assert aggregate["stage1b"]["complete"] is True
    assert aggregate["infra"]["run_ids"] == ["full_multi-t1-r1"]
    # Sensitivity: the marked run counts as a failure (one graded success, one zero).
    assert (
        aggregate["sensitivity"]["infra_as_failure"]["values"]["diagnosis_success"]["full_multi"]
        == 0.5
    )
    assert _read(workspace.out / "manifest.json")["status"] == "complete"

    # A plain resume keeps the marked record; nothing is paid for again.
    harness.sequences.pop(("full_multi", 1))
    started = _read(workspace.out / "manifest.json")["started_at"]
    second = await _run(workspace)
    assert (second["run_counts"]["resumed"], second["run_counts"]["infra_marked"]) == (6, 1)
    assert harness.calls.count("full_multi-t1-r1") == 3
    assert len(_read(workspace.out / "manifest.json")["invocations"]) == 2

    # --retry-infra is the explicit override: the old record is kept aside.
    third = await _run(workspace, retry_infra=True)
    assert (third["run_counts"]["complete"], third["run_counts"]["infra_marked"]) == (6, 0)
    assert harness.calls.count("full_multi-t1-r1") == 4
    superseded = list((workspace.out / "superseded").iterdir())
    assert len(superseded) == 1
    assert _read(superseded[0] / "grade.json")["stage1"]["outcome"] == "infra_failed"
    experiment = _read(workspace.out / "manifest.json")
    assert experiment["status"] == "complete"
    assert experiment["started_at"] == started
    assert len(experiment["invocations"]) == 3


@pytest.mark.asyncio
async def test_hung_call_is_rerun_once_then_marked_infra_and_the_breaker_stops(
    workspace, monkeypatch
):
    """D-rule: a wall-clock stop behind one slow call is INFRA, re-run once."""
    harness = Harness(monkeypatch)
    monkeypatch.setattr(stage1, "INFRA_CALL_LATENCY_MS", 0)  # every call counts as slow
    no_clock = replace(RuntimeConfig(), wall_clock_seconds=0)

    summary = await _run(workspace, config=no_clock)

    assert harness.calls == [
        "vanilla-t1-r1",
        "vanilla-t1-r1",
        "enhanced_single-t1-r1",
        "enhanced_single-t1-r1",
        "full_multi-t1-r1",
        "full_multi-t1-r1",
    ]
    counts = summary["run_counts"]
    assert (counts["complete"], counts["infra_marked"], counts["pending"]) == (0, 3, 3)
    assert {run["infra_kind"] for run in summary["infra_runs"]} == {"provider_timeout"}
    assert all(run["attempts"] == 2 for run in summary["infra_runs"])
    assert summary["abort"] == {
        "reason": "3 consecutive runs infra_failed",
        "state": "infra_failed",
        "error": "INFRA_TIMEOUT: wall clock stopped behind one call of 0 ms",
        "run_id": "full_multi-t1-r1",
        "pending": 3,
        "limits": stage1.BREAKER_LIMITS,
    }
    assert _read(workspace.out / "manifest.json")["status"] == "aborted"
    assert summary["aggregate"]["stage1b"]["triggered"] is None  # incomplete


@pytest.mark.asyncio
async def test_wall_clock_stop_at_normal_speed_is_a_scored_budget_failure(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    no_clock = replace(RuntimeConfig(), wall_clock_seconds=0)

    summary = await _run(workspace, config=no_clock)

    assert len(harness.calls) == 6  # never retried
    assert summary["abort"] is None
    assert summary["run_counts"]["complete"] == 6
    assert summary["run_counts"]["infra_marked"] == 0
    assert summary["run_counts"]["budget_timeouts"] == 6
    assert {row["outcome"] for row in summary["rows"]} == {"budget_timeout"}
    for profile in PROFILES:
        grade = _read(_run_dir(workspace, f"{profile}-t1-r1") / "grade.json")
        assert grade["stage1"]["outcome"] == "budget_timeout"
        assert "WALL_CLOCK_EXHAUSTED" in grade["stage1"]["agent_errors"]
    assert summary["aggregate"]["infra"]["runs"] == 0


@pytest.mark.asyncio
async def test_http_400_is_a_scored_run_outcome_and_two_in_a_row_abort(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    bad = _TypedError(LLMHTTPError(400, 'invalid "tool_calls[0].id"'))
    harness.script("vanilla", 1, lambda profile: bad)
    harness.script("enhanced_single", 1, lambda profile: bad)

    summary = await _run(workspace)

    assert harness.calls.count("vanilla-t1-r1") == 1  # never retried
    assert harness.calls.count("enhanced_single-t1-r1") == 1
    assert summary["abort"] == {
        "reason": "2 consecutive runs model_protocol_error",
        "state": "model_protocol_error",
        "error": 'LLM_ERROR: LLMHTTPError: LLM HTTP 400: invalid "tool_calls[0].id"',
        "run_id": "enhanced_single-t1-r1",
        "pending": 4,
        "limits": stage1.BREAKER_LIMITS,
    }
    counts = summary["run_counts"]
    assert (counts["complete"], counts["model_protocol_errors"], counts["pending"]) == (0, 2, 4)
    grade = _read(_run_dir(workspace, "vanilla-t1-r1") / "grade.json")
    assert grade["stage1"]["outcome"] == "model_protocol_error"
    assert grade["domain"]["task_success"] == 0
    assert grade["domain"]["root_cause_correct"] == 0
    assert grade["domain_v2"]["required_evidence_closure"] == 0
    # A scored outcome: zero on the primary metrics too, not a silent gap.
    assert grade["domain_v2"]["diagnosis_success"] == 0
    assert grade["domain_v2"]["team_evidence_coverage"] == 0
    assert grade["domain_v2"]["citation_coverage"] is None
    assert grade["runtime_v2"]["evidence_efficiency"] is None
    assert grade["stage1"]["http_status"] == 400
    assert 'invalid "tool_calls[0].id"' in grade["stage1"]["error"]
    assert stage1.run_state(_run_dir(workspace, "vanilla-t1-r1")) == "model_protocol_error"
    # Scored in the primary metrics as a failure, not hidden in a side block.
    assert summary["aggregate"]["profiles"]["vanilla"]["metrics"]["task_success"]["mean"] == 0.0
    assert (
        summary["aggregate"]["profiles"]["vanilla"]["metrics"]["diagnosis_success"]["mean"] == 0.0
    )
    assert "sensitivity" not in summary["aggregate"]
    assert [row["badcase_id"] for row in summary["badcases"]] == ["BC-001", "BC-002"]


@pytest.mark.asyncio
async def test_isolated_http_400_does_not_abort(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    harness.script("vanilla", 2, lambda profile: _HttpError("LLM HTTP 400: bad request"))

    summary = await _run(workspace)
    assert summary["abort"] is None
    assert summary["run_counts"]["model_protocol_errors"] == 1
    assert summary["run_counts"]["complete"] == 5


@pytest.mark.asyncio
async def test_fatal_http_error_aborts_the_experiment_at_once(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    harness.script("vanilla", 1, lambda profile: _TypedError(LLMHTTPError(401, "unauthorized")))

    summary = await _run(workspace)

    assert harness.calls == ["vanilla-t1-r1"]
    assert summary["abort"]["reason"] == "fatal failure"
    assert summary["abort"]["run_id"] == "vanilla-t1-r1"
    counts = summary["run_counts"]
    assert (counts["complete"], counts["errors"], counts["pending"]) == (0, 1, 5)
    assert summary["errors"][0]["kind"] == "llm_error"
    assert not (_run_dir(workspace, "vanilla-t1-r1") / "grade.json").exists()
    assert stage1.run_state(_run_dir(workspace, "vanilla-t1-r1")) == "pending"
    assert _read(workspace.out / "manifest.json")["status"] == "aborted"
    assert summary["aggregate"]["stage1b"]["triggered"] is None


@pytest.mark.asyncio
async def test_client_timeout_is_an_infra_failure_not_a_model_result(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    harness.script(
        "vanilla",
        1,
        lambda profile: _TypedError(LLMTimeoutError("LLM_TIMEOUT: ReadTimeout after 120s")),
    )

    summary = await _run(workspace)
    assert harness.calls.count("vanilla-t1-r1") == 2  # re-run once, then marked
    assert summary["run_counts"]["infra_marked"] == 1
    assert summary["infra_runs"][0]["infra_kind"] == "provider_timeout"


@pytest.mark.asyncio
async def test_harness_exception_ends_only_that_run(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    original = harness._run_profile

    async def exploding(profile_name, **kwargs):
        if profile_name == "enhanced_single":
            raise KeyError("tool_cache")
        return await original(profile_name, **kwargs)

    monkeypatch.setattr(stage1, "run_profile", exploding)
    summary = await _run(workspace)

    assert summary["abort"] is None
    assert summary["run_counts"]["complete"] == 4
    assert summary["run_counts"]["errors"] == 2
    assert {row["kind"] for row in summary["errors"]} == {"harness_exception"}
    assert summary["run_counts"]["infra_failed_attempts"] == 0
    assert "HARNESS_ERROR: KeyError" in summary["errors"][0]["error"]


@pytest.mark.asyncio
async def test_three_consecutive_harness_errors_abort(workspace, monkeypatch):
    Harness(monkeypatch)

    attempted = []

    async def exploding(profile_name, *, run_id, **kwargs):
        attempted.append(run_id)
        raise KeyError("tool_cache")

    monkeypatch.setattr(stage1, "run_profile", exploding)
    summary = await _run(workspace)

    assert attempted == ["vanilla-t1-r1", "enhanced_single-t1-r1", "full_multi-t1-r1"]
    assert summary["abort"]["reason"] == "3 consecutive runs harness_error"
    assert summary["run_counts"]["pending"] == 3


@pytest.mark.asyncio
async def test_grader_failure_keeps_the_model_output_for_offline_regrading(workspace, monkeypatch):
    Harness(monkeypatch)
    original = stage1.grade_run_v2

    def broken(run, case, **kwargs):
        if run.report.provenance.run_id == "vanilla-t1-r1":
            raise TypeError("label is malformed")
        return original(run, case, **kwargs)

    monkeypatch.setattr(stage1, "grade_run_v2", broken)
    summary = await _run(workspace)

    assert summary["abort"] is None
    assert summary["run_counts"]["complete"] == 5
    assert {row["kind"] for row in summary["errors"]} == {"grade_exception"}
    run_dir = _run_dir(workspace, "vanilla-t1-r1")
    assert (run_dir / "report.json").is_file()
    assert (run_dir / "trace.jsonl").is_file()
    assert (run_dir / "observations.jsonl").is_file()
    assert not (run_dir / "grade.json").exists()
    assert _read(workspace.out / "manifest.json")["status"] == "incomplete"
    # A resume flags the run instead of paying for the model again.
    again = await _run(workspace)
    assert (again["run_counts"]["needs_attention"], again["run_counts"]["pending"]) == (1, 0)
    assert again["run_counts"]["resumed"] == 5


@pytest.mark.asyncio
async def test_resume_refuses_to_mix_commits(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    await _run(workspace)
    monkeypatch.setattr(stage1, "_git_commit", lambda: "othercommit")

    with pytest.raises(ValueError, match="refusing to resume: manifest git_commit"):
        await _run(workspace)
    assert len(harness.calls) == 6


@pytest.mark.asyncio
async def test_resume_refuses_a_stored_run_from_another_experiment(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    await _run(workspace)
    run_dir = _run_dir(workspace, "vanilla-t1-r2")
    tampered = _read(run_dir / "manifest.json")
    tampered["hard_set_sha256"] = "0" * 64
    (run_dir / "manifest.json").write_text(json.dumps(tampered))

    with pytest.raises(ValueError, match=r"refusing to resume: run vanilla-t1-r2 hard_set_sha256"):
        await _run(workspace)
    assert len(harness.calls) == 6


@pytest.mark.asyncio
async def test_resume_refuses_a_run_written_with_another_prompt(workspace, monkeypatch):
    Harness(monkeypatch)
    await _run(workspace)
    run_dir = _run_dir(workspace, "enhanced_single-t1-r1")
    tampered = _read(run_dir / "manifest.json")
    tampered["agent_prompts"]["single_agent"] = "f" * 64
    (run_dir / "manifest.json").write_text(json.dumps(tampered))

    with pytest.raises(
        ValueError, match="refusing to resume: run enhanced_single-t1-r1 agent_prompts"
    ):
        await _run(workspace)


@pytest.mark.asyncio
async def test_incomplete_artifacts_are_flagged_and_captured_once_not_rerun(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    stale = _run_dir(workspace, "full_multi-t1-r2")
    stale.mkdir(parents=True)
    (stale / "report.json").write_text("{}")

    first = await _run(workspace)
    assert first["run_counts"]["complete"] == 5
    assert first["run_counts"]["needs_attention"] == 1
    assert first["needs_attention"] == ["full_multi-t1-r2"]
    assert "full_multi-t1-r2" not in harness.calls
    rows = BadcaseRegistry(workspace.badcases).load()
    assert [row.failure_stage for row in rows] == ["runner_crash"]

    # Resuming flags it again without counting the same run twice.
    second = await _run(workspace)
    assert second["run_counts"]["needs_attention"] == 1
    assert second["badcases"] == []
    rows = BadcaseRegistry(workspace.badcases).load()
    assert [(row.failure_stage, row.occurrence_count) for row in rows] == [("runner_crash", 1)]


@pytest.mark.asyncio
async def test_overrides_are_recorded_and_skip_the_unique_run_check(workspace, monkeypatch):
    Harness(monkeypatch)
    summary = await _run(workspace, case_keys=["T1"], reps=1, profiles=["full_multi"])

    assert summary["run_counts"]["complete"] == 1
    assert summary["experiment"]["overrides"] == {
        "case_keys": ["T1"],
        "reps": 1,
        "profiles": ["full_multi"],
    }
    assert summary["aggregate"]["profiles"]["full_multi"]["runs"] == 1
    # A restricted run never reads as a Stage 1 result.
    summary_md = (workspace.out / "summary.md").read_text()
    assert summary_md.startswith("# Stage 1 runner — restricted run, not Stage 1")
    assert "**Verdict:" not in summary_md


@pytest.mark.asyncio
async def test_unique_run_mismatch_without_overrides_is_refused(workspace, monkeypatch):
    Harness(monkeypatch)
    workspace.stage.write_text(json.dumps({**STAGE, "unique_runs": 9}))
    with pytest.raises(ValueError, match="declares 9 unique runs"):
        await _run(workspace)


@pytest.mark.asyncio
async def test_plan_only_verifies_data_and_never_calls_the_model(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    monkeypatch.setattr(stage1, "dirty_paths", lambda *args, **kwargs: ["src/x.py"])
    result = await stage1.run_stage1(
        dataset_root=workspace.dataset,
        case_manifest_path=workspace.cases,
        stage_config_path=workspace.stage,
        out_dir=workspace.out,
        plan_only=True,
        log=lambda _message: None,
    )

    assert result["preflight"]["ok"] is True
    assert len(result["plan"]) == 6
    assert harness.calls == []
    assert not workspace.out.exists()


@pytest.mark.asyncio
async def test_preflight_blocks_on_a_tampered_label(workspace, monkeypatch):
    Harness(monkeypatch)
    frozen = {**CASE, "label_sha256": "0" * 64}
    workspace.cases.write_text(
        json.dumps(
            {
                "version": "test-set",
                "frozen": True,
                "dataset": {"root": str(workspace.dataset)},
                "cases": [frozen],
            }
        )
    )
    (workspace.cases.parent / "cases.sha256").write_text(
        f"{sha256_file(workspace.cases)}  cases.json\n"
    )

    with pytest.raises(ValueError, match="hash differs from the frozen case manifest"):
        await _run(workspace)


@pytest.mark.asyncio
async def test_artifact_check_notices_a_tampered_manifest(workspace, monkeypatch):
    Harness(monkeypatch)
    await _run(workspace)
    run_dir = _run_dir(workspace, "vanilla-t1-r1")

    assert stage1.check_run_artifacts(run_dir, "vanilla")["manifest_ok"] is True
    manifest = _read(run_dir / "manifest.json")
    manifest["budget_scope"] = "agent"
    (run_dir / "manifest.json").write_text(json.dumps(manifest))
    assert stage1.check_run_artifacts(run_dir, "vanilla")["manifest_ok"] is False


# ── badcase staging and export ────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_badcases_stage_next_to_the_results_by_default(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    harness.script("vanilla", 1, _invalid)
    summary = await _run(workspace, badcase_root=None)
    assert summary["badcase_root"] == str(workspace.out / "badcases_incoming")
    staged = BadcaseRegistry(workspace.out / "badcases_incoming").load()
    assert [row.badcase_id for row in staged] == ["BC-001"]
    assert not workspace.badcases.exists()

    # An empty --badcase-root disables staging altogether.
    other = SimpleNamespace(**{**vars(workspace), "out": workspace.out.with_name("out2")})
    disabled = await _run(other, badcase_root=False)
    assert disabled["badcase_root"] is None
    assert disabled["badcases"] == []
    assert not (other.out / "badcases_incoming").exists()


@pytest.mark.asyncio
async def test_export_committable_copies_only_summaries_manifests_and_grades(
    workspace, monkeypatch, tmp_path
):
    harness = Harness(monkeypatch)
    harness.script("vanilla", 1, _invalid)
    await _run(workspace, export_committable_to=tmp_path / "export")

    exported = sorted(
        str(path.relative_to(tmp_path / "export"))
        for path in (tmp_path / "export").rglob("*")
        if path.is_file()
    )
    assert exported == sorted(
        [
            "summary.json",
            "summary.md",
            "manifest.json",
            "attempts.jsonl",
            *[f"runs/{profile}-t1-r{rep}/grade.json" for profile in PROFILES for rep in (1, 2)],
        ]
    )
    assert (
        _read(tmp_path / "export" / "runs" / "vanilla-t1-r1" / "grade.json")["stage1"]["outcome"]
        == "agent_error"
    )


# ── breaker unit ──────────────────────────────────────────────────────────────


def test_breaker_counts_consecutive_failures_per_cause_and_resets_on_a_graded_run():
    breaker = stage1.CircuitBreaker()
    assert breaker.note("infra_failed") is None
    assert breaker.note("model_protocol_error") is None
    assert breaker.note("graded") is None
    assert breaker.note("model_protocol_error") is None
    assert breaker.note("model_protocol_error") == "2 consecutive runs model_protocol_error"
    assert breaker.note("fatal") == "fatal failure"
    assert stage1.CircuitBreaker().note("unknown-state") is None


@pytest.mark.asyncio
async def test_stop_after_starts_at_most_n_runs_and_leaves_the_plan_resumable(
    workspace, monkeypatch
):
    """A checkpoint: the pre-registered plan is kept, only the start is deferred."""
    harness = Harness(monkeypatch)
    first = await _run(workspace, stop_after=4)

    # Plan order is case -> rep -> profile, so these are the first four entries.
    assert harness.calls == [
        "vanilla-t1-r1",
        "enhanced_single-t1-r1",
        "full_multi-t1-r1",
        "enhanced_single-t1-r2",
    ]
    assert (first["run_counts"]["complete"], first["run_counts"]["pending"]) == (4, 2)
    assert first["abort"] is None
    assert first["stopped_after"] == {"limit": 4, "started": 4, "remaining": 2}
    assert first["aggregate"]["stage1b"]["complete"] is False
    assert first["aggregate"]["stage1b"]["triggered"] is None
    experiment = _read(workspace.out / "manifest.json")
    assert experiment["status"] == "incomplete"
    assert experiment["overrides"] == {}  # the same pre-registered plan
    assert len(experiment["run_plan"]) == 6
    assert experiment["invocations"][-1]["stop_after"] == 4
    text = (workspace.out / "summary.md").read_text()
    assert (
        "**Stopped on request** after 4 new run(s) (`--stop-after 4`); 2 planned run(s) not "
        "started. Incomplete: the gate is not decided and nothing here is a result." in text
    )
    assert "**Verdict: not decided (incomplete data)**" in text

    # A plain invocation resumes; the four finished runs are not paid for again.
    second = await _run(workspace)
    assert sorted(harness.calls) == sorted(
        [
            "vanilla-t1-r1",
            "enhanced_single-t1-r1",
            "full_multi-t1-r1",
            "enhanced_single-t1-r2",
            "full_multi-t1-r2",
            "vanilla-t1-r2",
        ]
    )
    assert (second["run_counts"]["complete"], second["run_counts"]["resumed"]) == (6, 4)
    assert second["run_counts"]["pending"] == 0
    assert second["stopped_after"] is None
    assert second["aggregate"]["stage1b"]["complete"] is True
    assert _read(workspace.out / "manifest.json")["status"] == "complete"


@pytest.mark.asyncio
async def test_stop_after_larger_than_the_plan_is_not_a_stop(workspace, monkeypatch):
    Harness(monkeypatch)
    summary = await _run(workspace, stop_after=10)
    assert summary["run_counts"]["complete"] == 6
    assert summary["stopped_after"] is None
    with pytest.raises(ValueError, match="stop_after must be >= 1"):
        await _run(workspace, stop_after=0, out_dir=workspace.out.parent / "elsewhere")


@pytest.mark.asyncio
async def test_grade_json_alone_is_enough_to_aggregate(workspace, monkeypatch):
    """Only grades are committed next to the summary: each must stand on its own."""
    Harness(monkeypatch)
    summary = await _run(workspace)
    grades = [_read(path) for path in sorted((workspace.out / "runs").glob("*/grade.json"))]
    assert len(grades) == 6
    assert aggregate_stage1(grades, expected_runs_per_profile=2) == summary["aggregate"]
    for grade in grades:
        assert grade["report_status"] in ("CONFIRMED", "PROBABLE")
        assert grade["grader_revision"] == "2.2"
        assert grade["runtime"]["unauthorized"]["executed"] == 0
        assert grade["domain"]["forbidden_conclusion"] == 0
        assert grade["metric_details"]["required_kinds_coverage"]["team_covered_kinds"] == [
            "service_config"
        ]
        assert (grade["stage1"]["model_id_requested"], grade["stage1"]["model_id_reported"]) == (
            "scripted-model",
            None,
        )


def test_stage_config_and_code_agree_on_the_gate():
    stage_config = stage1.load_stage_config()
    gate = stage_config["stage1b_gate"]
    thresholds = {
        name: gate[name]
        for name in (
            "diagnosis_success_min",
            "team_evidence_coverage_min",
            "team_evidence_coverage_spread_max",
        )
    }
    assert thresholds == STAGE1B_THRESHOLDS
    assert set(gate["not_conditions"]) == {
        "citation_coverage",
        "evidence_efficiency",
        "process_milestone_closure",
    }
    assert decide_stage1b({}, thresholds=thresholds)["thresholds"] == STAGE1B_THRESHOLDS
    primary = stage_config["primary_comparison"]
    assert (primary["baseline"], primary["treatment"], primary["floor"]) == (
        "enhanced_single",
        "full_multi",
        "vanilla",
    )


@pytest.mark.asyncio
async def test_stage1_refuses_to_run_a_design_whose_required_kinds_no_tool_can_produce(
    workspace, monkeypatch
):
    harness = Harness(monkeypatch)
    monkeypatch.setattr(
        stage1,
        "build_backend",
        lambda root, case_id: _SnapshotLikeBackend(FIXTURES / "selector_mismatch"),
    )
    unreachable_case = {**CASE, "required_evidence": [{"kind": "event"}]}
    workspace.cases.write_text(
        json.dumps(
            {
                "version": "test-set",
                "frozen": True,
                "dataset": {"repo": "test", "commit": "test", "root": str(workspace.dataset)},
                "cases": [unreachable_case],
            }
        )
    )
    (workspace.cases.parent / "cases.sha256").write_text(
        f"{sha256_file(workspace.cases)}  cases.json\n"
    )

    # Plan-only reports it; a real run does not start.
    planned = await stage1.run_stage1(
        dataset_root=workspace.dataset,
        case_manifest_path=workspace.cases,
        stage_config_path=workspace.stage,
        out_dir=workspace.out,
        plan_only=True,
        log=lambda _message: None,
    )
    assert planned["reachability"]["status"] == "UNREACHABLE"
    assert planned["reachability"]["unreachable_profiles"] == sorted(PROFILES)

    with pytest.raises(
        SystemExit,
        match=r"UNREACHABLE.*\['enhanced_single', 'full_multi', 'vanilla'\].*\{'T1': \['event'\]\}",
    ):
        await _run(workspace)
    assert harness.calls == []
    assert not workspace.out.exists()


def test_tool_registry_hash_covers_the_evidence_kinds_grading_depends_on(monkeypatch):
    before = stage1.tool_registry_hash("professional")
    monkeypatch.setattr(NetGetDnsConfig, "evidence_kind", EvidenceKind.POD_STATE)
    after = stage1.tool_registry_hash("professional")
    assert before != after
    assert stage1.tool_registry_hash("raw") != stage1.tool_registry_hash("professional")
