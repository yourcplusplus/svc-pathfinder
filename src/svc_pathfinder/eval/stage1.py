"""Stage 1 runner: Coverage Set x reps x profiles (72 unique runs when frozen).

The plan comes from ``eval/v2/stage1_config.json``. Profiles are interleaved inside
each case/rep so API drift over time affects all arms equally. A run stopped by an
LLM transport error is retried and logged; model behaviour is never retried. Raw
run directories are local-only under ``eval/results/``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.eval.aggregate_v2 import (
    EXPERIMENTS,
    PROFILES,
    aggregate_stage1,
    cost_metrics,
    render_stage1_md,
)
from svc_pathfinder.eval.badcase import BadcaseRegistry
from svc_pathfinder.eval.grader_v2 import find_milestone, grade_run_v2
from svc_pathfinder.eval.manifest import (
    build_manifest,
    sha256_bytes,
    sha256_file,
    sha256_text,
    write_manifest,
)
from svc_pathfinder.eval.runner import (
    _client,
    _git_commit,
    _supporting_kinds,
    build_backend,
    build_task,
    load_case_manifest,
    load_env,
    run_profile,
    task_budget_profile,
    used_budget,
    write_observations,
    write_run,
)
from svc_pathfinder.runtime.profiles import get_profile
from svc_pathfinder.runtime.schema import EvidenceKind, SpecialistTask
from svc_pathfinder.specialists.single_agent import SYSTEM_PROMPT as SINGLE_PROMPT
from svc_pathfinder.specialists.vanilla_agent import SYSTEM_PROMPT as VANILLA_PROMPT
from svc_pathfinder.tools.backends.cloudopsbench import CloudOpsBenchBackend
from svc_pathfinder.tools.registry import build_registry as build_tool_registry

EXPERIMENT_ID = "stage1"
DEFAULT_CASE_MANIFEST = Path("eval/cases/hard.json")
DEFAULT_STAGE_CONFIG = Path("eval/v2/stage1_config.json")
DEFAULT_OUT = Path("eval/results/stage1")
DEFAULT_BADCASE_ROOT = Path("eval/badcases")
MAX_ATTEMPTS = 3
RETRY_DELAYS_SECONDS: tuple[int, ...] = (5, 15)
RUN_FILES = ("report.json", "grade.json", "trace.jsonl", "observations.jsonl", "manifest.json")
_HTTP_STATUS = re.compile(r"LLM HTTP (\d{3})")


# ── plan ──────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class RunPlan:
    case_key: str
    case_id: str
    profile: str
    rep: int
    run_id: str
    experiment_membership: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "case_key": self.case_key,
            "case_id": self.case_id,
            "profile": self.profile,
            "rep": self.rep,
            "experiment_membership": list(self.experiment_membership),
        }


def load_stage_config(path: str | Path = DEFAULT_STAGE_CONFIG) -> dict[str, Any]:
    return json.loads(Path(path).read_text())


def membership_from_config(
    stage_config: dict[str, Any], profiles: list[str]
) -> dict[str, list[str]]:
    """Which experiments each profile's runs belong to (full_multi is shared)."""
    experiments = stage_config.get("experiments") or {}
    if not experiments:
        return {profile: [] for profile in profiles}
    return {
        profile: sorted(
            name
            for name, entry in experiments.items()
            if profile in (entry.get("configs") or [])
        )
        for profile in profiles
    }


def experiments_from_config(
    stage_config: dict[str, Any],
) -> dict[str, tuple[str, str]]:
    """experiment id -> (baseline, treatment); the treatment is the shared config."""
    raw = stage_config.get("experiments") or {}
    if not raw:
        return dict(EXPERIMENTS)
    appearance = Counter(
        profile for entry in raw.values() for profile in entry.get("configs") or []
    )
    shared = {profile for profile, count in appearance.items() if count >= 2}
    out: dict[str, tuple[str, str]] = {}
    for name, entry in raw.items():
        configs = list(entry.get("configs") or [])
        treatment = next((profile for profile in configs if profile in shared), None)
        baseline = next((profile for profile in configs if profile != treatment), None)
        if baseline is not None and treatment is not None:
            out[str(name)] = (baseline, treatment)
    return out or dict(EXPERIMENTS)


def plan_runs(
    cases: list[dict[str, Any]],
    reps: int,
    profiles: list[str],
    membership: dict[str, list[str]],
) -> list[RunPlan]:
    """Case -> rep -> profile, so the three arms of one case/rep run back to back."""
    if reps < 1:
        raise ValueError(f"reps must be >= 1, got {reps}")
    return [
        RunPlan(
            case_key=str(case["id"]),
            case_id=str(case["case_id"]),
            profile=profile,
            rep=rep,
            run_id=f"{profile}-{str(case['id']).lower()}-r{rep}",
            experiment_membership=tuple(membership.get(profile, ())),
        )
        for case in cases
        for rep in range(1, reps + 1)
        for profile in profiles
    ]


