"""Stage 1 runner: plan, manifests, resume, retries and badcase capture.

The model is replaced by ScriptedLLM and the backend by the packaged
``selector_mismatch`` fixture, so the runner's orchestration is exercised without
network access or Cloud-OpsBench snapshots.
"""

import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

import svc_pathfinder
from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.eval import runner as eval_runner
from svc_pathfinder.eval import stage1
from svc_pathfinder.eval.badcase import BadcaseRegistry
from svc_pathfinder.eval.manifest import sha256_file
from svc_pathfinder.runtime.loop import LLMResponse, LLMToolCall, ScriptedLLM
from svc_pathfinder.tools.backends.fixture import FixtureBackend

FIXTURES = Path(svc_pathfinder.__file__).parent / "fixtures" / "dev"
PROFILES = ("vanilla", "enhanced_single", "full_multi")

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


def _finding(agent):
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
        )
    )


def _no_findings():
    return LLMResponse(
        content=json.dumps(
            {"status": "SUCCESS", "findings": [], "open_questions": [], "contradictions": []}
        )
    )


def _ok(profile):
    """One evidence-collecting call, then a finding; multi adds an idle specialist."""
    if profile == "full_multi":
        return ScriptedLLM([_tool_step(), _finding("service_config"), _no_findings()])
    agent = "vanilla_agent" if profile == "vanilla" else "single_agent"
    return ScriptedLLM([_tool_step(), _finding(agent)])


def _invalid(profile):
    """Two invalid final answers per agent exhaust the single repair attempt."""
    return ScriptedLLM([LLMResponse(content="not json")] * (6 if profile == "full_multi" else 2))


