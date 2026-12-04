"""24-run evaluation runner (6 cases x 3 multi + 2 cases x 3 single)."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
from pathlib import Path
from typing import Any

from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.eval.badcase import BadcaseRegistry
from svc_pathfinder.eval.grader import aggregate_case, grade_run
from svc_pathfinder.eval.manifest import build_manifest, sha256_text, write_manifest
from svc_pathfinder.eval.summary_md import render_summary
from svc_pathfinder.llm import OpenAICompatibleClient
from svc_pathfinder.orchestrator.coordinator import Coordinator, CoordinatorRun
from svc_pathfinder.orchestrator.report import build_report
from svc_pathfinder.orchestrator.verifier import Verdict, rank_finding, verify
from svc_pathfinder.runtime.loop import AgentLoop
from svc_pathfinder.runtime.memory import SessionMemory
from svc_pathfinder.runtime.profiles import Profile, get_profile
from svc_pathfinder.runtime.schema import (
    EvidenceKind,
    HandoffPacket,
    Provenance,
    ReportStatus,
    ResourceRef,
    RouteDecision,
    SpecialistTask,
)
from svc_pathfinder.specialists.backend_workload import SYSTEM_PROMPT as BACKEND_PROMPT
from svc_pathfinder.specialists.dns_network import SYSTEM_PROMPT as DNS_PROMPT
from svc_pathfinder.specialists.service_config import SYSTEM_PROMPT as SERVICE_PROMPT
from svc_pathfinder.specialists.single_agent import SingleAgent
from svc_pathfinder.specialists.vanilla_agent import VanillaAgent
from svc_pathfinder.tools.backends.cloudopsbench import CloudOpsBenchBackend
from svc_pathfinder.tools.registry import build_registry


def load_case_manifest(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text())


def _git_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except Exception:
        return "unknown"


def _prompt_hashes() -> dict[str, str]:
    return {
        "service_config": sha256_text(SERVICE_PROMPT),
        "backend_workload": sha256_text(BACKEND_PROMPT),
        "dns_network": sha256_text(DNS_PROMPT),
    }


def build_task(
    case: dict[str, Any], metadata: dict[str, Any], target_port: int | None = None
) -> SpecialistTask:
    symptom = metadata.get("query") or case.get("query") or "service unreachable"
    namespace = metadata.get("namespace") or case["namespace"]
    target = ResourceRef(kind="Service", namespace=namespace, name=case["target_service"])
    return SpecialistTask(
        incident_id=f"{case['case_id']}",
        namespace=namespace,
        symptom=symptom,
        target=target,
        target_port=target_port,
        handoff=HandoffPacket(
            objective=symptom,
            context_digest=f"objective: {symptom}; target: {namespace}/{case['target_service']}",
            token_estimate=16,
        ),
    )


def _supporting_kinds(case: dict[str, Any]) -> set[EvidenceKind]:
    valid = {kind.value for kind in EvidenceKind}
    return {
        EvidenceKind(item["kind"])
        for item in case.get("required_evidence", [])
        if item.get("kind") in valid
    }


def build_backend(dataset_root: str | Path, case_id: str) -> CloudOpsBenchBackend:
    case_dir = Path(dataset_root) / "benchmark" / case_id
    missing = [
        str(p)
        for p in (case_dir / "tool_cache.json", Path(dataset_root) / "process-label" / case_id / "milestone.json")
        if not p.is_file()
    ]
    if missing:
        raise FileNotFoundError(
            "missing pilot data (raw snapshots are local-only): " + ", ".join(missing)
        )
    return CloudOpsBenchBackend(case_dir, case_id)


def _client(base_url: str, api_key: str, model: str, config: RuntimeConfig):
    return OpenAICompatibleClient(
        base_url=base_url,
        api_key=api_key,
        model=model,
        temperature=config.temperature,
        max_tokens=config.max_output_tokens,
    )


async def run_multi(
    *,
    task: SpecialistTask,
    backend: CloudOpsBenchBackend,
    client,
    config: RuntimeConfig,
    run_id: str,
    supporting_kinds: set[EvidenceKind] | None = None,
    profile: Profile | None = None,
) -> CoordinatorRun:
    active = profile or get_profile("full_multi")
    coordinator = Coordinator(
        llm=client,
        backend=backend,
        registry=build_registry(active.tool_profile),
        config=config,
        extra_supporting_kinds=supporting_kinds,
        profile=active,
    )
    provenance = Provenance(
        case_id=task.incident_id,
        run_id=run_id,
        tool_backend="cloudopsbench-snapshot",
        model_id=getattr(client, "model", "unknown"),
        prompt_hashes=_prompt_hashes(),
        dataset_commit="a38ef39616e1d1dfaa497948eb140ce5d58223cc",
    )
    return await coordinator.run(task, provenance)


async def run_single(
    *,
    task: SpecialistTask,
    backend: CloudOpsBenchBackend,
    client,
    config: RuntimeConfig,
    run_id: str,
    supporting_kinds: set[EvidenceKind] | None = None,
    profile: Profile | None = None,
    agent_cls=None,
) -> CoordinatorRun:
    session = SessionMemory()
    active = profile or get_profile("enhanced_single")
    agent_cls = agent_cls or SingleAgent
    loop = AgentLoop(
        llm=client,
        backend=backend,
        registry=build_registry(active.tool_profile),
        config=config,
        session=session,
        profile=active,
    )
    result = await agent_cls(loop).run(task)
    if active.verifier_enabled:
        verdict = verify([result])
    else:
        findings = list(result.findings)
        top = max(findings, key=rank_finding) if findings else None
        verdict = Verdict(
            status=(
                ReportStatus.CONFIRMED if top is not None else ReportStatus.INSUFFICIENT_EVIDENCE
            ),
            top_finding=top,
        )
    provenance = Provenance(
        case_id=task.incident_id,
        run_id=run_id,
        tool_backend="cloudopsbench-snapshot",
        model_id=getattr(client, "model", "unknown"),
        prompt_hashes=_prompt_hashes(),
        dataset_commit="a38ef39616e1d1dfaa497948eb140ce5d58223cc",
    )
    report = build_report(
        task=task,
        results=[result],
        verdict=verdict,
        provenance=provenance,
        supporting_kinds=supporting_kinds,
    )
    return CoordinatorRun(
        report=report,
        results=[result],
        verdict=verdict,
        route=RouteDecision(route="direct", reason=f"single-agent profile {active.name.value}"),
        session=session,
        task_budget_used=result.budget_used,
    )


async def run_vanilla(
    *,
    task: SpecialistTask,
    backend: CloudOpsBenchBackend,
    client,
    config: RuntimeConfig,
    run_id: str,
    supporting_kinds: set[EvidenceKind] | None = None,
) -> CoordinatorRun:
    return await run_single(
        task=task,
        backend=backend,
        client=client,
        config=config,
        run_id=run_id,
        supporting_kinds=supporting_kinds,
        profile=get_profile("vanilla"),
        agent_cls=VanillaAgent,
    )


async def run_profile(
    profile_name: str,
    *,
    task: SpecialistTask,
    backend: CloudOpsBenchBackend,
    client,
    config: RuntimeConfig,
    run_id: str,
) -> CoordinatorRun:
    """V2 entry point. The report cites only evidence the findings cite.

    Unlike ``run_experiment`` (the frozen v1.4 pipeline) this never forwards the
    case manifest's evidence kinds into report building.
    """
    profile = get_profile(profile_name)
    if profile.agent_mode == "multi":
        return await run_multi(
            task=task,
            backend=backend,
            client=client,
            config=config,
            run_id=run_id,
            profile=profile,
        )
    if profile.name.value == "vanilla":
        return await run_vanilla(
            task=task,
            backend=backend,
            client=client,
            config=config,
            run_id=run_id,
        )
    return await run_single(
        task=task,
        backend=backend,
        client=client,
        config=config,
        run_id=run_id,
        profile=profile,
    )


def write_run(run_dir: Path, run: CoordinatorRun, grade: dict[str, Any]) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "report.json").write_text(run.report.model_dump_json(indent=2))
    (run_dir / "grade.json").write_text(json.dumps(grade, indent=2, ensure_ascii=False))
    with (run_dir / "trace.jsonl").open("w") as handle:
        for event in run.session.events:
            handle.write(event.model_dump_json() + "\n")


def write_observations(run_dir: Path, run: CoordinatorRun) -> None:
    """Persist executed tool output text so a run can be re-graded offline."""
    with (run_dir / "observations.jsonl").open("w") as handle:
        for result in run.results:
            for observation in result.observations:
                handle.write(observation.model_dump_json() + "\n")


def task_budget_profile(profile_name: str, config: RuntimeConfig) -> dict[str, int | str]:
    """The task-scoped budget: one pool per run, shared by all of its agents."""
    profile = get_profile(profile_name)
    return {
        "scope": "task",
        "input_tokens": profile.max_total_input_tokens,
        "output_tokens": profile.max_total_output_tokens,
        "tool_calls": profile.max_tool_calls,
        "wall_clock_seconds": config.wall_clock_seconds,
    }


def used_budget(run: CoordinatorRun) -> dict[str, int]:
    """Total task consumption; multi runs read the Coordinator-owned shared budget."""
    used = run.task_budget_used
    if used is None:
        results = run.results
        return {
            "input_tokens": sum(result.budget_used.input_tokens for result in results),
            "output_tokens": sum(result.budget_used.output_tokens for result in results),
            "llm_calls": sum(result.budget_used.llm_calls for result in results),
            "tool_calls": sum(result.budget_used.tool_calls for result in results),
            "wall_clock_ms": max((result.budget_used.wall_clock_ms for result in results), default=0),
        }
    return {
        "input_tokens": used.input_tokens,
        "output_tokens": used.output_tokens,
        "llm_calls": used.llm_calls,
        "tool_calls": used.tool_calls,
        "wall_clock_ms": used.wall_clock_ms,
    }


async def run_experiment(
    *,
    experiment_id: str,
    dataset_root: str | Path,
    case_manifest_path: str | Path,
    out_dir: str | Path,
    model_id: str,
    base_url: str,
    api_key: str,
    config: RuntimeConfig | None = None,
    reps: int = 3,
    only_case: str | None = None,
    architecture: str = "both",
) -> dict[str, Any]:
    config = config or RuntimeConfig()
    manifest_doc = load_case_manifest(case_manifest_path)
    cases = manifest_doc["cases"]
    if only_case:
        cases = [c for c in cases if c["id"] == only_case]
    single_subset = set(manifest_doc.get("single_agent_subset") or [])
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest = build_manifest(
        experiment_id=experiment_id,
        model_id=model_id,
        config=config,
        case_manifest_path=case_manifest_path,
        dataset_root=dataset_root,
        case_ids=[c["case_id"] for c in cases],
        fixtures=[],
        git_commit=_git_commit(),
    )
    write_manifest(out_dir / "manifest.json", manifest)

    badcases = BadcaseRegistry()
    grades: list[dict[str, Any]] = []
    for case in cases:
        metadata = json.loads(
            (Path(dataset_root) / "benchmark" / case["case_id"] / "metadata.json").read_text()
        )
        backend = build_backend(dataset_root, case["case_id"])
        service = backend.get_service(
            metadata.get("namespace", case["namespace"]), case["target_service"]
        )
        target_port = (service.get("ports") or [{}])[0].get("port")
        task = build_task(case, metadata, target_port=target_port)
        kinds = _supporting_kinds(case)

        for rep in range(1, reps + 1):
            run_id = f"multi-{case['id'].lower()}-r{rep}"
            run_dir = out_dir / "runs" / run_id
            client = _client(base_url, api_key, model_id, config)
            try:
                run = await run_multi(
                    task=task,
                    backend=backend,
                    client=client,
                    config=config,
                    run_id=run_id,
                    supporting_kinds=kinds,
                )
                grade = grade_run(run, case, run_id=run_id, architecture="multi")
                write_run(run_dir, run, grade)
                if grade["domain"]["task_success"] == 0:
                    badcases.capture(run_dir, case=case)
                grades.append(grade)
            except Exception as exc:
                run_dir.mkdir(parents=True, exist_ok=True)
                (run_dir / "error.json").write_text(
                    json.dumps({"run_id": run_id, "error": str(exc)}, ensure_ascii=False)
                )
                badcases.capture(run_dir, case=case)
                raise

        if architecture in ("both", "single") and case["id"] in single_subset:
            for rep in range(1, reps + 1):
                run_id = f"single-{case['id'].lower()}-r{rep}"
                run_dir = out_dir / "runs" / run_id
                client = _client(base_url, api_key, model_id, config)
                try:
                    run = await run_single(
                        task=task,
                        backend=backend,
                        client=client,
                        config=config,
                        run_id=run_id,
                        supporting_kinds=kinds,
                    )
                    grade = grade_run(run, case, run_id=run_id, architecture="single")
                    write_run(run_dir, run, grade)
                    if grade["domain"]["task_success"] == 0:
                        badcases.capture(run_dir, case=case)
                    grades.append(grade)
                except Exception as exc:
                    run_dir.mkdir(parents=True, exist_ok=True)
                    (run_dir / "error.json").write_text(
                        json.dumps({"run_id": run_id, "error": str(exc)}, ensure_ascii=False)
                    )
                    badcases.capture(run_dir, case=case)
                    raise

    by_case: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for grade in grades:
        by_case.setdefault((grade["case_key"], grade["architecture"]), []).append(grade)
    summary = {
        "experiment_id": experiment_id,
        "model_id": model_id,
        "runs": len(grades),
        "cases": [
            {
                "case_key": key,
                "architecture": arch,
                **aggregate_case(items),
            }
            for (key, arch), items in sorted(by_case.items())
        ],
        "runs_detail": grades,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    (out_dir / "summary.md").write_text(render_summary(summary), encoding="utf-8")
    return summary


def load_env(path: str | Path = ".env") -> None:
    """Minimal .env loader for SVCPATH_* values; never overrides the environment."""
    p = Path(path)
    if not p.is_file():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("SVCPATH_"):
            os.environ.setdefault(key, value.strip().strip('"').strip("'"))


def main() -> None:
    load_env()
    parser = argparse.ArgumentParser(description="Run the SvcPathfinder pilot evaluation.")
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--dataset-root", default=os.getenv("SVCPATH_DATASET_ROOT", "refs/Cloud-OpsBench-pilot"))
    parser.add_argument(
        "--case-manifest",
        default=str(Path(__file__).parent / "cases" / "pilot.json"),
    )
    parser.add_argument("--out", default=None)
    parser.add_argument("--model-id", default=os.getenv("SVCPATH_MODEL_ID", ""))
    parser.add_argument("--base-url", default=os.getenv("SVCPATH_BASE_URL", "https://api.openai.com/v1"))
    parser.add_argument("--api-key", default=os.getenv("SVCPATH_API_KEY", ""))
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--case", default=None)
    parser.add_argument("--architecture", choices=["both", "multi", "single"], default="both")
    args = parser.parse_args()

    if not args.model_id:
        raise SystemExit("--model-id or SVCPATH_MODEL_ID is required")
    if not args.api_key:
        raise SystemExit("--api-key or SVCPATH_API_KEY is required")

    out = args.out or f"eval/results/{args.experiment_id}"
    summary = asyncio.run(
        run_experiment(
            experiment_id=args.experiment_id,
            dataset_root=args.dataset_root,
            case_manifest_path=args.case_manifest,
            out_dir=out,
            model_id=args.model_id,
            base_url=args.base_url,
            api_key=args.api_key,
            reps=args.reps,
            only_case=args.case,
            architecture=args.architecture,
        )
    )
    print(json.dumps({"runs": summary["runs"], "out": out}, ensure_ascii=False))


if __name__ == "__main__":
    main()
