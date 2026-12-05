"""Stage 1 runner: Coverage Set x reps x profiles (72 unique runs when frozen).

The plan comes from ``eval/v2/stage1_config.json``. Profile order rotates by rep
and the three arms of one case/rep run back to back, so API drift over time
affects all arms equally.

Failure policy, fixed before the experiment:

- A provider failure (429/408/5xx, network) says nothing about the model. The
  run is retried with backoff and, if the provider stays down, marked INFRA:
  it carries no model result, leaves the primary metrics, and is listed.
- A hung call that eats the wall clock is re-run once, then marked INFRA. A
  wall-clock stop made of normal-speed calls is a scored run (BUDGET).
- Model behaviour is never retried: an invalid answer or a step/token stop is
  a scored run.
- A malformed request (HTTP 400) is a scored run outcome; two in a row abort
  the experiment. 401/402/403/404 abort at once.

Raw run directories are local-only under ``eval/results/``.
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import os
import re
import shutil
import subprocess
import time
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.eval.aggregate_v2 import (
    EXPERIMENTS,
    GATE_EPSILON,
    PROFILES,
    STAGE1B_THRESHOLDS,
    aggregate_stage1,
    cost_metrics,
    render_stage1_md,
)
from svc_pathfinder.eval.badcase import BadcaseRegistry
from svc_pathfinder.eval.grader_v2 import GRADER_REVISION, find_milestone, grade_run_v2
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
from svc_pathfinder.llm import OpenAICompatibleClient
from svc_pathfinder.runtime.profiles import get_profile
from svc_pathfinder.runtime.schema import SpecialistTask
from svc_pathfinder.specialists.backend_workload import SPEC as BACKEND_SPEC
from svc_pathfinder.specialists.backend_workload import SYSTEM_PROMPT as BACKEND_PROMPT
from svc_pathfinder.specialists.base import SpecialistSpec
from svc_pathfinder.specialists.dns_network import SPEC as DNS_SPEC
from svc_pathfinder.specialists.dns_network import SYSTEM_PROMPT as DNS_PROMPT
from svc_pathfinder.specialists.service_config import SPEC as SERVICE_SPEC
from svc_pathfinder.specialists.service_config import SYSTEM_PROMPT as SERVICE_PROMPT
from svc_pathfinder.specialists.single_agent import SPEC as SINGLE_SPEC
from svc_pathfinder.specialists.single_agent import SYSTEM_PROMPT as SINGLE_PROMPT
from svc_pathfinder.specialists.vanilla_agent import SPEC as VANILLA_SPEC
from svc_pathfinder.specialists.vanilla_agent import SYSTEM_PROMPT as VANILLA_PROMPT
from svc_pathfinder.tools.backends.cloudopsbench import CloudOpsBenchBackend
from svc_pathfinder.tools.registry import build_registry as build_tool_registry

EXPERIMENT_ID = "stage1"
DEFAULT_CASE_MANIFEST = Path("eval/cases/hard.json")
DEFAULT_STAGE_CONFIG = Path("eval/v2/stage1_config.json")
DEFAULT_OUT = Path("eval/results/stage1")
MAX_ATTEMPTS = 3  # provider failures: the first try and two retries
INFRA_TIMEOUT_RERUNS = 1  # a hung call is re-run once, then the run is marked INFRA
RETRY_DELAYS_SECONDS: tuple[int, ...] = (5, 15)
# One call this slow is provider stall. A wall-clock stop behind such a call is
# INFRA; behind normal-speed calls it is the agent's own spend (BUDGET).
INFRA_CALL_LATENCY_MS = 60_000
FATAL_HTTP_STATUSES = frozenset({401, 402, 403, 404})
TRANSIENT_HTTP_STATUSES = frozenset({408, 409, 429})
# Consecutive runs ending without a model result, per cause, before the experiment stops.
BREAKER_LIMITS: dict[str, int] = {
    "model_protocol_error": 2,
    "infra_failed": 3,
    "harness_error": 3,
    "grade_error": 3,
}
# Uncommitted changes here would make the recorded commit hash a lie.
DIRTY_GUARD_PATHS: tuple[str, ...] = (
    "src",
    "tests",
    "scripts",
    "eval/v2",
    "eval/cases",
    "pyproject.toml",
)
RUN_FILES = ("report.json", "grade.json", "trace.jsonl", "observations.jsonl", "manifest.json")
# Terminal states of a run that has no model result but still carries a grade record.
MARKED_UNGRADED = ("infra_failed", "model_protocol_error")
WALL_CLOCK_STOP = "WALL_CLOCK_EXHAUSTED"
AGENT_PROMPTS: dict[str, dict[str, str]] = {
    "vanilla": {"vanilla_agent": VANILLA_PROMPT},
    "enhanced_single": {"single_agent": SINGLE_PROMPT},
    "full_multi": {
        "service_config": SERVICE_PROMPT,
        "backend_workload": BACKEND_PROMPT,
        "dns_network": DNS_PROMPT,
    },
}
RESUME_GUARD_KEYS = (
    "git_commit",
    "hard_set_sha256",
    "stage_config_sha256",
    "tool_registry_sha256",
    "profiles",
    "agent_prompts",
    "profile_order",
    "runtime_config",
    "dataset",
)
RUN_IDENTITY_KEYS = ("git_commit", "hard_set_sha256", "stage_config_sha256")
# Files of an experiment that carry no benchmark snapshot and may be committed.
COMMITTABLE_FILES = ("summary.json", "summary.md", "manifest.json", "attempts.jsonl")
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
            name for name, entry in experiments.items() if profile in (entry.get("configs") or [])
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


def profile_order(profiles: list[str], rep: int) -> list[str]:
    """Fixed rotation by rep: 1 V→E→F, 2 E→F→V, 3 F→V→E. Never random."""
    shift = (rep - 1) % len(profiles)
    return profiles[shift:] + profiles[:shift]


def plan_runs(
    cases: list[dict[str, Any]],
    reps: int,
    profiles: list[str],
    membership: dict[str, list[str]],
) -> list[RunPlan]:
    """Case -> rep -> profile, so the arms of one case/rep run back to back."""
    if reps < 1:
        raise ValueError(f"reps must be >= 1, got {reps}")
    if not profiles:
        raise ValueError("no profile to run")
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
        for profile in profile_order(profiles, rep)
    ]


def tool_registry_hash(tool_profile: str) -> str:
    registry = build_tool_registry(tool_profile)
    payload = json.dumps(registry.fingerprints(), sort_keys=True, ensure_ascii=False)
    return sha256_bytes(payload.encode())


def prompt_hashes(profile: str) -> dict[str, str]:
    return {name: sha256_text(text) for name, text in AGENT_PROMPTS.get(profile, {}).items()}


def llm_client_timeout_seconds() -> float:
    """The client's own timeout, read from its signature so it cannot drift."""
    return float(inspect.signature(OpenAICompatibleClient).parameters["timeout_seconds"].default)


