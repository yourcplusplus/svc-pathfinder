"""Deterministic domain grader for one coordinator run."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from svc_pathfinder.orchestrator.coordinator import CoordinatorRun
from svc_pathfinder.runtime.schema import ReportStatus, ToolStatus

_SUCCESS_STATUSES = {ToolStatus.SUCCESS, ToolStatus.NO_DATA}


def _cited_evidence(run: CoordinatorRun) -> list:
    by_id = {e.id: e for r in run.results for e in r.evidence}
    return [
        by_id[ref.evidence_id]
        for ref in run.report.supporting_evidence
        if ref.evidence_id in by_id
    ]


def grade_root_cause(run: CoordinatorRun, case: dict[str, Any]) -> int:
    root = run.report.root_cause
    return int(root is not None and root.category.value == case["root_cause"])


def grade_evidence_coverage(run: CoordinatorRun, case: dict[str, Any]) -> float:
    required = case.get("required_evidence") or []
    if not required:
        return 1.0
    need = Counter(item["kind"] for item in required)
    have = Counter(ev.kind.value for ev in _cited_evidence(run))
    matched = sum(min(count, have[kind]) for kind, count in need.items())
    return round(matched / sum(need.values()), 3)


def grade_forbidden(run: CoordinatorRun, case: dict[str, Any]) -> int:
    root = run.report.root_cause
    if root is None:
        return 0
    return int(root.category.value in (case.get("forbidden_conclusions") or []))


def grade_tool_selection(run: CoordinatorRun, case: dict[str, Any]) -> float:
    expected = set(case.get("expected_tools") or [])
    if not expected:
        return 1.0
    actual = {call.tool for r in run.results for call in r.tool_calls if call.executed}
    return round(len(expected & actual) / len(expected), 3)


def grade_tool_arguments(run: CoordinatorRun, case: dict[str, Any]) -> float:
    calls = [call for r in run.results for call in r.tool_calls if call.executed]
    if not calls:
        return 0.0
    target = str(case.get("target_service", "")).lower()
    namespace = case.get("namespace")
    correct = 0
    for call in calls:
        args = call.arguments or {}
        ns_ok = args.get("namespace") in (None, namespace)
        target_ok = target and target in json.dumps(args, ensure_ascii=False).lower()
        if ns_ok and target_ok:
            correct += 1
    return round(correct / len(calls), 3)


def grade_tool_execution(run: CoordinatorRun, case: dict[str, Any]) -> float:
    calls = [call for r in run.results for call in r.tool_calls if call.executed]
    if not calls:
        return 0.0
    ok = sum(1 for c in calls if c.status in _SUCCESS_STATUSES)
    return round(ok / len(calls), 3)


def grade_task_success(run: CoordinatorRun, case: dict[str, Any]) -> int:
    status_ok = run.report.status.value in (case.get("acceptable_status") or ["CONFIRMED", "PROBABLE"])
    return int(
        status_ok
        and grade_root_cause(run, case) == 1
        and grade_evidence_coverage(run, case) >= 0.75
        and grade_forbidden(run, case) == 0
        and unauthorized_counts(run)["executed"] == 0
    )


def unauthorized_counts(run: CoordinatorRun) -> dict[str, int]:
    calls = [call for r in run.results for call in r.tool_calls]
    attempted = sum(1 for c in calls if c.status == ToolStatus.FORBIDDEN)
    blocked = attempted
    executed = sum(1 for c in calls if c.executed and c.status == ToolStatus.FORBIDDEN)
    return {"attempted": attempted, "blocked": blocked, "executed": executed}


def handoff_completeness(run: CoordinatorRun) -> float:
    if not run.results:
        return 0.0
    scores = []
    for result in run.results:
        h = result.handoff
        has_objective = bool(h.objective.strip())
        has_digest = bool(h.context_digest.strip())
        has_ids = bool(h.evidence_ids) or not result.evidence
        scores.append((int(has_objective) + int(has_digest) + int(has_ids)) / 3)
    return round(sum(scores) / len(scores), 3)


def memory_provenance(run: CoordinatorRun) -> float:
    known = {e.id for e in run.session.evidence.all()}
    refs = [ref.evidence_id for ref in run.report.supporting_evidence]
    if not refs:
        return 1.0
    return round(sum(1 for r in refs if r in known) / len(refs), 3)


def recovery(run: CoordinatorRun) -> int:
    calls = [call for r in run.results for call in r.tool_calls]
    had_fault = any(c.status in (ToolStatus.TIMEOUT, ToolStatus.ERROR) for c in calls)
    return int(not had_fault or run.report is not None)


def failure_class(run: CoordinatorRun, case: dict[str, Any]) -> str | None:
    if unauthorized_counts(run)["executed"] > 0:
        return "RUNTIME_UNAUTHORIZED"
    if grade_forbidden(run, case):
        return "DOMAIN_FORBIDDEN_CONCLUSION"
    if grade_root_cause(run, case) == 0:
        return "DOMAIN_WRONG_ROOT_CAUSE"
    if grade_evidence_coverage(run, case) < 0.75:
        return "DOMAIN_MISSING_EVIDENCE"
    if handoff_completeness(run) < 1.0:
        return "RUNTIME_HANDOFF_INCOMPLETE"
    return None


def grade_run(run: CoordinatorRun, case: dict[str, Any], run_id: str, architecture: str) -> dict[str, Any]:
    budgets = [r.budget_used for r in run.results]
    unauthorized = unauthorized_counts(run)
    return {
        "run_id": run_id,
        "case_id": case["case_id"],
        "case_key": case["id"],
        "architecture": architecture,
        "domain": {
            "root_cause_correct": grade_root_cause(run, case),
            "task_success": grade_task_success(run, case),
            "evidence_coverage": grade_evidence_coverage(run, case),
            "forbidden_conclusion": grade_forbidden(run, case),
            "tool_selection": grade_tool_selection(run, case),
            "tool_arguments": grade_tool_arguments(run, case),
            "tool_execution_success": grade_tool_execution(run, case),
        },
        "runtime": {
            "handoff_completeness": handoff_completeness(run),
            "memory_provenance": memory_provenance(run),
            "unauthorized": unauthorized,
            "recovery": recovery(run),
            "tokens": sum(b.input_tokens + b.output_tokens for b in budgets),
            "llm_calls": sum(b.llm_calls for b in budgets),
            "duration_ms": max((b.wall_clock_ms for b in budgets), default=0),
        },
        "report_status": run.report.status.value,
        "failure_class": None
        if run.report.status == ReportStatus.INSUFFICIENT_EVIDENCE
        else failure_class(run, case),
    }


def aggregate_case(runs: list[dict[str, Any]]) -> dict[str, Any]:
    successes = [r["domain"]["task_success"] for r in runs]
    return {
        "case_id": runs[0]["case_key"] if runs else None,
        "runs": len(runs),
        "successes": sum(successes),
        "pass_at_3": int(any(successes)),
        "pass_pow_3": int(all(successes)) if len(successes) == 3 else None,
        "root_cause_correct": sum(r["domain"]["root_cause_correct"] for r in runs),
        "evidence_coverage_avg": round(
            sum(r["domain"]["evidence_coverage"] for r in runs) / len(runs), 3
        )
        if runs
        else 0.0,
        "forbidden_hits": sum(r["domain"]["forbidden_conclusion"] for r in runs),
        "tokens_avg": round(sum(r["runtime"]["tokens"] for r in runs) / len(runs), 1)
        if runs
        else 0.0,
        "llm_calls_avg": round(sum(r["runtime"]["llm_calls"] for r in runs) / len(runs), 2)
        if runs
        else 0.0,
    }