def tool_registry_hash(tool_profile: str) -> str:
    registry = build_tool_registry(tool_profile)
    payload = json.dumps(registry.schemas(), sort_keys=True, ensure_ascii=False)
    return sha256_bytes(payload.encode())


def llm_error_retryable(error: str) -> bool:
    """Transport failures, 408/409/429 and 5xx are retried; other 4xx are fatal."""
    match = _HTTP_STATUS.search(error)
    if match is None:
        return True
    code = int(match.group(1))
    return code in {408, 409, 429} or code >= 500


def run_state(run_dir: Path) -> str:
    """complete | needs_attention (report exists, grade/artifacts missing) | pending."""
    present = {name for name in RUN_FILES if (run_dir / name).is_file()}
    if present == set(RUN_FILES):
        return "complete"
    return "needs_attention" if "report.json" in present else "pending"


# ── local data ────────────────────────────────────────────────────────────────


@dataclass
class CaseContext:
    case: dict[str, Any]
    task: SpecialistTask
    backend: CloudOpsBenchBackend
    service_ports: list[int]
    label: dict[str, Any] | None
    label_sha256: str | None
    metadata_sha256: str | None
    supporting_kinds: set[EvidenceKind]


def load_case_context(case: dict[str, Any], dataset_root: Path) -> CaseContext:
    base = dataset_root / "benchmark" / case["case_id"]
    metadata = json.loads((base / "metadata.json").read_text())
    backend = build_backend(dataset_root, case["case_id"])
    service = backend.get_service(
        metadata.get("namespace") or case["namespace"], case["target_service"]
    )
    ports = [
        int(port.get("port"))
        for port in service.get("ports") or []
        if port.get("port") is not None
    ]
    return CaseContext(
        case=case,
        task=build_task(case, metadata, target_port=ports[0] if ports else None),
        backend=backend,
        service_ports=ports,
        label=find_milestone(dataset_root, case["case_id"]),
        label_sha256=sha256_file(
            dataset_root / "process-label" / case["case_id"] / "milestone.json"
        ),
        metadata_sha256=sha256_file(base / "metadata.json"),
        supporting_kinds=_supporting_kinds(case),
    )


def preflight(contexts: dict[str, CaseContext]) -> dict[str, Any]:
    """Validate local data for every planned case without calling the model."""
    rows: list[dict[str, Any]] = []
    problems: list[str] = []
    for key, ctx in contexts.items():
        case = ctx.case
        milestones = (ctx.label or {}).get("milestones") or []
        hashes_ok = all(
            case.get(name) is None or case.get(name) == getattr(ctx, name)
            for name in ("label_sha256", "metadata_sha256")
        )
        rows.append(
            {
                "case_key": key,
                "case_id": case["case_id"],
                "target_service": case["target_service"],
                "service_ports": ctx.service_ports,
                "milestones": len(milestones),
                "has_completion_formula": (ctx.label or {}).get("completion_formula")
                is not None,
                "required_evidence_kinds": len(case.get("required_evidence") or []),
                "frozen_hashes_match": hashes_ok,
            }
        )
        if not ctx.service_ports:
            problems.append(f"{key}: target service {case['target_service']} not found or has no port")
        if not milestones or (ctx.label or {}).get("completion_formula") is None:
            problems.append(f"{key}: process label missing milestones/completion_formula")
        if not case.get("required_evidence"):
            problems.append(f"{key}: case manifest has no required_evidence")
        if not hashes_ok:
            problems.append(f"{key}: local label/metadata hash differs from the frozen case manifest")
    return {"ok": not problems, "cases": rows, "problems": problems}


def verify_case_manifest(case_manifest_path: Path) -> str:
    """Return the case manifest sha256; refuse to run if the frozen hash differs."""
    digest = sha256_file(case_manifest_path)
    checksum = case_manifest_path.with_suffix(".sha256")
    if checksum.is_file():
        expected = checksum.read_text().split()[0].strip()
        if expected != digest:
            raise ValueError(
                f"{case_manifest_path.name} sha256 {digest} does not match {checksum.name} {expected}"
            )
    return digest or ""


# ── manifests ─────────────────────────────────────────────────────────────────


def _now() -> str:
    return datetime.now(UTC).isoformat()


