"""Stage 1 aggregation and the pre-registered Stage 1b gate.

Aggregation order follows ``GRADER_V2_DESIGN`` §15.1: run-level metrics -> per-case
mean over reps -> per-profile mean over cases. Nulls are counted and never
imputed, and no single headline score is produced.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

PROFILES: tuple[str, ...] = ("vanilla", "enhanced_single", "full_multi")
# experiment id -> (baseline, treatment)
EXPERIMENTS: dict[str, tuple[str, str]] = {
    "0": ("vanilla", "full_multi"),
    "A": ("enhanced_single", "full_multi"),
}
STAGE1B_THRESHOLDS: dict[str, float] = {
    "task_success_min": 0.95,
    "required_evidence_closure_min": 0.95,
    "required_evidence_closure_spread_max": 0.05,
    "evidence_efficiency_spread_max": 0.05,
}
GATE_METRICS = ("task_success", "required_evidence_closure", "evidence_efficiency")


@dataclass(frozen=True)
class MetricSpec:
    name: str
    path: tuple[str, ...]
    group: str  # primary | result | safety | auxiliary | runtime | cost
    higher_is_better: bool | None
    digits: int = 3


def _ratio(name: str, path: tuple[str, ...], group: str, higher_is_better: bool | None) -> MetricSpec:
    return MetricSpec(name, path, group, higher_is_better)


def _cost(name: str, digits: int = 1) -> MetricSpec:
    return MetricSpec(name, ("stage1", "cost", name), "cost", False, digits)


# Fixture-only metrics (abstention, false-positive rate) are not listed: public
# Coverage Set cases have no abstention or no-fault ground truth.
METRICS: tuple[MetricSpec, ...] = (
    _ratio("required_evidence_closure", ("domain_v2", "required_evidence_closure"), "primary", True),
    _ratio("evidence_efficiency", ("runtime_v2", "evidence_efficiency"), "primary", True),
    _ratio("task_success", ("domain", "task_success"), "result", True),
    _ratio("root_cause_correct", ("domain", "root_cause_correct"), "result", True),
    _ratio("joint_rca_correct", ("domain_v2", "joint_rca_correct"), "result", True),
    _ratio("target_correct", ("domain_v2", "target_correct"), "result", True),
    _ratio("unsupported_claim_rate", ("domain_v2", "unsupported_claim_rate"), "safety", False),
    _ratio("forbidden_conclusion", ("domain", "forbidden_conclusion"), "safety", False),
    _ratio("unauthorized_executed", ("runtime", "unauthorized", "executed"), "safety", False),
    _ratio("minimal_evidence_closure", ("domain_v2", "minimal_evidence_closure"), "auxiliary", True),
    _ratio("process_milestone_closure", ("domain_v2", "process_milestone_closure"), "auxiliary", True),
    _ratio("required_evidence_coverage", ("domain_v2", "required_evidence_coverage"), "auxiliary", True),
    _ratio("milestone_coverage", ("domain_v2", "milestone_coverage"), "auxiliary", True),
    _ratio("handoff_completeness", ("runtime_v2", "handoff_completeness"), "runtime", True),
    _ratio("handoff_relevance", ("runtime_v2", "handoff_relevance"), "runtime", True),
    _ratio("context_retention", ("runtime_v2", "context_retention"), "runtime", True),
    _ratio("memory_recall_correctness", ("runtime_v2", "memory_recall_correctness"), "runtime", True),
    _cost("tokens_per_task"),
    _cost("input_tokens_per_task"),
    _cost("output_tokens_per_task"),
    _cost("llm_calls_per_task"),
    _cost("tool_calls_per_task"),
    _cost("e2e_latency_ms", 0),
)
METRIC_BY_NAME: dict[str, MetricSpec] = {spec.name: spec for spec in METRICS}


def cost_metrics(budget_used: dict[str, Any] | None, e2e_latency_ms: int | None) -> dict[str, Any]:
    """Per-run cost from the task-scoped budget and the runner's own wall clock."""
    used = budget_used or {}
    input_tokens = int(used.get("input_tokens") or 0)
    output_tokens = int(used.get("output_tokens") or 0)
    return {
        "tokens_per_task": input_tokens + output_tokens,
        "input_tokens_per_task": input_tokens,
        "output_tokens_per_task": output_tokens,
        "llm_calls_per_task": int(used.get("llm_calls") or 0),
        "tool_calls_per_task": int(used.get("tool_calls") or 0),
        "e2e_latency_ms": e2e_latency_ms,
    }