def resolve_config(config: RuntimeConfig | None, stage_config: dict[str, Any]) -> RuntimeConfig:
    """Env-backed config; the pre-registered wall clock in the stage config wins."""
    config = config or RuntimeConfig.from_env()
    seconds = (stage_config.get("budget") or {}).get("wall_clock_seconds")
    return config if seconds is None else replace(config, wall_clock_seconds=int(seconds))


def dirty_paths(paths: tuple[str, ...] = DIRTY_GUARD_PATHS) -> list[str]:
    """Changed or untracked files under the guarded paths."""
    result = subprocess.run(
        ["git", "status", "--porcelain", "--", *paths],
        capture_output=True,
        text=True,
        check=False,
    )
    return [line[3:].strip() for line in result.stdout.splitlines() if line.strip()]


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def run_state(run_dir: Path) -> str:
    """complete | infra_failed | model_protocol_error | needs_attention | pending."""
    if not run_dir.is_dir():
        return "pending"
    meta = (_read_json(run_dir / "grade.json") or {}).get("stage1") or {}
    if meta.get("outcome") in MARKED_UNGRADED:
        return str(meta["outcome"])
    present = {name for name in RUN_FILES if (run_dir / name).is_file()}
    if present == set(RUN_FILES):
        return "complete"
    return "needs_attention" if "report.json" in present else "pending"


# ── failure classification ───────────────────────────────────────────────────


@dataclass(frozen=True)
class LLMFailure:
    kind: str  # transient | protocol | fatal
    infra_kind: str  # provider_unavailable | provider_timeout | model_protocol_error | fatal_http
    error: str
    http_status: int | None
    error_kind: str | None
    latency_ms: int | None = None


def classify_llm_failure(
    *,
    http_status: int | None,
    error_kind: str | None,
    error: str,
    latency_ms: int | None = None,
) -> LLMFailure:
    """Type one LLM failure: retried, scored, or fatal.

    Anything without a status and without a timeout is still treated as
    transient: it is bounded by MAX_ATTEMPTS and by the breaker either way.
    """
    if http_status is not None:
        if http_status in FATAL_HTTP_STATUSES:
            return LLMFailure("fatal", "fatal_http", error, http_status, error_kind, latency_ms)
        if http_status >= 500 or http_status in TRANSIENT_HTTP_STATUSES:
            return LLMFailure(
                "transient", "provider_unavailable", error, http_status, error_kind, latency_ms
            )
        return LLMFailure(
            "protocol", "model_protocol_error", error, http_status, error_kind, latency_ms
        )
    if error_kind == "timeout":
        return LLMFailure("transient", "provider_timeout", error, None, error_kind, latency_ms)
    return LLMFailure("transient", "provider_unavailable", error, None, error_kind, latency_ms)


def llm_failure(run) -> LLMFailure | None:
    """The run's first LLM failure, typed from the structured trace event.

    A client that raises a plain exception leaves only its message; the status
    is then read from the text.
    """
    for event in run.session.events:
        if event.type != "error":
            continue
        payload = event.payload
        error = str(payload.get("error") or "")
        if not error.startswith("LLM_ERROR"):
            continue
        status = payload.get("http_status")
        if status is None:
            match = _HTTP_STATUS.search(error)
            status = int(match.group(1)) if match else None
        return classify_llm_failure(
            http_status=status,
            error_kind=payload.get("error_kind"),
            error=error,
            latency_ms=payload.get("latency_ms"),
        )
    return None


def _agent_errors(run) -> list[str]:
    # A validation error quotes part of the model output; keep only the head.
    return [" ".join(result.error.split())[:200] for result in run.results if result.error]


def slowest_llm_call_ms(run) -> int:
    return max(
        (
            int(event.payload.get("latency_ms") or 0)
            for event in run.session.events
            if event.type == "llm_call"
        ),
        default=0,
    )


def hung_call_infra(run) -> LLMFailure | None:
    """A wall-clock stop is INFRA only when one slow call caused it."""
    if WALL_CLOCK_STOP not in _agent_errors(run):
        return None
    slowest = slowest_llm_call_ms(run)
    if slowest < INFRA_CALL_LATENCY_MS:
        return None
    return LLMFailure(
        "transient",
        "provider_timeout",
        f"INFRA_TIMEOUT: wall clock stopped behind one call of {slowest} ms",
        None,
        "timeout",
        slowest,
    )


def run_outcome(run) -> str:
    """completed | agent_error | budget_timeout: every one is a scored result."""
    errors = _agent_errors(run)
    if WALL_CLOCK_STOP in errors:
        return "budget_timeout"
    return "agent_error" if errors else "completed"


def response_models(run) -> list[str]:
    return sorted(
        {
            model
            for event in run.session.events
            if event.type == "run_end"
            for model in (event.payload.get("response_models") or [])
            if model
        }
    )


def single_model(models) -> str | None:
    """The one model name in ``models``, or None when there are none or several.

    ``model_id_reported`` must be a name the provider actually served. Several
    distinct names in one run or one experiment is a fact to flag, not to
    average away, so it resolves to None and the list is kept next to it.
    """
    ordered = sorted({model for model in models if model})
    return ordered[0] if len(ordered) == 1 else None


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