def experiment_manifest(
    *,
    cases: list[dict[str, Any]],
    plan: list[RunPlan],
    stage_config: dict[str, Any],
    stage_config_path: Path,
    case_manifest: dict[str, Any],
    case_manifest_path: Path,
    case_manifest_sha256: str,
    dataset_root: Path,
    model_id: str,
    config: RuntimeConfig,
    git_commit: str,
    profiles: list[str],
    reps: int,
    membership: dict[str, list[str]],
    overrides: dict[str, Any],
) -> dict[str, Any]:
    manifest = build_manifest(
        experiment_id=EXPERIMENT_ID,
        model_id=model_id,
        config=config,
        case_manifest_path=case_manifest_path,
        dataset_root=dataset_root,
        case_ids=[case["case_id"] for case in cases],
        fixtures=[],
        git_commit=git_commit,
        tool_backend="cloudopsbench-snapshot",
    )
    manifest.update(
        {
            "grader_version": 2,
            "stage_config": stage_config,
            "stage_config_sha256": sha256_file(stage_config_path),
            "hard_set_id": case_manifest.get("version"),
            "hard_set_sha256": case_manifest_sha256,
            "hard_set_frozen": bool(case_manifest.get("frozen")),
            "profiles": {name: get_profile(name).flags() for name in profiles},
            "experiment_membership": membership,
            "experiments": {
                name: {"baseline": pair[0], "treatment": pair[1]}
                for name, pair in experiments_from_config(stage_config).items()
            },
            "budget_scope": "task",
            "budget_profiles": {
                name: task_budget_profile(name, config) for name in profiles
            },
            "tool_registry_sha256": {
                name: tool_registry_hash(get_profile(name).tool_profile)
                for name in profiles
            },
            "repeats": reps,
            "run_count": len(plan),
            "expected_runs": len(plan),
            "interleaving": "case -> rep -> profile",
            "max_attempts": MAX_ATTEMPTS,
            "retry_policy": "LLM transport errors only; model output is never retried",
            "overrides": overrides,
            "run_plan": [item.as_dict() for item in plan],
            "started_at": _now(),
        }
    )
    return manifest


def _guard_resume(existing: dict[str, Any], fresh: dict[str, Any]) -> None:
    """Refuse to append runs from a different commit/model/plan to one experiment."""
    for key in ("git_commit", "hard_set_sha256", "stage_config_sha256"):
        if existing.get(key) != fresh.get(key):
            raise ValueError(
                f"refusing to resume: manifest {key} {existing.get(key)!r} != {fresh.get(key)!r}"
            )
    if (existing.get("model") or {}).get("model_id") != (fresh.get("model") or {}).get("model_id"):
        raise ValueError("refusing to resume: model_id differs from the experiment manifest")
    if existing.get("run_plan") != fresh.get("run_plan"):
        raise ValueError("refusing to resume: run plan differs from the experiment manifest")


def run_manifest(
    *,
    item: RunPlan,
    ctx: CaseContext,
    run,
    config: RuntimeConfig,
    model_id: str,
    git_commit: str,
    case_manifest_path: Path,
    dataset_root: Path,
    experiment: dict[str, Any],
    e2e_latency_ms: int,
    started_at: str,
    finished_at: str,
    attempts: int,
) -> dict[str, Any]:
    profile = get_profile(item.profile)
    manifest = build_manifest(
        experiment_id=EXPERIMENT_ID,
        model_id=model_id,
        config=config,
        case_manifest_path=case_manifest_path,
        dataset_root=dataset_root,
        case_ids=[item.case_id],
        fixtures=[],
        git_commit=git_commit,
        tool_backend="cloudopsbench-snapshot",
        profile=profile,
    )
    if item.profile == "vanilla":
        agent_prompts = {"vanilla_agent": VANILLA_PROMPT}
    elif profile.is_single:
        agent_prompts = {"single_agent": SINGLE_PROMPT}
    else:
        agent_prompts = {}
    manifest.update(
        {
            "grader_version": 2,
            "experiment_id": EXPERIMENT_ID,
            "experiment_membership": list(item.experiment_membership),
            "experiment_variant": item.profile,
            "profile": {"name": item.profile, "flags": profile.flags()},
            "profile_flags": profile.flags(),
            "tool_profile": profile.tool_profile,
            "tool_registry_sha256": tool_registry_hash(profile.tool_profile),
            "compaction_mode": profile.compaction_mode,
            "memory_mode": profile.memory_mode,
            "verifier_mode": "on" if profile.verifier_enabled else "off",
            "random_seed": None,
            "budget_scope": "task",
            "budget_profile": task_budget_profile(item.profile, config),
            "budget_used": used_budget(run),
            "hard_set_id": experiment["hard_set_id"],
            "hard_set_sha256": experiment["hard_set_sha256"],
            "label_sha256": ctx.label_sha256,
            "agent_prompts": {name: sha256_text(text) for name, text in agent_prompts.items()},
            "stage_config_sha256": experiment["stage_config_sha256"],
            "repeats": experiment["repeats"],
            "run_count": experiment["run_count"],
            "run_id": item.run_id,
            "case_key": item.case_key,
            "case_id": item.case_id,
            "rep": item.rep,
            "e2e_latency_ms": e2e_latency_ms,
            "started_at": started_at,
            "finished_at": finished_at,
            "attempts": attempts,
        }
    )
    return manifest