class _HttpError:
    def __init__(self, message: str) -> None:
        self.message = message

    async def complete(self, messages, tools, tool_choice):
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
        monkeypatch.setattr(stage1, "run_profile", self._run_profile)

    def script(self, profile: str, rep: int, *factories) -> None:
        self.sequences[(profile, rep)] = list(factories)

    def _llm(self, profile: str, rep: int):
        sequence = self.sequences.get((profile, rep))
        if not sequence:
            return _ok(profile)
        factory = sequence.pop(0) if len(sequence) > 1 else sequence[0]
        return factory(profile)

    async def _run_profile(self, profile_name, *, task, backend, client, config, run_id, supporting_kinds=None):
        rep = int(run_id.rsplit("-r", 1)[1])
        self.calls.append(run_id)
        return await eval_runner.run_profile(
            profile_name,
            task=task,
            backend=backend,
            client=self._llm(profile_name, rep),
            config=config,
            run_id=run_id,
            supporting_kinds=supporting_kinds,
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


async def _run(ws, *, retry_delays=(0, 0), **kwargs):
    return await stage1.run_stage1(
        dataset_root=ws.dataset,
        case_manifest_path=ws.cases,
        stage_config_path=ws.stage,
        out_dir=ws.out,
        model_id="scripted-model",
        base_url="http://unused",
        api_key="unused-key",
        config=RuntimeConfig(),
        badcase_root=ws.badcases,
        retry_delays=retry_delays,
        log=lambda _message: None,
        **kwargs,
    )


def _read(path: Path):
    return json.loads(path.read_text())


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
    assert membership == {"vanilla": ["0"], "enhanced_single": ["A"], "full_multi": ["0", "A"]}
    assert stage1.experiments_from_config(stage_config) == {
        "0": ("vanilla", "full_multi"),
        "A": ("enhanced_single", "full_multi"),
    }
    # The three arms of one case/rep run back to back.
    assert [item.run_id for item in plan[:3]] == [
        "vanilla-h1-r1",
        "enhanced_single-h1-r1",
        "full_multi-h1-r1",
    ]
    assert [item.rep for item in plan[:6]] == [1, 1, 1, 2, 2, 2]


def test_plan_rejects_non_positive_reps():
    with pytest.raises(ValueError, match="reps must be >= 1"):
        stage1.plan_runs([CASE], 0, list(PROFILES), {})


@pytest.mark.parametrize(
    ("error", "retryable"),
    [
        ("LLM_ERROR: RuntimeError: LLM HTTP 429: rate limited", True),
        ("LLM_ERROR: RuntimeError: LLM HTTP 503: upstream", True),
        ("LLM_ERROR: ReadTimeout: timed out", True),
        ("LLM_ERROR: RuntimeError: LLM HTTP 401: unauthorized", False),
        ("LLM_ERROR: RuntimeError: LLM HTTP 400: bad request", False),
    ],
)
def test_only_transport_class_errors_are_retryable(error, retryable):
    assert stage1.llm_error_retryable(error) is retryable


def test_run_state_distinguishes_complete_incomplete_and_pending(tmp_path):
    assert stage1.run_state(tmp_path) == "pending"
    (tmp_path / "error.json").write_text("{}")
    assert stage1.run_state(tmp_path) == "pending"
    (tmp_path / "report.json").write_text("{}")
    assert stage1.run_state(tmp_path) == "needs_attention"
    for name in stage1.RUN_FILES:
        (tmp_path / name).write_text("{}")
    assert stage1.run_state(tmp_path) == "complete"


def test_frozen_case_manifest_hash_is_enforced(tmp_path):
    manifest = tmp_path / "cases.json"
    manifest.write_text("{}")
    (tmp_path / "cases.sha256").write_text(f"{sha256_file(manifest)}  cases.json\n")
    assert stage1.verify_case_manifest(manifest) == sha256_file(manifest)
    (tmp_path / "cases.sha256").write_text("0" * 64 + "  cases.json\n")
    with pytest.raises(ValueError, match="does not match"):
        stage1.verify_case_manifest(manifest)


def test_resume_guard_refuses_a_different_commit_or_plan():
    fresh = {"git_commit": "a", "hard_set_sha256": "h", "stage_config_sha256": "s", "model": {"model_id": "m"}, "run_plan": [{"run_id": "x"}]}
    stage1._guard_resume(dict(fresh), fresh)
    with pytest.raises(ValueError, match="refusing to resume: manifest git_commit"):
        stage1._guard_resume({**fresh, "git_commit": "b"}, fresh)
    with pytest.raises(ValueError, match="refusing to resume: model_id"):
        stage1._guard_resume({**fresh, "model": {"model_id": "n"}}, fresh)
    with pytest.raises(ValueError, match="refusing to resume: run plan"):
        stage1._guard_resume({**fresh, "run_plan": []}, fresh)


# ── execution ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_stage1_runs_every_profile_and_writes_v2_artifacts(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    summary = await _run(workspace)

    assert summary["run_counts"] == {
        "expected": 6,
        "complete": 6,
        "errors": 0,
        "needs_attention": 0,
        "pending": 0,
        "resumed": 0,
        "runs_with_retries": 0,
        "infra_failed_attempts": 0,
    }
    assert sorted(harness.calls) == sorted(
        f"{profile}-t1-r{rep}" for profile in PROFILES for rep in (1, 2)
    )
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
    ):
        assert checks[name] is True, name

    membership = {"vanilla": ["0"], "enhanced_single": ["A"], "full_multi": ["0", "A"]}
    for profile in PROFILES:
        run_dir = workspace.out / "runs" / f"{profile}-t1-r1"
        manifest = _read(run_dir / "manifest.json")
        grade = _read(run_dir / "grade.json")
        assert (run_dir / "observations.jsonl").is_file()
        assert manifest["experiment_membership"] == membership[profile]
        assert manifest["profile"]["name"] == profile
        assert manifest["profile_flags"]["tool_profile"] == (
            "raw" if profile == "vanilla" else "professional"
        )
        assert manifest["grader_version"] == 2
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
        assert grade["grader_version"] == 2 and grade["profile"] == profile
        assert grade["stage1"]["experiment_membership"] == membership[profile]
        assert grade["stage1"]["cost"]["tool_calls_per_task"] == manifest["budget_used"]["tool_calls"]
        assert grade["domain_v2"]["required_evidence_closure"] == 1
        assert grade["domain_v2"]["process_milestone_closure"] == 1
    # Only the agent actually used is hashed beyond the three specialist prompts.
    vanilla = _read(workspace.out / "runs" / "vanilla-t1-r1" / "manifest.json")
    assert set(vanilla["agent_prompts"]) == {"vanilla_agent"}
    multi = _read(workspace.out / "runs" / "full_multi-t1-r1" / "manifest.json")
    assert multi["agent_prompts"] == {}

    experiment = _read(workspace.out / "manifest.json")
    assert experiment["status"] == "complete"
    assert experiment["run_count"] == 6
    assert experiment["overrides"] == {}
    assert experiment["experiment_membership"] == membership
    assert len(experiment["run_plan"]) == 6
    assert len(experiment["invocations"]) == 1
    assert (workspace.out / "summary.md").is_file()

    for profile in PROFILES:
        assert summary["aggregate"]["profiles"][profile]["runs"] == 2
    assert summary["aggregate"]["stage1b"]["complete"] is True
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
    assert failed["attempts"] == 1
    assert len(failed["agent_errors"]) == 1
    assert failed["agent_errors"][0].startswith("MODEL_OUTPUT_INVALID:")
    assert harness.calls.count("vanilla-t1-r1") == 1

    rows = BadcaseRegistry(workspace.badcases).load()
    assert len(rows) == 1
    assert rows[0].profile == "vanilla"
    assert rows[0].case_id == CASE["case_id"]
    assert rows[0].source_run_refs == [str(workspace.out / "runs" / "vanilla-t1-r1")]