def load_case_context(case: dict[str, Any], dataset_root: Path) -> CaseContext:
    base = dataset_root / "benchmark" / case["case_id"]
    metadata = json.loads((base / "metadata.json").read_text())
    backend = build_backend(dataset_root, case["case_id"])
    service = backend.get_service(
        metadata.get("namespace") or case["namespace"], case["target_service"]
    )
    ports = [
        int(port.get("port")) for port in service.get("ports") or [] if port.get("port") is not None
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
                "has_completion_formula": (ctx.label or {}).get("completion_formula") is not None,
                "required_evidence_kinds": len(case.get("required_evidence") or []),
                "frozen_hashes_match": hashes_ok,
            }
        )
        if not ctx.service_ports:
            problems.append(
                f"{key}: target service {case['target_service']} not found or has no port"
            )
        if not milestones or (ctx.label or {}).get("completion_formula") is None:
            problems.append(f"{key}: process label missing milestones/completion_formula")
        if not case.get("required_evidence"):
            problems.append(f"{key}: case manifest has no required_evidence")
        if not hashes_ok:
            problems.append(
                f"{key}: local label/metadata hash differs from the frozen case manifest"
            )
    return {"ok": not problems, "cases": rows, "problems": problems}


def unsupported_tools(backend) -> frozenset[str]:
    """Tools the backend can never answer; a backend that declares none has none."""
    declared = getattr(backend, "unsupported_tools", None)
    return frozenset(declared()) if callable(declared) else frozenset()


def profile_specs(profile_name: str) -> tuple[SpecialistSpec, ...]:
    """The agents a profile runs; together their allowlists are what it can observe."""
    if profile_name == "vanilla":
        return (VANILLA_SPEC,)
    if profile_name == "enhanced_single":
        return (SINGLE_SPEC,)
    return (SERVICE_SPEC, BACKEND_SPEC, DNS_SPEC)


def producible_kinds(profile_name: str, backend) -> dict[str, list[str]]:
    """Evidence kind -> tools of this profile that can produce it on this backend."""
    allowed = set().union(*(spec.allowed_tools for spec in profile_specs(profile_name)))
    stubs = unsupported_tools(backend)
    kinds: dict[str, list[str]] = {}
    for tool in build_tool_registry(get_profile(profile_name).tool_profile).tools():
        if tool.name in allowed and tool.name not in stubs:
            kinds.setdefault(tool.evidence_kind.value, []).append(tool.name)
    return kinds


def reachability(contexts: dict[str, CaseContext], profiles: list[str]) -> dict[str, Any]:
    """Which required kinds each (case, profile) can produce on this backend.

    A required kind with no producing tool can never be collected, so the case
    can never reach team coverage 1. A profile's ceiling is the highest
    ``team_evidence_coverage`` it can attain: the mean over its cases of the
    reachable share of required kinds. Below the Stage 1b floor the profile
    cannot pass the gate whatever the model does, and the experiment must not
    start. (The spread condition adds nothing: a profile above the floor can
    always sit at the floor, where the spread is zero.)
    """
    floor = STAGE1B_THRESHOLDS["team_evidence_coverage_min"]
    matrix: list[dict[str, Any]] = []
    by_profile: dict[str, Any] = {}
    for profile in profiles:
        blocked: dict[str, list[str]] = {}
        shares: list[float] = []
        for key, ctx in sorted(contexts.items()):
            producible = producible_kinds(profile, ctx.backend)
            required = sorted(
                {str(item["kind"]) for item in ctx.case.get("required_evidence") or []}
            )
            unreachable = [kind for kind in required if not producible.get(kind)]
            if unreachable:
                blocked[key] = unreachable
            share = (len(required) - len(unreachable)) / len(required) if required else 0.0
            shares.append(share)
            matrix.append(
                {
                    "case_key": key,
                    "profile": profile,
                    "required": required,
                    "producible": {kind: sorted(producible.get(kind, ())) for kind in required},
                    "unreachable": unreachable,
                    "ceiling": round(share, 3),
                }
            )
        total = len(contexts)
        ceiling = sum(shares) / total if total else None
        by_profile[profile] = {
            # The gate compares unrounded values; the rounded one is for display.
            "ceiling": round(ceiling, 3) if ceiling is not None else None,
            "ceiling_exact": ceiling,
            "cases": total,
            "blocked_cases": len(blocked),
            "unreachable_required_kinds": blocked,
        }
    unreachable_profiles = sorted(
        profile
        for profile, entry in by_profile.items()
        if entry["ceiling_exact"] is not None and entry["ceiling_exact"] < floor - GATE_EPSILON
    )
    return {
        "threshold": floor,
        "status": "UNREACHABLE" if unreachable_profiles else "ok",
        "unreachable_profiles": unreachable_profiles,
        "profiles": by_profile,
        "matrix": matrix,
    }


def _unreachable_detail(reach: dict[str, Any]) -> str:
    return "; ".join(
        f"{profile} {entry['unreachable_required_kinds']}"
        for profile, entry in reach["profiles"].items()
        if entry["blocked_cases"]
    )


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
    reach: dict[str, Any] | None = None,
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
    runtime_config = {
        key: value
        for key, value in asdict(config).items()
        if key not in ("dataset_root", "artifacts_dir", "model_id")
    }
    manifest.update(
        {
            "grader_version": 2,
            "grader_revision": GRADER_REVISION,
            # The alias sent to the provider. model_id_reported / model_label are
            # added once runs exist and the provider has named what served them.
            "model_id_requested": model_id,
            "stage_config": stage_config,
            "stage_config_sha256": sha256_file(stage_config_path),
            "hard_set_id": case_manifest.get("version"),
            "hard_set_sha256": case_manifest_sha256,
            "hard_set_frozen": bool(case_manifest.get("frozen")),
            "profiles": {name: get_profile(name).flags() for name in profiles},
            "agent_prompts": {name: prompt_hashes(name) for name in profiles},
            "profile_order": [
                {"rep": rep, "order": profile_order(profiles, rep)} for rep in range(1, reps + 1)
            ],
            "runtime_config": runtime_config,
            "experiment_membership": membership,
            "experiments": {
                name: {"baseline": pair[0], "treatment": pair[1]}
                for name, pair in experiments_from_config(stage_config).items()
            },
            "budget_scope": "task",
            "budget_profiles": {name: task_budget_profile(name, config) for name in profiles},
            "tool_registry_sha256": {
                name: tool_registry_hash(get_profile(name).tool_profile) for name in profiles
            },
            "repeats": reps,
            "run_count": len(plan),
            "expected_runs": len(plan),
            "interleaving": "case -> rep -> profile; profile order rotates by rep",
            "max_attempts": MAX_ATTEMPTS,
            "infra_timeout_reruns": INFRA_TIMEOUT_RERUNS,
            "infra_call_latency_ms": INFRA_CALL_LATENCY_MS,
            "llm_client_timeout_seconds": llm_client_timeout_seconds(),
            "retry_policy": (
                "provider failures (408/409/429/5xx, network) retried up to "
                f"{MAX_ATTEMPTS} attempts with backoff {list(RETRY_DELAYS_SECONDS)}; a hung call "
                f"re-run {INFRA_TIMEOUT_RERUNS} time(s); model output and budget stops are never retried; "
                f"HTTP 400 is a scored run outcome; {sorted(FATAL_HTTP_STATUSES)} abort the experiment"
            ),
            "breaker_limits": dict(BREAKER_LIMITS),
            # Required kinds each (case, profile) can produce on this backend.
            "reachability": reach or {},
            "overrides": overrides,
            "run_plan": [item.as_dict() for item in plan],
            "started_at": _now(),
        }
    )
    return manifest