def check_run_artifacts(run_dir: Path, profile_name: str) -> dict[str, Any]:
    """Re-read a finished run from disk and check flags, manifest, trace and grade."""
    expected = get_profile(profile_name).flags()
    manifest = json.loads((run_dir / "manifest.json").read_text())
    grade = json.loads((run_dir / "grade.json").read_text())
    events = [
        json.loads(line)
        for line in (run_dir / "trace.jsonl").read_text().splitlines()
        if line.strip()
    ]
    types = Counter(event.get("type") for event in events)
    starts = [event for event in events if event.get("type") == "run_start"]
    budget_profile = manifest.get("budget_profile") or {}
    budget_used = manifest.get("budget_used") or {}
    within = all(
        int(budget_used.get(key) or 0) <= int(budget_profile.get(key) or 0)
        for key in ("input_tokens", "output_tokens", "tool_calls")
    )
    return {
        "profile_flags_match_expected": bool(starts)
        and all(event["payload"].get("profile") == expected for event in starts),
        "manifest_ok": (
            manifest.get("profile_flags") == expected
            and manifest.get("grader_version") == 2
            and manifest.get("budget_scope") == "task"
            and bool(manifest.get("budget_profile"))
            and bool(manifest.get("budget_used"))
            and bool(manifest.get("label_sha256"))
            and bool(manifest.get("hard_set_sha256"))
            and bool(manifest.get("dataset", {}).get("case_files"))
            and bool(manifest.get("prompts"))
        ),
        "trace_ok": types["run_start"] > 0 and types["context_snapshot"] > 0 and types["run_end"] > 0,
        "handoff_ok": (types["handoff"] > 0) == (profile_name == "full_multi"),
        "grade_ok": (
            grade.get("grader_version") == 2
            and grade.get("profile") == profile_name
            and "required_evidence_closure" in (grade.get("domain_v2") or {})
            and "evidence_efficiency" in (grade.get("runtime_v2") or {})
        ),
        "within_budget": within,
        "trace": dict(types),
        "budget_used": budget_used,
    }


# ── execution ─────────────────────────────────────────────────────────────────


@dataclass
class RunOutcome:
    status: str  # ok | error
    error: str | None = None
    attempts: list[dict[str, Any]] = field(default_factory=list)
    grade: dict[str, Any] | None = None


def _agent_errors(run) -> list[str]:
    return [result.error for result in run.results if result.error]


def _write_trace(path: Path, run) -> None:
    with path.open("w") as handle:
        for event in run.session.events:
            handle.write(event.model_dump_json() + "\n")


def _save_failed_attempt(
    failed_dir: Path, attempt: int, record: dict[str, Any], run
) -> None:
    """Keep the trace of a discarded attempt; the final run dir is not polluted."""
    failed_dir.mkdir(parents=True, exist_ok=True)
    (failed_dir / f"attempt-{attempt}.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False)
    )
    if run is not None:
        _write_trace(failed_dir / f"attempt-{attempt}-trace.jsonl", run)