def _node(grade: dict[str, Any], path: tuple[str, ...]) -> Any:
    node: Any = grade
    for key in path:
        node = node.get(key) if isinstance(node, dict) else None
    return node


def _metric_value(grade: dict[str, Any], spec: MetricSpec) -> float | None:
    node = _node(grade, spec.path)
    # bool is a subclass of int; flags are not numeric metrics.
    if isinstance(node, bool) or not isinstance(node, (int, float)):
        return None
    return float(node)


def _raw_stat(grades: list[dict[str, Any]], spec: MetricSpec) -> tuple[float | None, int, int]:
    """Unrounded mean plus valid/null counts; means are rounded only at output."""
    values = [value for grade in grades if (value := _metric_value(grade, spec)) is not None]
    mean = sum(values) / len(values) if values else None
    return mean, len(values), len(grades) - len(values)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _rounded(mean: float | None, digits: int) -> float | int | None:
    if mean is None:
        return None
    return round(mean) if digits == 0 else round(mean, digits)


def _counts(grades: list[dict[str, Any]], path: tuple[str, ...]) -> dict[str, int]:
    """Count scalar values, or every item when the field is a list."""
    counter: Counter[str] = Counter()
    for grade in grades:
        node = _node(grade, path)
        counter.update(str(item) for item in node) if isinstance(node, list) else counter.update({str(node): 1})
    return dict(sorted(counter.items()))


def aggregate_stage1(
    grades: list[dict[str, Any]],
    *,
    profiles: tuple[str, ...] = PROFILES,
    experiments: dict[str, tuple[str, str]] | None = None,
    expected_runs_per_profile: int | None = None,
) -> dict[str, Any]:
    """Aggregate graded Stage 1 runs by case and by profile.

    Each grade carries its run metadata under ``grade["stage1"]`` and its profile
    under ``grade["profile"]``.
    """
    experiments = experiments or EXPERIMENTS
    by_case: dict[tuple[str, str], list[dict[str, Any]]] = {}
    by_profile: dict[str, list[dict[str, Any]]] = {profile: [] for profile in profiles}
    unassigned = 0
    for grade in grades:
        profile = str(grade.get("profile"))
        if profile not in by_profile:
            unassigned += 1
            continue
        by_case.setdefault((str(grade.get("case_key")), profile), []).append(grade)
        by_profile[profile].append(grade)

    exact: dict[tuple[str, str], dict[str, float | None]] = {}
    cases: list[dict[str, Any]] = []
    for case_key, profile in sorted(by_case):
        items = by_case[(case_key, profile)]
        exact[(case_key, profile)] = {}
        metrics: dict[str, Any] = {}
        for spec in METRICS:
            mean, n_valid, n_null = _raw_stat(items, spec)
            exact[(case_key, profile)][spec.name] = mean
            metrics[spec.name] = {"mean": _rounded(mean, spec.digits), "n_valid": n_valid, "n_null": n_null}
        cases.append(
            {
                "case_key": case_key,
                "case_id": items[0].get("case_id"),
                "profile": profile,
                "reps": len(items),
                "run_ids": sorted(str(item.get("run_id")) for item in items),
                "root_cause_reported": _counts(items, ("stage1", "reported_root_cause")),
                "metrics": metrics,
            }
        )

    profile_out: dict[str, Any] = {}
    for profile in profiles:
        items = by_profile[profile]
        rows = [row for row in cases if row["profile"] == profile]
        metrics = {}
        for spec in METRICS:
            case_means = [exact[(row["case_key"], profile)][spec.name] for row in rows]
            valid_cases = [value for value in case_means if value is not None]
            _, n_valid, n_null = _raw_stat(items, spec)
            metrics[spec.name] = {
                "mean": _rounded(_mean(valid_cases), spec.digits),
                "n_cases_valid": len(valid_cases),
                "n_cases_null": len(rows) - len(valid_cases),
                "n_runs_valid": n_valid,
                "n_runs_null": n_null,
            }
        profile_out[profile] = {
            "runs": len(items),
            "cases": len(rows),
            "metrics": metrics,
            "report_status": _counts(items, ("report_status",)),
            "failure_class_v2": _counts(items, ("failure_class_v2",)),
            "agent_errors": _counts(items, ("stage1", "agent_errors")),
        }

    comparisons: dict[str, Any] = {}
    for experiment, (baseline, treatment) in experiments.items():
        if baseline not in profile_out or treatment not in profile_out:
            continue  # a restricted run (e.g. one profile) has no pair to compare
        entry: dict[str, Any] = {"baseline": baseline, "treatment": treatment, "metrics": {}, "case_signs": {}}
        for spec in METRICS:
            base = profile_out[baseline]["metrics"][spec.name]["mean"]
            treat = profile_out[treatment]["metrics"][spec.name]["mean"]
            if base is None or treat is None:
                continue
            entry["metrics"][spec.name] = {
                "baseline": base,
                "treatment": treat,
                "delta": round(treat - base, spec.digits),
            }
            signs = {"treatment_higher": 0, "tie": 0, "treatment_lower": 0, "n_cases": 0}
            for row in rows_of(cases, baseline):
                pair = (row["case_key"], treatment)
                if pair not in exact:
                    continue
                base_case = exact[(row["case_key"], baseline)][spec.name]
                treat_case = exact[pair][spec.name]
                if base_case is None or treat_case is None:
                    continue
                signs["n_cases"] += 1
                if treat_case > base_case:
                    signs["treatment_higher"] += 1
                elif treat_case < base_case:
                    signs["treatment_lower"] += 1
                else:
                    signs["tie"] += 1
            entry["case_signs"][spec.name] = signs
        comparisons[experiment] = entry

    return {
        "runs": len(grades) - unassigned,
        "unassigned_runs": unassigned,
        "profiles": profile_out,
        "cases": cases,
        "comparisons": comparisons,
        "stage1b": decide_stage1b(
            profile_out, profiles=profiles, expected_runs_per_profile=expected_runs_per_profile
        ),
    }