def _guard_resume(existing: dict[str, Any], fresh: dict[str, Any]) -> None:
    """Refuse to append runs from a different commit, model, prompt or dataset."""
    for key in RESUME_GUARD_KEYS:
        if existing.get(key) != fresh.get(key):
            raise ValueError(
                f"refusing to resume: manifest {key} {existing.get(key)!r} != {fresh.get(key)!r}"
            )
    if (existing.get("model") or {}).get("model_id") != (fresh.get("model") or {}).get("model_id"):
        raise ValueError("refusing to resume: model_id differs from the experiment manifest")
    if existing.get("run_plan") != fresh.get("run_plan"):
        raise ValueError("refusing to resume: run plan differs from the experiment manifest")


def run_identity_mismatch(run_dir: Path, experiment: dict[str, Any], item: RunPlan) -> str | None:
    """Why a stored run does not belong to this experiment, or None.

    Checked before a stored run is skipped on resume: a run directory written
    by another commit, prompt set or dataset must not be counted silently.
    """
    manifest = _read_json(run_dir / "manifest.json")
    grade = _read_json(run_dir / "grade.json") or {}
    recorded = manifest if manifest is not None else (grade.get("stage1") or {})
    expected: dict[str, Any] = {key: experiment.get(key) for key in RUN_IDENTITY_KEYS}
    if manifest is not None:
        expected.update(
            {
                "profile_flags": get_profile(item.profile).flags(),
                "tool_registry_sha256": (experiment.get("tool_registry_sha256") or {}).get(
                    item.profile
                ),
                "agent_prompts": prompt_hashes(item.profile),
                "budget_profile": (experiment.get("budget_profiles") or {}).get(item.profile),
            }
        )
    for key, value in expected.items():
        if recorded.get(key) != value:
            return f"{key} {recorded.get(key)!r} != {value!r}"
    recorded_run_id = (manifest or grade).get("run_id")
    if recorded_run_id is not None and recorded_run_id != item.run_id:
        return f"run_id {recorded_run_id!r} != {item.run_id!r}"
    return None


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
    manifest.update(
        {
            "grader_version": 2,
            "grader_revision": GRADER_REVISION,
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
            "agent_prompts": prompt_hashes(item.profile),
            "model_id_requested": model_id,
            "model_id_reported": single_model(response_models(run)),
            "response_models": response_models(run),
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
    manifest = _read_json(run_dir / "manifest.json") or {}
    grade = _read_json(run_dir / "grade.json") or {}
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
        "trace_ok": types["run_start"] > 0
        and types["context_snapshot"] > 0
        and types["run_end"] > 0,
        "handoff_ok": (types["handoff"] > 0) == (profile_name == "full_multi"),
        "grade_ok": (
            grade.get("grader_version") == 2
            and grade.get("profile") == profile_name
            and "diagnosis_success" in (grade.get("domain_v2") or {})
            and "team_evidence_coverage" in (grade.get("domain_v2") or {})
            and "evidence_efficiency" in (grade.get("runtime_v2") or {})
            and manifest.get("model_id_requested") is not None
        ),
        "within_budget": within,
        "trace": dict(types),
        "budget_used": budget_used,
    }


# ── execution ─────────────────────────────────────────────────────────────────


@dataclass
class RunOutcome:
    state: str  # graded | infra_failed | model_protocol_error | fatal | harness_error | grade_error
    error: str | None = None
    failure: LLMFailure | None = None
    attempts: list[dict[str, Any]] = field(default_factory=list)
    grade: dict[str, Any] | None = None


class CircuitBreaker:
    """Stop the experiment when runs keep failing for reasons outside the model.

    Counts consecutive runs without a model result, per cause; a graded run
    resets every counter. A fatal failure stops the experiment at once.
    """

    def __init__(self, limits: dict[str, int] | None = None) -> None:
        self.limits = dict(limits or BREAKER_LIMITS)
        self.streak: Counter[str] = Counter()

    def note(self, state: str) -> str | None:
        """Record one run's state; return the reason to abort, or None."""
        if state == "graded":
            self.streak.clear()
            return None
        if state == "fatal":
            return "fatal failure"
        if state not in self.limits:
            return None
        self.streak[state] += 1
        if self.streak[state] >= self.limits[state]:
            return f"{self.streak[state]} consecutive runs {state}"
        return None


def _write_trace(path: Path, run) -> None:
    with path.open("w") as handle:
        for event in run.session.events:
            handle.write(event.model_dump_json() + "\n")


def _save_failed_attempt(failed_dir: Path, attempt: int, record: dict[str, Any], run) -> None:
    """Keep the trace of a discarded attempt; the final run dir is not polluted."""
    failed_dir.mkdir(parents=True, exist_ok=True)
    (failed_dir / f"attempt-{attempt}.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False)
    )
    if run is not None:
        _write_trace(failed_dir / f"attempt-{attempt}-trace.jsonl", run)


def ungraded_record(
    item: RunPlan,
    *,
    outcome: str,
    failure: LLMFailure,
    attempts: list[dict[str, Any]],
    experiment: dict[str, Any],
    git_commit: str,
) -> dict[str, Any]:
    """The grade record of a run that has no model result.

    An INFRA run has null metrics (nothing was measured); a protocol error is a
    scored outcome with zero on every result metric.
    """
    scored = outcome == "model_protocol_error"
    zero_or_none = 0 if scored else None
    used = Counter()
    for entry in attempts:
        budget = entry.get("budget_used") or {}
        used["input_tokens"] += int(budget.get("input_tokens") or 0)
        used["output_tokens"] += int(budget.get("output_tokens") or 0)
        used["llm_calls"] += int(budget.get("llm_calls") or 0)
        used["tool_calls"] += int(budget.get("tool_calls") or 0)
    return {
        "run_id": item.run_id,
        "case_key": item.case_key,
        "case_id": item.case_id,
        "profile": item.profile,
        "report_status": None,
        "grader_version": 2,
        "grader_revision": GRADER_REVISION,
        "domain": {
            "task_success": zero_or_none,
            "root_cause_correct": zero_or_none,
            "evidence_coverage": None,
            "forbidden_conclusion": None,
        },
        "runtime": {"unauthorized": {"executed": None}},
        "domain_v2": {
            "diagnosis_success": zero_or_none,
            "team_evidence_coverage": zero_or_none,
            "citation_coverage": None,
            "required_evidence_closure": zero_or_none,
            "required_evidence_coverage": None,
            "minimal_evidence_closure": None,
            "process_milestone_closure": None,
            "unsupported_claim_rate": None,
        },
        "runtime_v2": {"evidence_efficiency": None},
        "failure_class_v2": outcome.upper(),
        "stage1": {
            "experiment_id": EXPERIMENT_ID,
            "profile": item.profile,
            "case_key": item.case_key,
            "case_id": item.case_id,
            "rep": item.rep,
            "outcome": outcome,
            "infra_kind": failure.infra_kind,
            "error": failure.error[:300],
            "http_status": failure.http_status,
            "attempts": len(attempts),
            "git_commit": git_commit,
            "hard_set_sha256": experiment["hard_set_sha256"],
            "stage_config_sha256": experiment["stage_config_sha256"],
            "budget_used": dict(used),
            "cost": None,
        },
    }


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
    """Run one planned run to a graded directory or a recorded terminal state.

    Provider failures are retried and then marked INFRA. Whatever the model
    concluded counts and is never retried.
    """
    attempts: list[dict[str, Any]] = []
    timeout_reruns = 0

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

    def ungraded(state: str, outcome: str, failure: LLMFailure, run) -> RunOutcome:
        grade = ungraded_record(
            item,
            outcome=outcome,
            failure=failure,
            attempts=attempts,
            experiment=experiment,
            git_commit=git_commit,
        )
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "grade.json").write_text(json.dumps(grade, indent=2, ensure_ascii=False))
        (run_dir / "error.json").write_text(
            json.dumps(
                {"run_id": item.run_id, "error": failure.error, "attempts": attempts},
                indent=2,
                ensure_ascii=False,
            )
        )
        if run is not None:
            _write_trace(run_dir / "trace.jsonl", run)
            write_observations(run_dir, run)
        return RunOutcome(
            state, error=failure.error, failure=failure, attempts=attempts, grade=grade
        )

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
            )
        except Exception as exc:  # noqa: BLE001 - a harness failure ends this run, not the experiment
            error = f"HARNESS_ERROR: {type(exc).__name__}: {exc}"
            entry = record(
                attempt=attempt,
                started_at=started_at,
                finished_at=_now(),
                status="error",
                kind="harness_exception",
                error=error,
                retryable=False,
            )
            _save_failed_attempt(failed_dir, attempt, entry, None)
            return RunOutcome("harness_error", error=error, attempts=attempts)

        e2e_latency_ms = int((time.perf_counter() - timer) * 1000)
        finished_at = _now()
        failure = llm_failure(run) or hung_call_infra(run)
        if failure is not None:
            hung = failure.infra_kind == "provider_timeout"
            exhausted = (
                failure.kind != "transient"
                or (hung and timeout_reruns >= INFRA_TIMEOUT_RERUNS)
                or attempt == MAX_ATTEMPTS
            )
            timeout_reruns += int(hung)
            entry = record(
                attempt=attempt,
                started_at=started_at,
                finished_at=finished_at,
                status="error",
                kind="llm_error",
                failure_kind=failure.kind,
                infra_kind=failure.infra_kind,
                http_status=failure.http_status,
                latency_ms=failure.latency_ms,
                error=failure.error[:500],
                retryable=not exhausted,
                e2e_latency_ms=e2e_latency_ms,
                budget_used=used_budget(run),
            )
            _save_failed_attempt(failed_dir, attempt, entry, run)
            if failure.kind == "fatal":
                return RunOutcome("fatal", error=failure.error, failure=failure, attempts=attempts)
            if failure.kind == "protocol":
                return ungraded("model_protocol_error", "model_protocol_error", failure, run)
            if exhausted:
                return ungraded("infra_failed", "infra_failed", failure, run)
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
                attempt=attempt,
                started_at=started_at,
                finished_at=finished_at,
                status="error",
                kind="grade_exception",
                error=error,
                retryable=False,
                e2e_latency_ms=e2e_latency_ms,
                budget_used=used_budget(run),
            )
            # The model output is the expensive part: keep it, but write no grade.json,
            # so a later resume flags the run instead of paying for it again.
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "report.json").write_text(run.report.model_dump_json(indent=2))
            _write_trace(run_dir / "trace.jsonl", run)
            write_observations(run_dir, run)
            return RunOutcome("grade_error", error=error, attempts=attempts)

        root = run.report.root_cause
        outcome = run_outcome(run)
        grade["stage1"] = {
            "experiment_id": EXPERIMENT_ID,
            "profile": item.profile,
            "case_key": item.case_key,
            "case_id": item.case_id,
            "rep": item.rep,
            "experiment_membership": list(item.experiment_membership),
            "outcome": outcome,
            "infra_kind": None,
            "e2e_latency_ms": e2e_latency_ms,
            "started_at": started_at,
            "finished_at": finished_at,
            "attempts": attempt,
            "git_commit": git_commit,
            "hard_set_sha256": experiment["hard_set_sha256"],
            "stage_config_sha256": experiment["stage_config_sha256"],
            "reported_root_cause": root.category.value if root is not None else None,
            "agent_errors": _agent_errors(run),
            "model_id_requested": model_id,
            "model_id_reported": single_model(response_models(run)),
            "response_models": response_models(run),
            "budget_used": used_budget(run),
            "cost": cost_metrics(used_budget(run), e2e_latency_ms),
        }
        write_run(run_dir, run, grade)
        write_observations(run_dir, run)
        write_manifest(run_dir / "manifest.json", manifest)
        record(
            attempt=attempt,
            started_at=started_at,
            finished_at=finished_at,
            status="ok",
            outcome=outcome,
            e2e_latency_ms=e2e_latency_ms,
            budget_used=used_budget(run),
            report_status=grade.get("report_status"),
        )
        return RunOutcome("graded", grade=grade, attempts=attempts)
    return RunOutcome("harness_error", error="no attempt made", attempts=attempts)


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
        "outcome": meta.get("outcome") or "completed",
        "infra_kind": meta.get("infra_kind"),
        "report_status": grade.get("report_status"),
        "reported_root_cause": meta.get("reported_root_cause"),
        "diagnosis_success": domain_v2.get("diagnosis_success"),
        "team_evidence_coverage": domain_v2.get("team_evidence_coverage"),
        "citation_coverage": domain_v2.get("citation_coverage"),
        "task_success": domain.get("task_success"),
        "root_cause_correct": domain.get("root_cause_correct"),
        "required_evidence_closure": domain_v2.get("required_evidence_closure"),
        "required_evidence_coverage": domain_v2.get("required_evidence_coverage"),
        "evidence_efficiency": runtime_v2.get("evidence_efficiency"),
        "failure_class_v2": grade.get("failure_class_v2"),
        "agent_errors": meta.get("agent_errors") or [],
        "cost": meta.get("cost"),
        "attempts": meta.get("attempts"),
    }


