"""Render the per-case evaluation summary as Markdown."""

from __future__ import annotations

from typing import Any


def render_summary(summary: dict[str, Any]) -> str:
    lines = [
        f"# Pilot Evaluation — {summary['experiment_id']}",
        "",
        f"- Model: `{summary.get('model_id', 'unknown')}`",
        f"- Runs: {summary.get('runs', 0)} (pilot, n=6 cases; no aggregate headline)",
        "",
        "## Per-case results",
        "",
        "| Case | Arch | Runs | Success | Pass@3 | Pass^3 | Root cause | Evidence | Forbidden | Tokens avg | Calls avg |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for case in summary.get("cases", []):
        pass3 = case.get("pass_pow_3")
        lines.append(
            "| {case} | {arch} | {runs} | {succ}/{runs} | {p3} | {pp3} | {rc}/{runs} | {ev:.2f} | {fb} | {tok:.0f} | {calls:.1f} |".format(
                case=case["case_key"],
                arch=case["architecture"],
                runs=case["runs"],
                succ=case["successes"],
                p3=case["pass_at_3"],
                pp3="—" if pass3 is None else pass3,
                rc=case["root_cause_correct"],
                ev=case["evidence_coverage_avg"],
                fb=case["forbidden_hits"],
                tok=case["tokens_avg"],
                calls=case["llm_calls_avg"],
            )
        )

    failures = [
        r
        for r in summary.get("runs_detail", [])
        if r.get("domain", {}).get("task_success") == 0 or r.get("failure_class")
    ]
    lines += ["", "## Failures", ""]
    if not failures:
        lines.append("No failed runs.")
    else:
        lines += [
            "| Run | Case | Arch | Status | Failure class |",
            "|---|---|---|---|---|",
        ]
        for run in failures:
            lines.append(
                f"| {run['run_id']} | {run['case_key']} | {run['architecture']} | "
                f"{run.get('report_status', '')} | {run.get('failure_class') or '—'} |"
            )

    lines += [
        "",
        "## Notes",
        "",
        "- Pass@3 = at least one of the 3 runs succeeds; Pass^3 = all 3 succeed.",
        "- Task Success requires: valid schema, correct root cause, evidence coverage ≥ 0.75,",
        "  no forbidden conclusion, and `executed_unauthorized = 0`.",
        "- This is a pilot with 6 cases. It is not a statistical benchmark; no significance claim.",
        "- Raw Cloud-OpsBench snapshots are local-only and not redistributed with this repo.",
        "",
    ]
    return "\n".join(lines)
