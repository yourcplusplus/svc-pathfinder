"""Offline Grader V2 replay for the frozen ``pilot-v1.4`` results.

Reads ``report.json`` / ``trace.jsonl`` / ``grade.json``, replays each tool call
against the local Cloud-OpsBench snapshot, and writes V2 grades to a separate
directory. It never writes into ``eval/results/pilot-v1.4``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from svc_pathfinder.eval.grader_v2 import (
    find_milestone,
    grade_artifacts_v2,
    summarize_v2,
)

DEFAULT_DATASET = Path("/home/haoliang26/projects/refs/Cloud-OpsBench-pilot")
DEFAULT_RESULTS = Path("eval/results/pilot-v1.4")
DEFAULT_OUT = Path("eval/replay/grader-v2/pilot-v1.4")


def _sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _cases(manifest_path: Path) -> dict[str, dict[str, Any]]:
    manifest = json.loads(manifest_path.read_text())
    return {case["id"]: case for case in manifest["cases"]}


def _compare(
    historical: dict[str, Any],
    graded: dict[str, Any],
) -> list[dict[str, Any]]:
    mismatches: list[dict[str, Any]] = []
    checks = [
        ("domain.task_success", historical["domain"]["task_success"], graded["domain"]["task_success"]),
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
            mismatches.append(
                {"metric": name, "historical": expected, "recomputed": actual}
            )
    return mismatches


def replay_v14(
    *,
    results_root: str | Path = DEFAULT_RESULTS,
    dataset_root: str | Path = DEFAULT_DATASET,
    out_dir: str | Path = DEFAULT_OUT,
    case_manifest: str | Path = "src/svc_pathfinder/eval/cases/pilot.json",
) -> dict[str, Any]:
    results_root = Path(results_root)
    dataset_root = Path(dataset_root)
    out_dir = Path(out_dir)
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
    }
    manifest = {
        "experiment_id": "pilot-v1.4",
        "source_results": str(results_root),
        "dataset_root": str(dataset_root),
        "case_manifest_sha256": _sha256(Path(case_manifest)),
        "grader_version": 2,
        "runs": len(grades),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
    (out_dir / "summary_v2.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False)
    )
    (out_dir / "comparison.json").write_text(
        json.dumps(comparison, indent=2, ensure_ascii=False)
    )
    return {
        "runs": len(grades),
        "errors": len(errors),
        "mismatches": len(mismatches),
        "deterministic": deterministic,
        "out": str(out_dir),
    }


if __name__ == "__main__":
    print(json.dumps(replay_v14(), indent=2, ensure_ascii=False))
