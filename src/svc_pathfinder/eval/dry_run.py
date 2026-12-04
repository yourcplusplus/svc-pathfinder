"""One-case, three-profile Stage 1 dry run.

Not part of the 72-run Stage 1 experiment. Saves report/grade/trace/manifest
and explicit profile/budget/manifest/trace/grader checks.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from svc_pathfinder.config import RuntimeConfig
from svc_pathfinder.eval.grader_v2 import find_milestone, grade_run_v2
from svc_pathfinder.eval.manifest import build_manifest, write_manifest
from svc_pathfinder.eval.runner import (
    _client,
    _git_commit,
    _supporting_kinds,
    build_backend,
    build_task,
    load_case_manifest,
    load_env,
    run_profile,
    write_run,
)
from svc_pathfinder.runtime.profiles import get_profile

CASE_MANIFEST = Path("src/svc_pathfinder/eval/cases/pilot.json")
DATASET_ROOT = Path("/home/haoliang26/projects/refs/Cloud-OpsBench-pilot")
PROFILES = ("vanilla", "enhanced_single", "full_multi")


def _write_observations(run_dir: Path, run) -> None:
    with (run_dir / "observations.jsonl").open("w") as handle:
        for result in run.results:
            for observation in result.observations:
                handle.write(observation.model_dump_json() + "\n")


def _task_budget_profile(profile_name: str) -> dict[str, Any]:
    profile = get_profile(profile_name)
    return {
        "scope": "task",
        "input_tokens": profile.max_total_input_tokens,
        "output_tokens": profile.max_total_output_tokens,
        "tool_calls": profile.max_tool_calls,
        "wall_clock_seconds": 90,
    }


def _used_budget(run) -> dict[str, int]:
    used = getattr(run, "task_budget_used", None)
    if used is None:
        return {
            "input_tokens": sum(result.budget_used.input_tokens for result in run.results),
            "output_tokens": sum(result.budget_used.output_tokens for result in run.results),
            "llm_calls": sum(result.budget_used.llm_calls for result in run.results),
            "tool_calls": sum(result.budget_used.tool_calls for result in run.results),
            "wall_clock_ms": max(
                (result.budget_used.wall_clock_ms for result in run.results), default=0
            ),
        }
    return {
        "input_tokens": used.input_tokens,
        "output_tokens": used.output_tokens,
        "llm_calls": used.llm_calls,
        "tool_calls": used.tool_calls,
        "wall_clock_ms": used.wall_clock_ms,
    }


def _run_check(
    run,
    profile_name: str,
    grade: dict[str, Any],
    manifest: dict[str, Any],
) -> dict[str, Any]:
    expected = get_profile(profile_name).flags()
    events = [event.model_dump() for event in run.session.events]
    starts = [event for event in events if event["type"] == "run_start"]
    start_profiles = [event["payload"].get("profile") for event in starts]
    context_events = [event for event in events if event["type"] == "context_snapshot"]
    evidence_events = [event for event in events if event["type"] == "evidence"]
    handoff_events = [event for event in events if event["type"] == "handoff"]
    run_end = [event for event in events if event["type"] == "run_end"]
    configured = _task_budget_profile(profile_name)
    used = _used_budget(run)
    budget = {
        "scope": configured["scope"],
        "agents": len(run.results),
        "configured_input_tokens": configured["input_tokens"],
        "configured_output_tokens": configured["output_tokens"],
        "configured_tool_calls": configured["tool_calls"],
        "used_input_tokens": used["input_tokens"],
        "used_output_tokens": used["output_tokens"],
        "used_llm_calls": used["llm_calls"],
        "used_tool_calls": used["tool_calls"],
        "within_budget": (
            used["input_tokens"] <= configured["input_tokens"]
            and used["output_tokens"] <= configured["output_tokens"]
            and used["tool_calls"] <= configured["tool_calls"]
        ),
    }
    return {
        "profile_flags_match_expected": all(item == expected for item in start_profiles),
        "manifest_ready": (
            manifest.get("profile_flags") == expected
            and manifest.get("experiment_membership") == ["dry_run"]
            and manifest.get("grader_version") == 2
            and manifest.get("budget_scope") == "task"
            and bool(manifest.get("budget_profile"))
            and bool(manifest.get("budget_used"))
            and bool(manifest.get("dataset", {}).get("case_files"))
            and bool(manifest.get("prompts"))
        ),
        "trace": {
            "run_start": len(starts),
            "context_snapshot": len(context_events),
            "evidence": len(evidence_events),
            "handoff": len(handoff_events),
            "run_end": len(run_end),
        },
        "trace_ok": bool(starts and context_events and evidence_events and run_end),
        "handoff_expected": profile_name == "full_multi",
        "handoff_ok": bool(handoff_events) == (profile_name == "full_multi"),
        "budget": budget,
        "grade_ok": (
            grade.get("grader_version") == 2
            and "required_evidence_closure" in grade.get("domain_v2", {})
            and "process_milestone_closure" in grade.get("domain_v2", {})
            and "required_evidence" in grade.get("metric_details", {})
        ),
        "required_evidence_closure": grade.get("domain_v2", {}).get(
            "required_evidence_closure"
        ),
        "process_milestone_closure": grade.get("domain_v2", {}).get(
            "process_milestone_closure"
        ),
    }


async def run_dry_run(
    *,
    case_key: str = "C5",
    out_dir: str | Path = "eval/replay/dry-run-v2",
    model_id: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    config: RuntimeConfig | None = None,
) -> dict[str, Any]:
    load_env()
    model_id = model_id or os.getenv("SVCPATH_MODEL_ID", "")
    base_url = base_url or os.getenv(
        "SVCPATH_BASE_URL", "https://api.openai.com/v1"
    )
    api_key = api_key or os.getenv("SVCPATH_API_KEY", "")
    if not model_id or not api_key:
        raise SystemExit("dry run requires SVCPATH_MODEL_ID and SVCPATH_API_KEY")
    config = config or RuntimeConfig()
    manifest_doc = load_case_manifest(CASE_MANIFEST)
    case = next(item for item in manifest_doc["cases"] if item["id"] == case_key)
    metadata = json.loads(
        (DATASET_ROOT / "benchmark" / case["case_id"] / "metadata.json").read_text()
    )
    backend = build_backend(DATASET_ROOT, case["case_id"])
    service = backend.get_service(
        metadata.get("namespace", case["namespace"]), case["target_service"]
    )
    target_port = (service.get("ports") or [{}])[0].get("port")
    task = build_task(case, metadata, target_port=target_port)
    label = find_milestone(DATASET_ROOT, case["case_id"])

    output = Path(out_dir)
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for profile_name in PROFILES:
        run_id = f"dry-{profile_name}-{case['id'].lower()}"
        run_dir = output / "runs" / run_id
        client = _client(base_url, api_key, model_id, config)
        run = await run_profile(
            profile_name,
            task=task,
            backend=backend,
            client=client,
            config=config,
            run_id=run_id,
            supporting_kinds=_supporting_kinds(case),
        )
        grade = grade_run_v2(run, case, label=label, profile=profile_name)
        write_run(run_dir, run, grade)
        _write_observations(run_dir, run)
        manifest = build_manifest(
            experiment_id="dry-run-v2",
            model_id=model_id,
            config=config,
            case_manifest_path=CASE_MANIFEST,
            dataset_root=DATASET_ROOT,
            case_ids=[case["case_id"]],
            fixtures=[],
            git_commit=_git_commit(),
            tool_backend="cloudopsbench-snapshot",
            profile=get_profile(profile_name),
        )
        manifest.update(
            {
                "grader_version": 2,
                "experiment_membership": ["dry_run"],
                "profile": profile_name,
                "profile_flags": get_profile(profile_name).flags(),
                "budget_scope": "task",
                "budget_profile": _task_budget_profile(profile_name),
                "budget_used": _used_budget(run),
                "run_count": 3,
                "repeats": 1,
                "run_id": run_id,
                "case_key": case["id"],
                "case_id": case["case_id"],
            }
        )
        write_manifest(run_dir / "manifest.json", manifest)
        checks = _run_check(run, profile_name, grade, manifest)
        rows.append(
            {
                "profile": profile_name,
                "run_id": run_id,
                "report_status": run.report.status.value,
                "root_cause": (
                    run.report.root_cause.category.value
                    if run.report.root_cause
                    else None
                ),
                "checks": checks,
            }
        )

    configured_inputs = [row["checks"]["budget"]["configured_input_tokens"] for row in rows]
    configured_outputs = [row["checks"]["budget"]["configured_output_tokens"] for row in rows]
    configured_tools = [row["checks"]["budget"]["configured_tool_calls"] for row in rows]
    summary = {
        "experiment_id": "dry-run-v2",
        "counted_in_72": False,
        "case_key": case["id"],
        "case_id": case["case_id"],
        "profiles": rows,
        "checks": {
            "all_profile_flags_match": all(
                row["checks"]["profile_flags_match_expected"] for row in rows
            ),
            "all_traces_ok": all(row["checks"]["trace_ok"] for row in rows),
            "all_handoff_expected": all(row["checks"]["handoff_ok"] for row in rows),
            "all_grades_ok": all(row["checks"]["grade_ok"] for row in rows),
            "all_within_budget": all(
                row["checks"]["budget"]["within_budget"] for row in rows
            ),
            "budget_scope": "task",
            "budget_equal_across_profiles": len(set(configured_inputs)) == 1
            and len(set(configured_outputs)) == 1
            and len(set(configured_tools)) == 1,
            "configured_input_tokens": configured_inputs,
            "configured_output_tokens": configured_outputs,
        },
    }
    (output / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False)
    )
    return summary


if __name__ == "__main__":
    print(
        json.dumps(
            asyncio.run(run_dry_run()),
            indent=2,
            ensure_ascii=False,
        )
    )
