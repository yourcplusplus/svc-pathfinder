"""Render one complete diagnosis execution record from a run directory."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def render_example(run_dir: str | Path) -> str:
    run = Path(run_dir)
    report = json.loads((run / "report.json").read_text())
    grade = json.loads((run / "grade.json").read_text())
    root = report.get("root_cause") or {}

    lines = [
        f"# Example run — {grade['run_id']}",
        "",
        f"- Case: `{grade['case_id']}` ({grade['case_key']}, {grade['architecture']})",
        f"- Model: `{report['provenance']['model_id']}`",
        f"- Tool backend: `{report['provenance']['tool_backend']}`",
        f"- Report status: **{report['status']}**",
        f"- Task success: {grade['domain']['task_success']}",
        f"- Root cause: `{root.get('category', '—')}`",
        f"- Confidence: {report['confidence']}",
        f"- Tokens: {grade['runtime']['tokens']} | LLM calls: {grade['runtime']['llm_calls']} | "
        f"Duration: {grade['runtime']['duration_ms']} ms",
        "",
        "## Incident",
        "",
        report["incident_summary"],
        "",
        "## Root cause",
        "",
        root.get("explanation", "—"),
        "",
        "## Supporting evidence",
        "",
        "| Evidence | Summary |",
        "|---|---|",
    ]
    for ref in report.get("supporting_evidence", []):
        summary = ref["summary"].replace("|", "\\|")
        lines.append(f"| `{ref['evidence_id']}` | {summary} |")

    if report.get("conflicting_evidence"):
        lines += ["", "## Conflicting evidence", "", "| Evidence | Summary |", "|---|---|"]
        for ref in report["conflicting_evidence"]:
            lines.append(f"| `{ref['evidence_id']}` | {ref['summary'].replace('|', '\\|')} |")

    if report.get("analyst_notes"):
        lines += ["", "## Analyst notes", ""]
        lines += [f"- {note}" for note in report["analyst_notes"]]

    lines += [
        "",
        "## Investigation trace",
        "",
        "| # | Agent | Action | Result | Evidence |",
        "|---:|---|---|---|---|",
    ]
    for step in report.get("investigation_trace", []):
        action = step["action"].replace("|", "\\|")
        detail = (step.get("detail") or "").replace("|", "\\|")
        ids = ", ".join(f"`{i}`" for i in step.get("evidence_ids", []))
        lines.append(
            f"| {step['seq']} | {step['agent']} | `{action}` | {detail} | {ids} |"
        )

    lines += [
        "",
        "## Recommended actions (read-only)",
        "",
    ]
    for action in report.get("recommended_actions", []):
        lines.append(f"- {action['action']} — {action['rationale']}")

    lines += [
        "",
        "## Artifacts",
        "",
        f"- `{run / 'report.json'}`",
        f"- `{run / 'grade.json'}`",
        f"- `{run / 'trace.jsonl'}`",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    Path(args.out).write_text(render_example(args.run), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