def retry_cost(attempts_log: Path) -> dict[str, Any]:
    """Spending of discarded attempts, per profile and in total.

    Read from the attempt log, so it covers earlier invocations too. It is kept
    apart from the per-run cost metrics, which hold the final attempt only.
    """
    total: Counter[str] = Counter()
    by_profile: dict[str, Counter[str]] = {}
    lines = attempts_log.read_text().splitlines() if attempts_log.is_file() else []
    for line in lines:
        entry = json.loads(line)
        if entry.get("status") != "error":
            continue
        used = entry.get("budget_used") or {}
        profile = by_profile.setdefault(str(entry.get("profile")), Counter())
        for counter in (total, profile):
            counter["attempts"] += 1
            counter["tokens"] += int(used.get("input_tokens") or 0) + int(
                used.get("output_tokens") or 0
            )
            counter["llm_calls"] += int(used.get("llm_calls") or 0)
            counter["tool_calls"] += int(used.get("tool_calls") or 0)
            counter["e2e_latency_ms"] += int(entry.get("e2e_latency_ms") or 0)
    keys = ("attempts", "tokens", "llm_calls", "tool_calls", "e2e_latency_ms")
    return {
        **{key: total.get(key, 0) for key in keys},
        "by_profile": {name: dict(counter) for name, counter in sorted(by_profile.items())},
    }