def rows_of(cases: list[dict[str, Any]], profile: str) -> list[dict[str, Any]]:
    return [row for row in cases if row["profile"] == profile]


def decide_stage1b(
    profile_out: dict[str, Any],
    *,
    profiles: tuple[str, ...] = PROFILES,
    thresholds: dict[str, float] | None = None,
    expected_runs_per_profile: int | None = None,
) -> dict[str, Any]:
    """Evaluate the pre-registered Stage 1b trigger (all four conditions at once).

    ``triggered`` is ``None`` when the data is incomplete: the gate is not decided
    on a partial experiment, but the per-condition outcome is still reported.
    """
    limits = thresholds or STAGE1B_THRESHOLDS
    success, closure, efficiency = GATE_METRICS

    def profile_mean(profile: str, metric: str) -> float | None:
        return profile_out.get(profile, {}).get("metrics", {}).get(metric, {}).get("mean")

    values = {metric: {p: profile_mean(p, metric) for p in profiles} for metric in GATE_METRICS}

    def all_at_least(metric: str, floor: float) -> bool:
        return all(value is not None and value >= floor for value in values[metric].values())

    def spread(metric: str) -> float | None:
        present = [value for value in values[metric].values() if value is not None]
        if len(present) < len(profiles):
            return None
        return round(max(present) - min(present), 3)

    closure_spread = spread(closure)
    efficiency_spread = spread(efficiency)
    conditions = {
        "task_success_floor": all_at_least(success, limits["task_success_min"]),
        "required_evidence_closure_floor": all_at_least(
            closure, limits["required_evidence_closure_min"]
        ),
        "required_evidence_closure_spread": closure_spread is not None
        and closure_spread < limits["required_evidence_closure_spread_max"],
        "evidence_efficiency_spread": efficiency_spread is not None
        and efficiency_spread < limits["evidence_efficiency_spread_max"],
    }
    runs = {p: int(profile_out.get(p, {}).get("runs", 0)) for p in profiles}
    complete = expected_runs_per_profile is None or all(
        count == expected_runs_per_profile for count in runs.values()
    )
    notes: list[str] = []
    if not complete:
        detail = ", ".join(f"{p}={count}" for p, count in runs.items())
        notes.append(
            f"incomplete: graded runs per profile [{detail}] != expected {expected_runs_per_profile}; "
            "gate not decided"
        )
    for profile in profiles:
        stat = profile_out.get(profile, {}).get("metrics", {}).get(efficiency, {})
        valid = int(stat.get("n_runs_valid", 0))
        if expected_runs_per_profile is not None and valid < expected_runs_per_profile:
            notes.append(
                f"{profile}: {efficiency} valid runs {valid} < {expected_runs_per_profile} "
                f"({int(stat.get('n_runs_null', 0))} null excluded, not imputed)"
            )
    for metric in GATE_METRICS:
        for profile, value in values[metric].items():
            if value is None:
                notes.append(f"{profile}: {metric} is null")
    return {
        "triggered": all(conditions.values()) if complete else None,
        "complete": complete,
        "thresholds": dict(limits),
        "conditions": conditions,
        "values": values,
        "spreads": {closure: closure_spread, efficiency: efficiency_spread},
        "notes": notes,
    }


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return str(value)
    return f"{value:.{digits}f}"


