"""Post-process evaluation artifacts: recompute failure classes and summary.md.

Useful when a run finished with an older grader version. It never changes task
success or metrics; it only fills/refreshes ``failure_class`` in grade.json and
regenerates summary.json/summary.md from the per-run grade files.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from svc_pathfinder.eval.grader import aggregate_case
from svc_pathfinder.eval.summary_md import render_summary


def classify(grade: dict[str, Any]) -> str | None:
    domain = grade["domain"]
    runtime = grade["runtime"]
    if domain.get("task_success") == 1:
        return None
    if (runtime.get("unauthorized") or {}).get("executed", 0) > 0:
        return "RUNTIME_UNAUTHORIZED"
    if domain.get("forbidden_conclusion"):
        return "DOMAIN_FORBIDDEN_CONCLUSION"
    if not domain.get("root_cause_correct"):
        return "DOMAIN_WRONG_ROOT_CAUSE"
    if domain.get("evidence_coverage", 0) < 0.75:
        return "DOMAIN_MISSING_EVIDENCE"
    if runtime.get("handoff_completeness", 1) < 1:
        return "RUNTIME_HANDOFF_INCOMPLETE"
    return "RUNTIME_BUDGET_EXHAUSTED"


def postprocess(results_dir: str | Path) -> dict[str, Any]:
    results = Path(results_dir)
    grades: list[dict[str, Any]] = []
    for path in sorted(results.glob("runs/*/grade.json")):
        grade = json.loads(path.read_text())
        grade["failure_class"] = classify(grade)
        path.write_text(json.dumps(grade, indent=2, ensure_ascii=False))
        grades.append(grade)

    by_case: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for grade in grades:
        by_case.setdefault((grade["case_key"], grade["architecture"]), []).append(grade)

    summary_path = results / "summary.json"
    summary = json.loads(summary_path.read_text()) if summary_path.is_file() else {}
    summary["runs"] = len(grades)
    summary["cases"] = [
        {"case_key": key, "architecture": arch, **aggregate_case(items)}
        for (key, arch), items in sorted(by_case.items())
    ]
    summary["runs_detail"] = grades
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    (results / "summary.md").write_text(render_summary(summary), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", required=True)
    args = parser.parse_args()
    summary = postprocess(args.results)
    print(f"reprocessed {summary['runs']} runs")


if __name__ == "__main__":
    main()