@pytest.mark.asyncio
async def test_transport_error_is_retried_once_logged_then_the_run_counts(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    harness.script("enhanced_single", 2, lambda profile: _HttpError("LLM HTTP 429: rate limited"), _ok)
    summary = await _run(workspace)

    assert summary["run_counts"]["complete"] == 6
    assert summary["run_counts"]["runs_with_retries"] == 1
    assert summary["run_counts"]["infra_failed_attempts"] == 1
    assert harness.calls.count("enhanced_single-t1-r2") == 2
    run_dir = workspace.out / "runs" / "enhanced_single-t1-r2"
    grade = _read(run_dir / "grade.json")
    assert grade["stage1"]["attempts"] == 2
    assert grade["domain"]["task_success"] == 1
    # The discarded attempt is kept outside the run dir and in the attempt log.
    discarded = workspace.out / "failed_attempts" / "enhanced_single-t1-r2"
    assert (discarded / "attempt-1-trace.jsonl").is_file()
    assert "LLM HTTP 429" in _read(discarded / "attempt-1.json")["error"]
    attempts = [
        json.loads(line)
        for line in (workspace.out / "attempts.jsonl").read_text().splitlines()
    ]
    assert Counter(entry["status"] for entry in attempts) == {"ok": 6, "error": 1}
    assert [entry["retryable"] for entry in attempts if entry["status"] == "error"] == [True]
    assert BadcaseRegistry(workspace.badcases).load() == []


@pytest.mark.asyncio
async def test_persistent_transport_error_is_recorded_and_the_experiment_continues(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    down = _HttpError("LLM HTTP 503: upstream unavailable")
    harness.script("full_multi", 1, lambda profile: down)

    first = await _run(workspace)
    assert first["run_counts"]["complete"] == 5
    assert first["run_counts"]["errors"] == 1
    assert first["run_counts"]["infra_failed_attempts"] == 3
    assert harness.calls.count("full_multi-t1-r1") == stage1.MAX_ATTEMPTS == 3
    assert first["errors"][0]["kind"] == "llm_error"
    assert first["errors"][0]["attempts"] == 3
    error = _read(workspace.out / "runs" / "full_multi-t1-r1" / "error.json")
    assert error["attempts"][0]["kind"] == "llm_error"
    assert stage1.run_state(workspace.out / "runs" / "full_multi-t1-r1") == "pending"
    # A missing grade is a badcase, and the gate is not decided on 71-style gaps.
    assert [row.profile for row in BadcaseRegistry(workspace.badcases).load()] == ["full_multi"]
    assert first["aggregate"]["stage1b"]["triggered"] is None
    assert first["aggregate"]["stage1b"]["complete"] is False
    assert _read(workspace.out / "manifest.json")["status"] == "incomplete"

    # API recovers: resume only re-runs the missing run and keeps the first start.
    harness.sequences.pop(("full_multi", 1))
    started = _read(workspace.out / "manifest.json")["started_at"]
    second = await _run(workspace)
    assert second["run_counts"]["resumed"] == 5
    assert second["run_counts"]["complete"] == 6
    assert second["run_counts"]["errors"] == 0
    assert harness.calls.count("full_multi-t1-r1") == 4
    assert second["aggregate"]["stage1b"]["complete"] is True
    experiment = _read(workspace.out / "manifest.json")
    assert experiment["status"] == "complete"
    assert experiment["started_at"] == started
    assert len(experiment["invocations"]) == 2


@pytest.mark.asyncio
async def test_fatal_http_error_is_not_retried(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    harness.script("vanilla", 2, lambda profile: _HttpError("LLM HTTP 401: unauthorized"))
    summary = await _run(workspace)

    assert summary["run_counts"]["complete"] == 5
    assert summary["run_counts"]["infra_failed_attempts"] == 1
    assert harness.calls.count("vanilla-t1-r2") == 1
    assert summary["errors"][0]["kind"] == "llm_error"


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

    assert summary["run_counts"]["complete"] == 4
    assert summary["run_counts"]["errors"] == 2
    assert {row["kind"] for row in summary["errors"]} == {"harness_exception"}
    assert summary["run_counts"]["infra_failed_attempts"] == 0
    assert "HARNESS_ERROR: KeyError" in summary["errors"][0]["error"]


@pytest.mark.asyncio
async def test_grader_failure_keeps_the_model_output_for_offline_regrading(workspace, monkeypatch):
    Harness(monkeypatch)

    def broken(*args, **kwargs):
        raise TypeError("label is malformed")

    monkeypatch.setattr(stage1, "grade_run_v2", broken)
    summary = await _run(workspace)

    assert summary["run_counts"]["complete"] == 0
    assert {row["kind"] for row in summary["errors"]} == {"grade_exception"}
    run_dir = workspace.out / "runs" / "vanilla-t1-r1"
    assert (run_dir / "report.json").is_file()
    assert (run_dir / "trace.jsonl").is_file()
    assert (run_dir / "observations.jsonl").is_file()
    assert not (run_dir / "grade.json").exists()
    # A resume flags the run instead of paying for the model again.
    again = await _run(workspace)
    assert again["run_counts"]["needs_attention"] == 6
    assert again["run_counts"]["pending"] == 0


@pytest.mark.asyncio
async def test_resume_refuses_to_mix_commits(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    await _run(workspace)
    monkeypatch.setattr(stage1, "_git_commit", lambda: "othercommit")

    with pytest.raises(ValueError, match="refusing to resume: manifest git_commit"):
        await _run(workspace)
    assert len(harness.calls) == 6


@pytest.mark.asyncio
async def test_incomplete_artifacts_are_flagged_and_captured_not_rerun(workspace, monkeypatch):
    harness = Harness(monkeypatch)
    stale = workspace.out / "runs" / "full_multi-t1-r2"
    stale.mkdir(parents=True)
    (stale / "report.json").write_text("{}")

    summary = await _run(workspace)

    assert summary["run_counts"]["complete"] == 5
    assert summary["run_counts"]["needs_attention"] == 1
    assert summary["needs_attention"] == ["full_multi-t1-r2"]
    assert "full_multi-t1-r2" not in harness.calls
    assert [row.failure_stage for row in BadcaseRegistry(workspace.badcases).load()] == [
        "runner_crash"
    ]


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


@pytest.mark.asyncio
async def test_unique_run_mismatch_without_overrides_is_refused(workspace, monkeypatch):
    Harness(monkeypatch)
    workspace.stage.write_text(json.dumps({**STAGE, "unique_runs": 9}))
    with pytest.raises(ValueError, match="declares 9 unique runs"):
        await _run(workspace)


@pytest.mark.asyncio
async def test_plan_only_verifies_data_and_never_calls_the_model(workspace, monkeypatch):
    harness = Harness(monkeypatch)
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
        json.dumps({"version": "test-set", "frozen": True, "dataset": {"root": str(workspace.dataset)}, "cases": [frozen]})
    )
    (workspace.cases.parent / "cases.sha256").write_text(f"{sha256_file(workspace.cases)}  cases.json\n")

    with pytest.raises(ValueError, match="hash differs from the frozen case manifest"):
        await _run(workspace)


@pytest.mark.asyncio
async def test_artifact_check_notices_a_tampered_manifest(workspace, monkeypatch):
    Harness(monkeypatch)
    await _run(workspace)
    run_dir = workspace.out / "runs" / "vanilla-t1-r1"

    assert stage1.check_run_artifacts(run_dir, "vanilla")["manifest_ok"] is True
    manifest = _read(run_dir / "manifest.json")
    manifest["budget_scope"] = "agent"
    (run_dir / "manifest.json").write_text(json.dumps(manifest))
    assert stage1.check_run_artifacts(run_dir, "vanilla")["manifest_ok"] is False