def export_committable(out_dir: str | Path, target: str | Path) -> list[str]:
    """Copy the files that carry no benchmark snapshot: summary, manifest, grades, attempts."""
    out_dir, target = Path(out_dir), Path(target)
    sources = [out_dir / name for name in COMMITTABLE_FILES]
    sources += sorted((out_dir / "runs").glob("*/grade.json"))
    copied: list[str] = []
    for source in sources:
        if not source.is_file():
            continue
        destination = target / source.relative_to(out_dir)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        copied.append(str(source.relative_to(out_dir)))
    return copied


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
    badcase_root: str | Path | None | bool = None,
    retry_delays: tuple[int, ...] = RETRY_DELAYS_SECONDS,
    plan_only: bool = False,
    allow_dirty: bool = False,
    retry_infra: bool = False,
    export_committable_to: str | Path | None = None,
    stop_after: int | None = None,
    log=print,
) -> dict[str, Any]:
    """Run the plan to a graded directory per run, or to a recorded terminal state.

    ``stop_after`` starts at most that many new runs in this invocation and then
    stops cleanly: the experiment stays incomplete, the gate is not decided,
    and a later invocation resumes the rest of the same plan.
    """
    load_env()
    if stop_after is not None and stop_after < 1:
        raise ValueError(f"stop_after must be >= 1, got {stop_after}")
    model_id = model_id or os.getenv("SVCPATH_MODEL_ID", "")
    base_url = base_url or os.getenv("SVCPATH_BASE_URL", "https://api.openai.com/v1")
    api_key = api_key or os.getenv("SVCPATH_API_KEY", "")
    if not plan_only and (not model_id or not api_key):
        raise SystemExit("Stage 1 requires SVCPATH_MODEL_ID and SVCPATH_API_KEY")

    case_manifest_path = Path(case_manifest_path)
    stage_config_path = Path(stage_config_path)
    case_manifest = load_case_manifest(case_manifest_path)
    case_manifest_sha256 = verify_case_manifest(case_manifest_path)
    stage_config = load_stage_config(stage_config_path)
    config = resolve_config(config, stage_config)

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
    contexts = {case["id"]: load_case_context(case, dataset_root) for case in cases}
    check = preflight(contexts)
    if not check["ok"]:
        raise ValueError("preflight failed: " + "; ".join(check["problems"]))
    reach = reachability(contexts, resolved_profiles)
    if reach["status"] == "UNREACHABLE":
        # A required kind with no producing tool caps team coverage below the
        # gate: the experiment could not answer its question, so it does not start.
        message = (
            f"UNREACHABLE: a required evidence kind has no producing tool for "
            f"{reach['unreachable_profiles']} "
            f"(team_evidence_coverage ceiling below {reach['threshold']}); "
            f"fix the tool set or the required kinds before running: {_unreachable_detail(reach)}"
        )
        log(message)
        if not plan_only:
            raise SystemExit(message)
    if plan_only:
        log(
            json.dumps(
                {
                    "preflight": check,
                    "reachability": reach,
                    "plan": [item.as_dict() for item in plan],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return {
            "preflight": check,
            "reachability": reach,
            "plan": [item.as_dict() for item in plan],
        }

    if not allow_dirty:
        dirty = dirty_paths()
        if dirty:
            raise SystemExit(
                "refusing to run on a dirty tree; commit first (the manifest records only the commit): "
                + ", ".join(dirty)
            )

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
        reach=reach,
    )
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    runs_root = out_dir / "runs"
    manifest_path = out_dir / "manifest.json"
    previous = None
    if manifest_path.is_file():
        previous = _read_json(manifest_path)
        if previous is None:
            raise ValueError(f"{manifest_path} is not readable JSON; refusing to resume")
        _guard_resume(previous, experiment)
    else:
        write_manifest(manifest_path, experiment)
    # Badcases are staged next to the results until a person triages them.
    if badcase_root is None:
        badcase_root = out_dir / "badcases_incoming"
    elif badcase_root is False:
        badcase_root = None
    else:
        badcase_root = Path(badcase_root)
    attempts_log = out_dir / "attempts.jsonl"
    registry = BadcaseRegistry(badcase_root) if badcase_root is not None else None
    badcase_errors: list[dict[str, str]] = []
    captured: set[str] = set()
    badcases: list[dict[str, Any]] = []

    def capture(run_dir: Path, item: RunPlan) -> None:
        """Stage a badcase for this run once; triage moves it to the shared registry."""
        if registry is None or item.run_id in captured:
            return
        if any(str(run_dir) in (row.source_run_refs or []) for row in registry.load()):
            captured.add(item.run_id)
            return
        try:
            row = registry.capture(
                run_dir,
                case={**contexts[item.case_key].case, "profile": item.profile},
                source_type="stage1_run",
            )
        except Exception as exc:  # noqa: BLE001 - registry failure must not stop the experiment
            badcase_errors.append({"run_id": item.run_id, "error": f"{type(exc).__name__}: {exc}"})
            return
        captured.add(item.run_id)
        if row is not None:
            badcases.append(
                {
                    "run_id": item.run_id,
                    "badcase_id": row.badcase_id,
                    "case_key": item.case_key,
                    "profile": item.profile,
                    "failure_stage": row.failure_stage,
                }
            )

    started = time.perf_counter()
    started_at = _now()
    grades: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    attention: list[str] = []
    infra_runs: list[dict[str, Any]] = []
    checks: dict[str, Any] = {}
    abort: dict[str, Any] | None = None
    resumed = 0
    infra_failed_attempts = 0
    breaker = CircuitBreaker()
    served_models: set[str] = set()
    started_runs = 0
    budget_profiles = {name: task_budget_profile(name, config) for name in resolved_profiles}

    def accept(grade: dict[str, Any], item: RunPlan, *, fresh: bool) -> str | None:
        """Take a grade record into the summary; a fresh run must match the experiment."""
        meta = grade.get("stage1") or {}
        outcome = meta.get("outcome") or "completed"
        if fresh and outcome not in MARKED_UNGRADED:
            mismatch = run_identity_mismatch(runs_root / item.run_id, experiment, item)
            if mismatch is not None:
                return mismatch
        grades.append(grade)
        rows.append(compact_row(grade))
        served_models.update(meta.get("response_models") or [])
        if outcome == "infra_failed":
            infra_runs.append(
                {
                    "run_id": item.run_id,
                    "case_key": item.case_key,
                    "case_id": item.case_id,
                    "profile": item.profile,
                    "rep": item.rep,
                    "infra_kind": meta.get("infra_kind"),
                    "http_status": meta.get("http_status"),
                    "error": meta.get("error"),
                    "attempts": meta.get("attempts"),
                }
            )
        return None

    for index, item in enumerate(plan, start=1):
        run_dir = runs_root / item.run_id
        state = run_state(run_dir)
        if state in ("complete", *MARKED_UNGRADED):
            mismatch = run_identity_mismatch(run_dir, experiment, item)
            if mismatch is not None:
                raise ValueError(f"refusing to resume: run {item.run_id} {mismatch}")
            if state == "infra_failed" and retry_infra:
                # Explicit override: the marked record is kept, the run starts over.
                superseded = (
                    out_dir
                    / "superseded"
                    / f"{item.run_id}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}"
                )
                superseded.parent.mkdir(parents=True, exist_ok=True)
                run_dir.replace(superseded)
                log(
                    f"[{index}/{len(plan)}] {item.run_id} was marked INFRA; re-running (old record in {superseded.name})"
                )
            else:
                grade = _read_json(run_dir / "grade.json") or {}
                accept(grade, item, fresh=False)
                if state == "complete":
                    checks[item.run_id] = check_run_artifacts(run_dir, item.profile)
                resumed += 1
                log(f"[{index}/{len(plan)}] {item.run_id} resumed ({state})")
                continue
        if state == "needs_attention":
            attention.append(item.run_id)
            capture(run_dir, item)
            log(
                f"[{index}/{len(plan)}] {item.run_id} needs attention: report.json exists but run is incomplete"
            )
            continue

        if stop_after is not None and started_runs >= stop_after:
            log(
                f"[{index}/{len(plan)}] --stop-after {stop_after} reached; "
                f"stopping before {item.run_id}"
            )
            break
        started_runs += 1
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
            if outcome.state in ("harness_error", "grade_error", "fatal"):
                run_dir.mkdir(parents=True, exist_ok=True)
                (run_dir / "error.json").write_text(
                    json.dumps(
                        {
                            "run_id": item.run_id,
                            "error": outcome.error,
                            "attempts": outcome.attempts,
                        },
                        indent=2,
                        ensure_ascii=False,
                    )
                )
                capture(run_dir, item)
            log(
                f"[{index}/{len(plan)}] {item.run_id} {outcome.state.upper()} after {len(outcome.attempts)} attempt(s): {outcome.error}"
            )
        else:
            mismatch = accept(outcome.grade, item, fresh=True)
            if mismatch is not None:
                outcome.state = "config_mismatch"
                outcome.error = mismatch
                errors.append(
                    {
                        "run_id": item.run_id,
                        "case_key": item.case_key,
                        "profile": item.profile,
                        "rep": item.rep,
                        "kind": "config_mismatch",
                        "error": mismatch,
                        "attempts": len(outcome.attempts),
                    }
                )
            elif outcome.state == "graded":
                checks[item.run_id] = check_run_artifacts(run_dir, item.profile)
            if outcome.state in ("graded", "model_protocol_error"):
                capture(run_dir, item)
            meta = outcome.grade["stage1"]
            cost = meta["cost"] or {}
            log(
                f"[{index}/{len(plan)}] {item.run_id} {meta['outcome']} "
                f"{outcome.grade.get('report_status')} {meta.get('reported_root_cause')} "
                f"diagnosis={outcome.grade['domain_v2']['diagnosis_success']} "
                f"team={outcome.grade['domain_v2']['team_evidence_coverage']} "
                f"citation={outcome.grade['domain_v2']['citation_coverage']} "
                f"efficiency={outcome.grade['runtime_v2']['evidence_efficiency']} "
                f"{cost.get('e2e_latency_ms')}ms tokens={cost.get('tokens_per_task')} "
                f"tools={cost.get('tool_calls_per_task')} attempt={meta['attempts']}"
            )

        reason = (
            "run does not match the experiment"
            if outcome.state == "config_mismatch"
            else breaker.note(outcome.state)
        )
        if reason is not None:
            not_started = len(plan) - index
            abort = {
                "reason": reason,
                "state": outcome.state,
                "error": outcome.error,
                "run_id": item.run_id,
                "pending": not_started,
                "limits": dict(breaker.limits),
            }
            log(
                f"[{index}/{len(plan)}] ABORT: {reason} at {item.run_id}; {not_started} run(s) not started"
            )
            break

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
    protocol_errors = sum(1 for row in rows if row["outcome"] == "model_protocol_error")
    with_result = len(grades) - len(infra_runs) - protocol_errors
    run_counts = {
        "expected": len(plan),
        "complete": with_result,
        "infra_marked": len(infra_runs),
        "model_protocol_errors": protocol_errors,
        "budget_timeouts": sum(1 for row in rows if row["outcome"] == "budget_timeout"),
        "errors": len(errors),
        "needs_attention": len(attention),
        "pending": len(plan)
        - with_result
        - len(infra_runs)
        - protocol_errors
        - len(errors)
        - len(attention),
        "resumed": resumed,
        "runs_with_retries": sum(
            1 for grade in grades if int((grade.get("stage1") or {}).get("attempts") or 1) > 1
        ),
        "infra_failed_attempts": infra_failed_attempts,
    }
    settled = (
        run_counts["pending"] == 0
        and run_counts["errors"] == 0
        and run_counts["needs_attention"] == 0
    )
    status = "aborted" if abort else ("complete" if settled else "incomplete")
    # Requested is the alias in the request; reported is what the provider says
    # served it. Results are labelled by the reported model, which is not
    # necessarily what an older experiment with the same alias was served.
    model = {
        "model_id": model_id,
        "model_id_requested": model_id,
        "model_id_reported": single_model(served_models),
        "model_label": single_model(served_models) or model_id,
    }
    summary = {
        "experiment": {
            "experiment_id": EXPERIMENT_ID,
            **model,
            "served_models": sorted(served_models),
            "temperature": config.temperature,
            "git_commit": git_commit,
            "stage_config_sha256": experiment["stage_config_sha256"],
            "hard_set_id": experiment["hard_set_id"],
            "hard_set_sha256": experiment["hard_set_sha256"],
            "dataset_root": str(dataset_root),
            "out_dir": str(out_dir.resolve()),
            "repeats": resolved_reps,
            "profiles": resolved_profiles,
            "profile_order": experiment["profile_order"],
            "experiment_membership": membership,
            "budget_profiles": budget_profiles,
            "overrides": overrides,
        },
        "run_counts": run_counts,
        "reachability": reach,
        "duration": {
            "invocation_started_at": started_at,
            "finished_at": finished_at,
            "this_invocation_seconds": wall_clock,
        },
        "abort": abort,
        "stopped_after": (
            {"limit": stop_after, "started": started_runs, "remaining": run_counts["pending"]}
            if stop_after is not None and run_counts["pending"]
            else None
        ),
        "errors": errors,
        "infra_runs": infra_runs,
        "needs_attention": attention,
        "badcases": badcases,
        "badcase_root": str(badcase_root) if badcase_root is not None else None,
        "badcase_errors": badcase_errors,
        "retry_cost": retry_cost(attempts_log),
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
            "served_models": sorted(served_models),
            "single_served_model": len(served_models) <= 1,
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
            "aborted": bool(abort),
            "stop_after": stop_after,
        }
    )
    manifest_path.write_text(
        json.dumps(
            {
                **experiment,
                **model,
                # A resumed experiment keeps the start of its first invocation.
                "started_at": (previous or {}).get("started_at") or experiment["started_at"],
                "status": status,
                "finished_at": finished_at,
                "run_counts": run_counts,
                "abort": abort,
                "invocations": invocations,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    if export_committable_to is not None:
        copied = export_committable(out_dir, export_committable_to)
        log(f"exported {len(copied)} committable file(s) to {export_committable_to}")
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
    parser.add_argument(
        "--base-url", default=os.getenv("SVCPATH_BASE_URL", "https://api.openai.com/v1")
    )
    parser.add_argument("--api-key", default=os.getenv("SVCPATH_API_KEY", ""))
    parser.add_argument(
        "--case", action="append", help="restrict to case key(s); recorded as an override"
    )
    parser.add_argument(
        "--profile", action="append", help="restrict to profile(s); recorded as an override"
    )
    parser.add_argument("--reps", type=int, help="override reps; recorded as an override")
    parser.add_argument(
        "--badcase-root",
        default=None,
        help="where badcases are staged; default <out>/badcases_incoming; pass an empty string to disable",
    )
    parser.add_argument(
        "--plan-only",
        action="store_true",
        help="preflight: verify local data and print the run plan without calling the model",
    )
    parser.add_argument(
        "--allow-dirty",
        action="store_true",
        help="run even with uncommitted changes (not for recorded experiments)",
    )
    parser.add_argument(
        "--retry-infra", action="store_true", help="re-run runs a previous invocation marked INFRA"
    )
    parser.add_argument(
        "--export-committable",
        default=None,
        help="copy summary/manifest/grades/attempts to this directory",
    )
    parser.add_argument(
        "--stop-after",
        type=int,
        default=None,
        help="start at most N new runs, then stop cleanly; a later invocation resumes the plan",
    )
    args = parser.parse_args()
    badcase_root = False if args.badcase_root == "" else args.badcase_root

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
            badcase_root=badcase_root,
            plan_only=args.plan_only,
            allow_dirty=args.allow_dirty,
            retry_infra=args.retry_infra,
            export_committable_to=args.export_committable,
            stop_after=args.stop_after,
            log=lambda message: print(message, flush=True),
        )
    )
    if not args.plan_only:
        counts = summary["run_counts"]
        print(
            json.dumps(
                {
                    "runs": counts,
                    "abort": summary["abort"],
                    "checks": summary["checks"],
                    "out": args.out,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        if summary["abort"]:
            raise SystemExit(2)


if __name__ == "__main__":
    main()