async def execute_run(
    item: RunPlan,
    ctx: CaseContext,
    *,
    run_dir: Path,
    failed_dir: Path,
    attempts_log: Path,
    experiment: dict[str, Any],
    case_manifest_path: Path,
    dataset_root: Path,
    model_id: str,
    base_url: str,
    api_key: str,
    config: RuntimeConfig,
    git_commit: str,
    retry_delays: tuple[int, ...],
) -> RunOutcome:
    """Run one planned run to a graded directory or a recorded error.

    Only LLM transport errors are retried. Whatever the model concluded counts.
    """
    attempts: list[dict[str, Any]] = []

    def record(**fields: Any) -> dict[str, Any]:
        entry = {
            "run_id": item.run_id,
            "case_key": item.case_key,
            "profile": item.profile,
            "rep": item.rep,
            "git_commit": git_commit,
            **fields,
        }
        attempts.append(entry)
        with attempts_log.open("a") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    for attempt in range(1, MAX_ATTEMPTS + 1):
        started_at = _now()
        timer = time.perf_counter()
        try:
            client = _client(base_url, api_key, model_id, config)
            run = await run_profile(
                item.profile,
                task=ctx.task,
                backend=ctx.backend,
                client=client,
                config=config,
                run_id=item.run_id,
                supporting_kinds=ctx.supporting_kinds,
            )
        except Exception as exc:  # noqa: BLE001 - a harness failure ends this run, not the experiment
            error = f"HARNESS_ERROR: {type(exc).__name__}: {exc}"
            entry = record(
                attempt=attempt, started_at=started_at, finished_at=_now(),
                status="error", kind="harness_exception", error=error, retryable=False,
            )
            _save_failed_attempt(failed_dir, attempt, entry, None)
            return RunOutcome("error", error=error, attempts=attempts)

        e2e_latency_ms = int((time.perf_counter() - timer) * 1000)
        finished_at = _now()
        transport = [
            error for error in _agent_errors(run) if error.startswith("LLM_ERROR:")
        ]
        if transport:
            retryable = llm_error_retryable(transport[0])
            entry = record(
                attempt=attempt, started_at=started_at, finished_at=finished_at,
                status="error", kind="llm_error", error=transport[0], retryable=retryable,
                e2e_latency_ms=e2e_latency_ms, budget_used=used_budget(run),
            )
            _save_failed_attempt(failed_dir, attempt, entry, run)
            if not retryable or attempt == MAX_ATTEMPTS:
                return RunOutcome("error", error=transport[0], attempts=attempts)
            delay = retry_delays[min(attempt - 1, len(retry_delays) - 1)]
            if delay > 0:
                await asyncio.sleep(delay)
            continue

        try:
            grade = grade_run_v2(run, ctx.case, label=ctx.label, profile=item.profile)
            manifest = run_manifest(
                item=item,
                ctx=ctx,
                run=run,
                config=config,
                model_id=model_id,
                git_commit=git_commit,
                case_manifest_path=case_manifest_path,
                dataset_root=dataset_root,
                experiment=experiment,
                e2e_latency_ms=e2e_latency_ms,
                started_at=started_at,
                finished_at=finished_at,
                attempts=attempt,
            )
        except Exception as exc:  # noqa: BLE001 - keep the model output, flag the grader failure
            error = f"GRADE_ERROR: {type(exc).__name__}: {exc}"
            entry = record(
                attempt=attempt, started_at=started_at, finished_at=finished_at,
                status="error", kind="grade_exception", error=error, retryable=False,
                e2e_latency_ms=e2e_latency_ms, budget_used=used_budget(run),
            )
            # The model output is the expensive part: keep it, but write no grade.json,
            # so a later resume flags the run instead of paying for it again.
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "report.json").write_text(run.report.model_dump_json(indent=2))
            _write_trace(run_dir / "trace.jsonl", run)
            write_observations(run_dir, run)
            return RunOutcome("error", error=error, attempts=attempts)

        root = run.report.root_cause
        grade["stage1"] = {
            "experiment_id": EXPERIMENT_ID,
            "profile": item.profile,
            "case_key": item.case_key,
            "case_id": item.case_id,
            "rep": item.rep,
            "experiment_membership": list(item.experiment_membership),
            "e2e_latency_ms": e2e_latency_ms,
            "started_at": started_at,
            "finished_at": finished_at,
            "attempts": attempt,
            "reported_root_cause": root.category.value if root is not None else None,
            "agent_errors": _agent_errors(run),
            "budget_used": used_budget(run),
            "cost": cost_metrics(used_budget(run), e2e_latency_ms),
        }
        write_run(run_dir, run, grade)
        write_observations(run_dir, run)
        write_manifest(run_dir / "manifest.json", manifest)
        record(
            attempt=attempt, started_at=started_at, finished_at=finished_at, status="ok",
            e2e_latency_ms=e2e_latency_ms, budget_used=used_budget(run),
            report_status=grade.get("report_status"),
        )
        return RunOutcome("ok", grade=grade, attempts=attempts)
    return RunOutcome("error", error="no attempt made", attempts=attempts)


