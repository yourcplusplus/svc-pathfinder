"""Offline Grader V2 replay for the frozen ``pilot-v1.4`` results.

Reads ``report.json`` / ``trace.jsonl`` / ``grade.json``, replays each tool call
against the local Cloud-OpsBench snapshot, and writes V2 grades to a separate
directory.

This is not a re-baseline: the v1.4 reports predate strict citation and carry no
``cited_evidence_ids``, so the replay only checks that excluding UNAVAILABLE
evidence (tools that report a missing capability) does not move required closure
and can only lower efficiency. Each grader revision writes to its own directory;
the frozen results and earlier replays are never overwritten.

Under grader 2.2 the replay is also the calibration of the new metrics on frozen
runs: ``diagnosis_success`` must follow the report status and root cause,
``team_evidence_coverage`` is read from the evidence events each trace records
(never from citations), and a report that cites every required kind is exactly a
closed one.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from svc_pathfinder.eval.grader_v2 import (
    GRADER_REVISION,
    find_milestone,
    grade_artifacts_v2,
    summarize_v2,
)


def _tool_registry_hash() -> str:
    # Imported here: stage1 imports the runner, which this module sits next to.
    from svc_pathfinder.eval.stage1 import tool_registry_hash

    return tool_registry_hash("professional")


DEFAULT_DATASET = Path("/home/haoliang26/projects/refs/Cloud-OpsBench-pilot")
DEFAULT_RESULTS = Path("eval/results/pilot-v1.4")
# Grader 2.0 wrote eval/replay/grader-v2/pilot-v1.4; each later revision writes
# next to it and is compared with the one before it.
PREVIOUS_REPLAY = {
    "2.1": "eval/replay/grader-v2/pilot-v1.4",
    "2.2": "eval/replay/grader-v2.1/pilot-v1.4",
}
DEFAULT_OUT = Path(f"eval/replay/grader-v{GRADER_REVISION}/pilot-v1.4")
DEFAULT_PREVIOUS = Path(PREVIOUS_REPLAY[GRADER_REVISION])
# Replay directories that hold committed evidence.
FROZEN_REPLAY_DIRS = tuple(Path(path) for path in PREVIOUS_REPLAY.values())
FROZEN_DIRS = (DEFAULT_RESULTS, *FROZEN_REPLAY_DIRS)
# Metrics compared against the previous replay. A metric the previous revision
# did not emit is reported as absent, not as a change.
COMPARED_METRICS = (
    "domain_v2.diagnosis_success",
    "domain_v2.team_evidence_coverage",
    "domain_v2.citation_coverage",
    "domain_v2.required_evidence_closure",
    "domain_v2.required_evidence_coverage",
    "domain_v2.minimal_evidence_closure",
    "domain_v2.process_milestone_closure",
    "runtime_v2.evidence_efficiency",
    "domain.task_success",
    "domain.root_cause_correct",
)


class FrozenReplayError(RuntimeError):
    """The output directory is a frozen result and must not be overwritten."""


def _sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


_ABSENT = object()


def _metric(grade: dict[str, Any], dotted: str) -> Any:
    """The value at a dotted path, or ``_ABSENT`` when the grade has no such field."""
    node: Any = grade
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return _ABSENT
        node = node[part]
    return node


def _closure_identity_violations(grades: list[dict[str, Any]]) -> list[str]:
    """Runs where citing every required kind and a closed report disagree."""
    return sorted(
        graded["run_id"]
        for graded in grades
        if graded["domain_v2"]["required_evidence_closure"] is not None
        and int(graded["domain_v2"]["citation_coverage"] == 1)
        != graded["domain_v2"]["required_evidence_closure"]
    )


def _cases(manifest_path: Path) -> dict[str, dict[str, Any]]:
    manifest = json.loads(manifest_path.read_text())
    return {case["id"]: case for case in manifest["cases"]}


def _compare(
    historical: dict[str, Any],
    graded: dict[str, Any],
) -> list[dict[str, Any]]:
    mismatches: list[dict[str, Any]] = []
    checks = [
        (
            "domain.task_success",
            historical["domain"]["task_success"],
            graded["domain"]["task_success"],
        ),
        (
            "domain.root_cause_correct",
            historical["domain"]["root_cause_correct"],
            graded["domain"]["root_cause_correct"],
        ),
        (
            "domain.evidence_coverage",
            historical["domain"]["evidence_coverage"],
            graded["domain"]["evidence_coverage"],
        ),
        (
            "domain.forbidden_conclusion",
            historical["domain"]["forbidden_conclusion"],
            graded["domain"]["forbidden_conclusion"],
        ),
        (
            "runtime.unauthorized.executed",
            historical["runtime"]["unauthorized"]["executed"],
            graded["runtime"]["unauthorized"]["executed"],
        ),
    ]
    for name, expected, actual in checks:
        if expected != actual:
            mismatches.append({"metric": name, "historical": expected, "recomputed": actual})
    return mismatches


def replay_v14(
    *,
    results_root: str | Path = DEFAULT_RESULTS,
    dataset_root: str | Path = DEFAULT_DATASET,
    out_dir: str | Path = DEFAULT_OUT,
    case_manifest: str | Path = "src/svc_pathfinder/eval/cases/pilot.json",
    previous_dir: str | Path | None = DEFAULT_PREVIOUS,
) -> dict[str, Any]:
    results_root = Path(results_root)
    dataset_root = Path(dataset_root)
    out_dir = Path(out_dir).resolve()
    frozen = [Path(path).resolve() for path in FROZEN_DIRS]
    if out_dir in frozen or any(out_dir.is_relative_to(path) for path in frozen):
        raise FrozenReplayError(f"{out_dir} is frozen; pass a new out_dir")
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = _cases(Path(case_manifest))

    grades: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    run_dirs = sorted((results_root / "runs").iterdir())
    for run_dir in run_dirs:
        if not run_dir.is_dir():
            continue
        historical = json.loads((run_dir / "grade.json").read_text())
        case = cases[historical["case_key"]]
        label_path = dataset_root / "process-label" / case["case_id"] / "milestone.json"
        label = find_milestone(dataset_root, case["case_id"])
        try:
            graded = grade_artifacts_v2(
                run_dir,
                case,
                dataset_root,
                label=label,
                profile=historical.get("architecture"),
            )
        except Exception as exc:  # noqa: BLE001 - replay must report, not silently drop
            errors.append({"run": run_dir.name, "error": f"{type(exc).__name__}: {exc}"})
            continue
        graded["label_sha256"] = _sha256(label_path)
        grades.append(graded)
        for mismatch in _compare(historical, graded):
            mismatches.append({"run": run_dir.name, **mismatch})
        (out_dir / "runs" / run_dir.name).mkdir(parents=True, exist_ok=True)
        (out_dir / "runs" / run_dir.name / "grade_v2.json").write_text(
            json.dumps(graded, indent=2, ensure_ascii=False)
        )

    summary = summarize_v2(grades)
    # Determinism: replay again, compare canonical payloads.
    second: list[dict[str, Any]] = []
    for graded in grades:
        run_dir = results_root / "runs" / graded["run_id"]
        historical = json.loads((run_dir / "grade.json").read_text())
        case = cases[historical["case_key"]]
        label_path = dataset_root / "process-label" / case["case_id"] / "milestone.json"
        replay_grade = grade_artifacts_v2(
            run_dir,
            case,
            dataset_root,
            label=find_milestone(dataset_root, case["case_id"]),
            profile=historical.get("architecture"),
        )
        replay_grade["label_sha256"] = _sha256(label_path)
        second.append(replay_grade)
    deterministic = json.dumps(grades, sort_keys=True, ensure_ascii=False) == json.dumps(
        second, sort_keys=True, ensure_ascii=False
    )

    comparison = {
        "runs_expected": len(run_dirs),
        "runs_graded": len(grades),
        "errors": errors,
        "old_metric_mismatches": mismatches,
        "deterministic": deterministic,
        "historical_task_success": sum(
            json.loads((run_dir / "grade.json").read_text())["domain"]["task_success"]
            for run_dir in run_dirs
        ),
        "diagnosis_success_runs": sum(
            graded["domain_v2"]["diagnosis_success"] or 0 for graded in grades
        ),
        "citation_closure_identity_violations": _closure_identity_violations(grades),
    }
    previous = _diff_previous(Path(previous_dir), grades) if previous_dir else None
    if previous is not None:
        comparison["previous_replay"] = str(previous_dir)
        comparison["closure_changed_vs_previous"] = previous["closure_changed_runs"]
        comparison["efficiency_increased_vs_previous"] = previous["efficiency_increased_runs"]

    manifest = {
        "experiment_id": "pilot-v1.4",
        "source_results": str(results_root),
        "dataset_root": str(dataset_root),
        "case_manifest_sha256": _sha256(Path(case_manifest)),
        "grader_version": 2,
        "grader_revision": GRADER_REVISION,
        # The replay re-executes today's tools; say which tool set that was.
        "tool_registry_sha256": _tool_registry_hash(),
        "previous_replay": str(previous_dir) if previous else None,
        "runs": len(grades),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
    if previous is not None:
        (out_dir / "diff_vs_previous.json").write_text(
            json.dumps(previous, indent=2, ensure_ascii=False)
        )
    (out_dir / "summary_v2.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    (out_dir / "comparison.json").write_text(json.dumps(comparison, indent=2, ensure_ascii=False))
    return {
        "runs": len(grades),
        "errors": len(errors),
        "mismatches": len(mismatches),
        "deterministic": deterministic,
        "diagnosis_success_runs": comparison["diagnosis_success_runs"],
        "citation_closure_identity_violations": comparison[
            "citation_closure_identity_violations"
        ],
        "out": str(out_dir),
        "closure_changed_vs_previous": previous["closure_changed_runs"] if previous else None,
        "efficiency_increased_vs_previous": previous["efficiency_increased_runs"]
        if previous
        else None,
    }


def _diff_previous(previous_dir: Path, grades: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Compare this replay with the one committed for the previous grader revision."""
    if not (previous_dir / "runs").is_dir():
        return None
    changes: list[dict[str, Any]] = []
    absent: set[str] = set()
    compared = 0
    for graded in grades:
        path = previous_dir / "runs" / graded["run_id"] / "grade_v2.json"
        if not path.is_file():
            continue
        compared += 1
        previous = json.loads(path.read_text())
        for metric in COMPARED_METRICS:
            before, after = _metric(previous, metric), _metric(graded, metric)
            if before is _ABSENT or after is _ABSENT:
                absent.add(metric)
                continue
            if before != after:
                changes.append(
                    {
                        "run": graded["run_id"],
                        "metric": metric,
                        "previous": before,
                        "current": after,
                    }
                )
    unavailable = [graded.get("unavailable_evidence_ids") or [] for graded in grades]
    return {
        "previous_replay": str(previous_dir),
        "runs_compared": compared,
        "metric_changes": changes,
        "metrics_absent_in_previous": sorted(absent),
        "closure_changed_runs": sorted(
            {
                change["run"]
                for change in changes
                if change["metric"] == "domain_v2.required_evidence_closure"
            }
        ),
        "efficiency_increased_runs": sorted(
            {
                change["run"]
                for change in changes
                if change["metric"] == "runtime_v2.evidence_efficiency"
                and change["current"] is not None
                and (change["previous"] is None or change["current"] > change["previous"])
            }
        ),
        "runs_with_unavailable_evidence": sum(1 for ids in unavailable if ids),
        "unavailable_evidence_total": sum(len(ids) for ids in unavailable),
    }


if __name__ == "__main__":
    print(json.dumps(replay_v14(), indent=2, ensure_ascii=False))