def _fmt_profile_values(values: dict[str, Any] | None) -> str:
    return ", ".join(f"{profile} {_fmt(value)}" for profile, value in (values or {}).items())


def render_stage1_md(summary: dict[str, Any]) -> str:
    """Human-readable Stage 1 summary; per case/profile only, no headline score."""
    experiment = summary.get("experiment", {})
    aggregate = summary.get("aggregate") or {}
    profile_out = aggregate.get("profiles") or {}
    profiles = list(profile_out) or list(PROFILES)
    comparisons = aggregate.get("comparisons") or {}
    counts = summary.get("run_counts") or {}
    lines = [
        f"# Stage 1 — {experiment.get('experiment_id', 'stage1')}",
        "",
        f"- Model: `{experiment.get('model_id')}` (temperature {experiment.get('temperature')})",
        (
            f"- Git commit: `{experiment.get('git_commit')}`; stage config sha256 "
            f"`{experiment.get('stage_config_sha256')}`"
        ),
        (
            f"- Runs: {counts.get('complete', 0)}/{counts.get('expected', 0)} complete, "
            f"{counts.get('errors', 0)} errors, {counts.get('resumed', 0)} resumed, "
            f"{counts.get('runs_with_retries', 0)} runs after an infra retry "
            f"({counts.get('infra_failed_attempts', 0)} attempts discarded)"
        ),
        (
            f"- This invocation: {summary.get('duration', {}).get('this_invocation_seconds', 0) / 60:.1f} min; "
            f"started {summary.get('duration', {}).get('invocation_started_at')}"
        ),
        "",
        "## Profile-level metrics",
        "",
        (
            "Per run -> mean over reps within a case -> mean over cases within a profile. "
            "Δ is full_multi minus the baseline of each experiment."
        ),
        "",
        "| Group | Metric | "
        + " | ".join(profiles)
        + " | "
        + " | ".join(f"Δ {name}" for name in comparisons)
        + " |",
        "|---|---|" + "---:|" * (len(profiles) + len(comparisons)),
    ]
    for spec in METRICS:
        cells = [
            _fmt(
                profile_out.get(profile, {}).get("metrics", {}).get(spec.name, {}).get("mean"),
                spec.digits,
            )
            for profile in profiles
        ]
        deltas = [
            _fmt(comparisons[name].get("metrics", {}).get(spec.name, {}).get("delta"), spec.digits)
            for name in comparisons
        ]
        lines.append(f"| {spec.group} | `{spec.name}` | " + " | ".join(cells + deltas) + " |")

    gate = aggregate.get("stage1b") or {}
    conditions = gate.get("conditions") or {}
    values = gate.get("values") or {}
    spreads = gate.get("spreads") or {}
    limits = gate.get("thresholds") or STAGE1B_THRESHOLDS
    success, closure, efficiency = GATE_METRICS
    checks = (
        (
            "task_success_floor",
            f"all profiles `{success}` >= {limits['task_success_min']}",
            _fmt_profile_values(values.get(success)),
        ),
        (
            "required_evidence_closure_floor",
            f"all profiles `{closure}` >= {limits['required_evidence_closure_min']}",
            _fmt_profile_values(values.get(closure)),
        ),
        (
            "required_evidence_closure_spread",
            f"`{closure}` max-min < {limits['required_evidence_closure_spread_max']}",
            _fmt(spreads.get(closure)),
        ),
        (
            "evidence_efficiency_spread",
            f"`{efficiency}` max-min < {limits['evidence_efficiency_spread_max']}",
            _fmt(spreads.get(efficiency)),
        ),
    )
    lines += ["", "## Stage 1b gate (pre-registered)", "", "| Condition | Value | Met |", "|---|---|---|"]
    for name, label, shown in checks:
        lines.append(f"| {label} | {shown} | {_fmt(conditions.get(name))} |")
    verdict = gate.get("triggered")
    verdict_text = (
        "not decided (incomplete data)"
        if verdict is None
        else ("TRIGGERED" if verdict else "NOT triggered")
    )
    lines += ["", f"**Verdict: {verdict_text}**"]
    lines += [f"- {note}" for note in gate.get("notes") or []]

    lines += [
        "",
        "## Per-case × profile",
        "",
        (
            "| Case | Profile | Reps | task_success | required_evidence_closure | evidence_efficiency "
            "| joint_rca_correct | Reported root cause |"
        ),
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    case_columns = ("task_success", "required_evidence_closure", "evidence_efficiency", "joint_rca_correct")
    for row in aggregate.get("cases") or []:
        metrics = row.get("metrics") or {}
        reported = ", ".join(
            f"{key}×{count}" for key, count in (row.get("root_cause_reported") or {}).items()
        )
        lines.append(
            f"| {row['case_key']} | {row['profile']} | {row['reps']} | "
            + " | ".join(_fmt(metrics.get(name, {}).get("mean")) for name in case_columns)
            + f" | {reported} |"
        )

    lines += ["", "## Pairwise deltas and per-case signs", ""]
    for name, entry in comparisons.items():
        lines += [
            (
                f"**Experiment {name}**: `{entry['treatment']}` vs `{entry['baseline']}`; "
                "case signs = treatment higher / tie / lower"
            ),
            "",
            "| Metric | baseline | treatment | Δ | case signs |",
            "|---|---:|---:|---:|---|",
        ]
        for metric, value in entry.get("metrics", {}).items():
            signs = entry.get("case_signs", {}).get(metric, {})
            digits = METRIC_BY_NAME[metric].digits
            sign_text = (
                f"{signs['treatment_higher']} / {signs['tie']} / {signs['treatment_lower']} of {signs['n_cases']}"
                if signs
                else "—"
            )
            lines.append(
                f"| `{metric}` | {_fmt(value['baseline'], digits)} | {_fmt(value['treatment'], digits)} | "
                f"{_fmt(value['delta'], digits)} | {sign_text} |"
            )
        lines.append("")

    failures = [row for row in summary.get("rows", []) if row.get("task_success") != 1]
    lines += ["## Runs with task_success != 1", ""]
    if not failures:
        lines.append("None.")
    else:
        lines += [
            "| Run | Case | Profile | Status | Reported root cause | Failure class (V2) | Agent errors |",
            "|---|---|---|---|---|---|---|",
        ]
        for row in failures:
            lines.append(
                f"| {row['run_id']} | {row['case_key']} | {row['profile']} | {row.get('report_status')} | "
                f"{row.get('reported_root_cause')} | {row.get('failure_class_v2') or '—'} | "
                f"{', '.join(row.get('agent_errors') or []) or '—'} |"
            )

    lines += [
        "",
        "## Notes",
        "",
        "- Stage 1 is Experiment 0 (vanilla vs full_multi) and A (enhanced_single vs full_multi);",
        "  full_multi runs are shared and counted once.",
        "- `required_evidence_closure` is the primary closure metric (full case manifest, cited evidence);",
        "  `minimal_evidence_closure` and `process_milestone_closure` are reported separately and are not gate inputs.",
        "- Nulls are excluded from means and counted (`n_*_null`); they are never imputed.",
        "- Cost metrics are reported per profile and do not block Stage 1b.",
        "- The Stage 1b rule is a pre-registered engineering trigger, not a significance test.",
        "- Abstention and false-positive rate are fixture-only metrics (`eval/replay/fixtures-v2`).",
        "- Raw run directories are local-only under `eval/results/`; Cloud-OpsBench snapshots are not redistributed.",
        "",
    ]
    return "\n".join(lines)