def compact_row(grade: dict[str, Any]) -> dict[str, Any]:
    meta = grade.get("stage1") or {}
    domain = grade.get("domain") or {}
    domain_v2 = grade.get("domain_v2") or {}
    runtime_v2 = grade.get("runtime_v2") or {}
    return {
        "run_id": grade.get("run_id"),
        "case_key": grade.get("case_key"),
        "profile": grade.get("profile"),
        "rep": meta.get("rep"),
        "report_status": grade.get("report_status"),
        "reported_root_cause": meta.get("reported_root_cause"),
        "task_success": domain.get("task_success"),
        "root_cause_correct": domain.get("root_cause_correct"),
        "required_evidence_closure": domain_v2.get("required_evidence_closure"),
        "required_evidence_coverage": domain_v2.get("required_evidence_coverage"),
        "evidence_efficiency": runtime_v2.get("evidence_efficiency"),
        "joint_rca_correct": domain_v2.get("joint_rca_correct"),
        "failure_class_v2": grade.get("failure_class_v2"),
        "agent_errors": meta.get("agent_errors") or [],
        "cost": meta.get("cost"),
        "attempts": meta.get("attempts"),
    }


async def run_stage1(
    *,
    dataset_root: str | Path | None = None,
    case_manifest_path: str | Path = DEFAULT_CASE_MANIFEST,
    stage_config_path: str | Path = DEFAULT_STAGE_CONFIG,
    out_dir: str | Path = DEFAULT_OUT,
    model_id: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    config: RuntimeConfig | None = None,
    case_keys: list[str] | None = None,
    reps: int | None = None,
    profiles: list[str] | None = None,
    badcase_root: str | Path | None = DEFAULT_BADCASE_ROOT,
    retry_delays: tuple[int, ...] = RETRY_DELAYS_SECONDS,
    plan_only: bool = False,
    log=print,
) -> dict[str, Any]:
    load_env()
    model_id = model_id or os.getenv("SVCPATH_MODEL_ID", "")
    base_url = base_url or os.getenv("SVCPATH_BASE_URL", "https://api.openai.com/v1")
    api_key = api_key or os.getenv("SVCPATH_API_KEY", "")
    if not plan_only and (not model_id or not api_key):
        raise SystemExit("Stage 1 requires SVCPATH_MODEL_ID and SVCPATH_API_KEY")
    config = config or RuntimeConfig()

    case_manifest_path = Path(case_manifest_path)
    stage_config_path = Path(stage_config_path)
    case_manifest = load_case_manifest(case_manifest_path)
    case_manifest_sha256 = verify_case_manifest(case_manifest_path)
    stage_config = load_stage_config(stage_config_path)

    overrides: dict[str, Any] = {}
    cases = list(case_manifest["cases"])
    if case_keys:
        overrides["case_keys"] = list(case_keys)
        cases = [case for case in cases if case["id"] in set(case_keys)]
    resolved_reps = int(reps or stage_config.get("reps") or 1)
    if reps is not None:
        overrides["reps"] = resolved_reps
    resolved_profiles = list(profiles or stage_config.get("configs") or PROFILES)
    if profiles is not None:
        overrides["profiles"] = resolved_profiles
    missing = sorted(set(case_keys or ()) - {case["id"] for case in cases})
    if missing:
        raise ValueError(f"unknown case keys: {missing}")

    membership = membership_from_config(stage_config, resolved_profiles)
    plan = plan_runs(cases, resolved_reps, resolved_profiles, membership)
    if not overrides and stage_config.get("unique_runs") != len(plan):
        raise ValueError(
            f"stage config declares {stage_config.get('unique_runs')} unique runs, "
            f"but the case manifest and config produce {len(plan)}"
        )
    dataset_root = Path(dataset_root or case_manifest["dataset"]["root"])
    contexts = {
        case["id"]: load_case_context(case, dataset_root) for case in cases
    }
    check = preflight(contexts)
    if not check["ok"]:
        raise ValueError("preflight failed: " + "; ".join(check["problems"]))
    if plan_only:
        log(json.dumps({"preflight": check, "plan": [item.as_dict() for item in plan]},
                       indent=2, ensure_ascii=False))
        return {"preflight": check, "plan": [item.as_dict() for item in plan]}

    git_commit = _git_commit()
    experiment = experiment_manifest(
        cases=cases,
        plan=plan,
        stage_config=stage_config,
        stage_config_path=stage_config_path,
        case_manifest=case_manifest,
        case_manifest_path=case_manifest_path,
        case_manifest_sha256=case_manifest_sha256,
        dataset_root=dataset_root,
        model_id=model_id,
        config=config,
        git_commit=git_commit,
        profiles=resolved_profiles,
        reps=resolved_reps,
        membership=membership,
        overrides=overrides,
    )
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    runs_root = out_dir / "runs"
    manifest_path = out_dir / "manifest.json"
    previous = None
    if manifest_path.is_file():
        previous = json.loads(manifest_path.read_text())
        _guard_resume(previous, experiment)
    else:
        write_manifest(manifest_path, experiment)
    attempts_log = out_dir / "attempts.jsonl"
    registry = BadcaseRegistry(badcase_root) if badcase_root is not None else None
    badcase_errors: list[dict[str, str]] = []

    def capture(run_dir: Path, item: RunPlan) -> None:
        if registry is None:
            return
        try:
            registry.capture(
                run_dir,
                case={**contexts[item.case_key].case, "profile": item.profile},
                source_type="stage1_run",
            )
        except Exception as exc:  # noqa: BLE001 - registry failure must not stop the experiment
            badcase_errors.append({"run_id": item.run_id, "error": f"{type(exc).__name__}: {exc}"})

    started = time.perf_counter()
    started_at = _now()
    grades: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    attention: list[str] = []
    checks: dict[str, Any] = {}
    resumed = 0
    infra_failed_attempts = 0
    budget_profiles = {
        name: task_budget_profile(name, config) for name in resolved_profiles
    }

    for index, item in enumerate(plan, start=1):
        run_dir = runs_root / item.run_id
        state = run_state(run_dir)
        if state == "complete":
            grade = json.loads((run_dir / "grade.json").read_text())
            grades.append(grade)
            rows.append(compact_row(grade))
            checks[item.run_id] = check_run_artifacts(run_dir, item.profile)
            resumed += 1
            log(f"[{index}/{len(plan)}] {item.run_id} resumed ({grade.get('report_status')})")
            continue
        if state == "needs_attention":
            attention.append(item.run_id)
            capture(run_dir, item)
            log(f"[{index}/{len(plan)}] {item.run_id} needs attention: report.json exists but run is incomplete")
            continue

        outcome = await execute_run(
            item,
            contexts[item.case_key],
            run_dir=run_dir,
            failed_dir=out_dir / "failed_attempts" / item.run_id,
            attempts_log=attempts_log,
            experiment=experiment,
            case_manifest_path=case_manifest_path,
            dataset_root=dataset_root,
            model_id=model_id,
            base_url=base_url,
            api_key=api_key,
            config=config,
            git_commit=git_commit,
            retry_delays=retry_delays,
        )
        infra_failed_attempts += sum(
            1 for entry in outcome.attempts if entry.get("kind") == "llm_error"
        )
        if outcome.grade is None:
            errors.append(
                {
                    "run_id": item.run_id,
                    "case_key": item.case_key,
                    "profile": item.profile,
                    "rep": item.rep,
                    "kind": outcome.attempts[-1].get("kind") if outcome.attempts else None,
                    "error": outcome.error,
                    "attempts": len(outcome.attempts),
                }
            )
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "error.json").write_text(
                json.dumps(
                    {"run_id": item.run_id, "error": outcome.error, "attempts": outcome.attempts},
                    indent=2,
                    ensure_ascii=False,
                )
            )
            capture(run_dir, item)
            log(f"[{index}/{len(plan)}] {item.run_id} ERROR after {len(outcome.attempts)} attempt(s): {outcome.error}")
            continue

        grade = outcome.grade
        grades.append(grade)
        rows.append(compact_row(grade))
        checks[item.run_id] = check_run_artifacts(run_dir, item.profile)
        capture(run_dir, item)
        meta = grade["stage1"]
        cost = meta["cost"]
        log(
            f"[{index}/{len(plan)}] {item.run_id} {grade.get('report_status')} "
            f"{meta['reported_root_cause']} success={grade['domain']['task_success']} "
            f"closure={grade['domain_v2']['required_evidence_closure']} "
            f"efficiency={grade['runtime_v2']['evidence_efficiency']} "
            f"{cost['e2e_latency_ms']}ms tokens={cost['tokens_per_task']} "
            f"tools={cost['tool_calls_per_task']} attempt={meta['attempts']}"
        )

    finished_at = _now()
    wall_clock = round(time.perf_counter() - started, 1)
    run_checks = list(checks.values())
    expected_complete = len(cases) * resolved_reps
    aggregate = aggregate_stage1(
        grades,
        profiles=tuple(resolved_profiles),
        experiments=experiments_from_config(stage_config),
        expected_runs_per_profile=expected_complete,
    )
    run_counts = {
        "expected": len(plan),
        "complete": len(grades),
        "errors": len(errors),
        "needs_attention": len(attention),
        "pending": len(plan) - len(grades) - len(errors) - len(attention),
        "resumed": resumed,
        "runs_with_retries": sum(
            1 for grade in grades if int((grade.get("stage1") or {}).get("attempts") or 1) > 1
        ),
        "infra_failed_attempts": infra_failed_attempts,
    }
    summary = {
        "experiment": {
            "experiment_id": EXPERIMENT_ID,
            "model_id": model_id,
            "temperature": config.temperature,
            "git_commit": git_commit,
            "stage_config_sha256": experiment["stage_config_sha256"],
            "hard_set_id": experiment["hard_set_id"],
            "hard_set_sha256": experiment["hard_set_sha256"],
            "dataset_root": str(dataset_root),
            "out_dir": str(out_dir.resolve()),
            "repeats": resolved_reps,
            "profiles": resolved_profiles,
            "experiment_membership": membership,
            "budget_profiles": budget_profiles,
            "overrides": overrides,
        },
        "run_counts": run_counts,
        "duration": {
            "invocation_started_at": started_at,
            "finished_at": finished_at,
            "this_invocation_seconds": wall_clock,
        },
        "errors": errors,
        "needs_attention": attention,
        "badcase_errors": badcase_errors,
        "checks": {
            "runs_checked": len(run_checks),
            "all_profile_flags_match": all(c["profile_flags_match_expected"] for c in run_checks),
            "all_manifests_ok": all(c["manifest_ok"] for c in run_checks),
            "all_traces_ok": all(c["trace_ok"] for c in run_checks),
            "all_handoff_expected": all(c["handoff_ok"] for c in run_checks),
            "all_grades_ok": all(c["grade_ok"] for c in run_checks),
            "all_within_budget": all(c["within_budget"] for c in run_checks),
            "runs_over_budget": sum(not c["within_budget"] for c in run_checks),
            "budget_equal_across_profiles": len(
                {json.dumps(value, sort_keys=True) for value in budget_profiles.values()}
            )
            == 1,
            "budget_profiles": budget_profiles,
        },
        "aggregate": aggregate,
        "rows": rows,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    (out_dir / "summary.md").write_text(render_stage1_md(summary), encoding="utf-8")
    invocations = list((previous or {}).get("invocations") or [])
    invocations.append(
        {
            "invocation_started_at": started_at,
            "finished_at": finished_at,
            "git_commit": git_commit,
            "run_counts": run_counts,
        }
    )
    manifest_path.write_text(
        json.dumps(
            {
                **experiment,
                # A resumed experiment keeps the start of its first invocation.
                "started_at": (previous or {}).get("started_at") or experiment["started_at"],
                "status": "complete" if run_counts["complete"] == len(plan) else "incomplete",
                "finished_at": finished_at,
                "run_counts": run_counts,
                "invocations": invocations,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return summary


# ── CLI ──────────────────────────────────────────────────────────────────────


def main() -> None:
    load_env()
    parser = argparse.ArgumentParser(
        description="Run Stage 1: Coverage Set x reps x 3 profiles (72 unique runs)."
    )
    parser.add_argument("--dataset-root", default=None)
    parser.add_argument("--case-manifest", default=str(DEFAULT_CASE_MANIFEST))
    parser.add_argument("--stage-config", default=str(DEFAULT_STAGE_CONFIG))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--model-id", default=os.getenv("SVCPATH_MODEL_ID", ""))
    parser.add_argument("--base-url", default=os.getenv("SVCPATH_BASE_URL", "https://api.openai.com/v1"))
    parser.add_argument("--api-key", default=os.getenv("SVCPATH_API_KEY", ""))
    parser.add_argument("--case", action="append", help="restrict to case key(s); recorded as an override")
    parser.add_argument("--profile", action="append", help="restrict to profile(s); recorded as an override")
    parser.add_argument("--reps", type=int, help="override reps; recorded as an override")
    parser.add_argument("--badcase-root", default=str(DEFAULT_BADCASE_ROOT))
    parser.add_argument(
        "--plan-only",
        action="store_true",
        help="preflight: verify local data and print the run plan without calling the model",
    )
    args = parser.parse_args()

    summary = asyncio.run(
        run_stage1(
            dataset_root=args.dataset_root,
            case_manifest_path=args.case_manifest,
            stage_config_path=args.stage_config,
            out_dir=args.out,
            model_id=args.model_id,
            base_url=args.base_url,
            api_key=args.api_key,
            case_keys=args.case,
            reps=args.reps,
            profiles=args.profile,
            badcase_root=args.badcase_root,
            plan_only=args.plan_only,
            log=lambda message: print(message, flush=True),
        )
    )
    if not args.plan_only:
        counts = summary["run_counts"]
        print(
            json.dumps(
                {"runs": counts, "checks": summary["checks"], "out": args.out},
                indent=2,
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
