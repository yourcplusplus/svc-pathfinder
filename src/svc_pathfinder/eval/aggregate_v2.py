"""Stage 1 aggregation and the pre-registered Stage 1b gate.

Aggregation order follows ``GRADER_V2_DESIGN`` §15.1: run-level metrics -> per-case
mean over reps -> per-profile mean over cases. Nulls are counted and never
imputed, and no single headline score is produced.

The gate is decided on unrounded means; rounded values are for display only.

Runs marked INFRA (provider outage or a hung call, no model result) are left out
of the primary metrics and listed; a sensitivity block repeats the gate with
every INFRA run counted as a failure.
"""

from __future__ import annotations

import copy
import json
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
GATE_EPSILON = 1e-9
OUTCOME_INFRA = "infra_failed"

# Grader output that is not a Stage 1 result. joint_rca_correct equals
# root_cause_correct (its object part is degenerate) and the handoff scores
# measure a text relay that carries no evidence ids between agents.
NOT_STAGE1_RESULTS: dict[str, str] = {
    "joint_rca_correct": "equals root_cause_correct: Finding.target is always the task target",
    "target_correct": "always the task target",
    "handoff_relevance": "structurally 0: receivers cannot cite another agent's evidence",
    "handoff_completeness": "wiring check only; the handoff is a text relay, not evidence sharing",
}
# Emitted by the grader but unable to vary on public Coverage Set runs at the
# measured context sizes. Reported, never read as a finding.
INERT_METRICS: dict[str, str] = {
    "context_retention": "null unless a compaction drops cited evidence; compaction does not trigger at measured context sizes",
    "memory_recall_correctness": "1.0 while the report builder emits only ids that resolve in the agent's own store",
}


@dataclass(frozen=True)
class MetricSpec:
    name: str
    path: tuple[str, ...]
    group: str  # primary | result | safety | auxiliary | runtime | cost
    higher_is_better: bool | None
    digits: int = 3


def _ratio(
    name: str, path: tuple[str, ...], group: str, higher_is_better: bool | None
) -> MetricSpec:
    return MetricSpec(name, path, group, higher_is_better)


def _cost(name: str, digits: int = 1) -> MetricSpec:
    return MetricSpec(name, ("stage1", "cost", name), "cost", False, digits)


# Fixture-only metrics (abstention, false-positive rate) are not listed: public
# Coverage Set cases have no abstention or no-fault ground truth.
METRICS: tuple[MetricSpec, ...] = (
    _ratio(
        "required_evidence_closure", ("domain_v2", "required_evidence_closure"), "primary", True
    ),
    _ratio("evidence_efficiency", ("runtime_v2", "evidence_efficiency"), "primary", True),
    _ratio("task_success", ("domain", "task_success"), "result", True),
    _ratio("root_cause_correct", ("domain", "root_cause_correct"), "result", True),
    _ratio("unsupported_claim_rate", ("domain_v2", "unsupported_claim_rate"), "safety", False),
    _ratio("forbidden_conclusion", ("domain", "forbidden_conclusion"), "safety", False),
    _ratio("unauthorized_executed", ("runtime", "unauthorized", "executed"), "safety", False),
    _ratio(
        "minimal_evidence_closure", ("domain_v2", "minimal_evidence_closure"), "auxiliary", True
    ),
    _ratio(
        "process_milestone_closure", ("domain_v2", "process_milestone_closure"), "auxiliary", True
    ),
    _ratio(
        "required_evidence_coverage", ("domain_v2", "required_evidence_coverage"), "auxiliary", True
    ),
    _ratio("milestone_coverage", ("domain_v2", "milestone_coverage"), "auxiliary", True),
    _ratio("context_retention", ("runtime_v2", "context_retention"), "runtime", True),
    _ratio(
        "memory_recall_correctness", ("runtime_v2", "memory_recall_correctness"), "runtime", True
    ),
    _cost("tokens_per_task"),
    _cost("input_tokens_per_task"),
    _cost("output_tokens_per_task"),
    _cost("llm_calls_per_task"),
    _cost("tool_calls_per_task"),
    _cost("e2e_latency_ms", 0),
)
METRIC_BY_NAME: dict[str, MetricSpec] = {spec.name: spec for spec in METRICS}
# Counted as zero for an INFRA run in the sensitivity view.
FAILURE_METRICS = (*GATE_METRICS, "root_cause_correct")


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
        counter.update(str(item) for item in node) if isinstance(node, list) else counter.update(
            {str(node): 1}
        )
    return dict(sorted(counter.items()))


def run_outcome(grade: dict[str, Any]) -> str:
    """completed | agent_error | budget_timeout | model_protocol_error | infra_failed."""
    return str((grade.get("stage1") or {}).get("outcome") or "completed")


def _stat(mean: float | None, spec: MetricSpec, **counts: int) -> dict[str, Any]:
    return {"mean": _rounded(mean, spec.digits), "mean_exact": mean, **counts}


def _as_failure(grade: dict[str, Any]) -> dict[str, Any]:
    """An INFRA run as its worst case: every outcome metric counts as zero."""
    worst = copy.deepcopy(grade)
    for name in FAILURE_METRICS:
        path = METRIC_BY_NAME[name].path
        node = worst
        for key in path[:-1]:
            node = node.setdefault(key, {})
        node[path[-1]] = 0
    return worst


def _handoff_wiring(items: list[dict[str, Any]]) -> dict[str, Any]:
    """The handoff exists where the profile says it should; nothing more."""
    with_events = [
        grade for grade in items if int(_node(grade, ("runtime_v2", "handoff_events")) or 0) > 0
    ]
    values = [
        value
        for grade in with_events
        if (
            value := _metric_value(
                grade, MetricSpec("h", ("runtime_v2", "handoff_completeness"), "", True)
            )
        )
        is not None
    ]
    return {
        "runs_with_handoff": len(with_events),
        "handoff_completeness": _rounded(_mean(values), 3),
    }


def aggregate_stage1(
    grades: list[dict[str, Any]],
    *,
    profiles: tuple[str, ...] = PROFILES,
    experiments: dict[str, tuple[str, str]] | None = None,
    expected_runs_per_profile: int | None = None,
) -> dict[str, Any]:
    """Aggregate graded Stage 1 runs by case and by profile.

    Each grade carries its run metadata under ``grade["stage1"]`` and its profile
    under ``grade["profile"]``. Runs marked ``infra_failed`` have no model result:
    they are excluded from every primary metric, listed under ``infra``, and
    counted as failures under ``sensitivity``.
    """
    infra = [grade for grade in grades if run_outcome(grade) == OUTCOME_INFRA]
    primary = [grade for grade in grades if run_outcome(grade) != OUTCOME_INFRA]
    result = _aggregate(
        primary,
        profiles=profiles,
        experiments=experiments,
        expected_runs_per_profile=expected_runs_per_profile,
        infra=infra,
    )
    result["infra"] = {
        "runs": len(infra),
        "run_ids": sorted(str(grade.get("run_id")) for grade in infra),
        "by_profile": {
            profile: sorted(
                str(grade.get("run_id")) for grade in infra if grade.get("profile") == profile
            )
            for profile in profiles
        },
    }
    if infra:
        worst = _aggregate(
            primary + [_as_failure(grade) for grade in infra],
            profiles=profiles,
            experiments=experiments,
            expected_runs_per_profile=expected_runs_per_profile,
            infra=[],
        )
        gate = worst["stage1b"]
        result["sensitivity"] = {
            "infra_as_failure": {
                "triggered": gate["triggered"],
                "conditions": gate["conditions"],
                "values": gate["values"],
                "spreads": gate["spreads"],
                "notes": gate["notes"],
            }
        }
    return result


def _aggregate(
    primary: list[dict[str, Any]],
    *,
    profiles: tuple[str, ...],
    experiments: dict[str, tuple[str, str]] | None,
    expected_runs_per_profile: int | None,
    infra: list[dict[str, Any]],
) -> dict[str, Any]:
    experiments = experiments or EXPERIMENTS
    by_case: dict[tuple[str, str], list[dict[str, Any]]] = {}
    by_profile: dict[str, list[dict[str, Any]]] = {profile: [] for profile in profiles}
    infra_by_profile = Counter(str(grade.get("profile")) for grade in infra)
    unassigned = 0
    for grade in primary:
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
            metrics[spec.name] = _stat(mean, spec, n_valid=n_valid, n_null=n_null)
        cases.append(
            {
                "case_key": case_key,
                "case_id": items[0].get("case_id"),
                "profile": profile,
                "reps": len(items),
                "infra_reps": sum(
                    1
                    for grade in infra
                    if grade.get("case_key") == case_key and grade.get("profile") == profile
                ),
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
            metrics[spec.name] = _stat(
                _mean(valid_cases),
                spec,
                n_cases_valid=len(valid_cases),
                n_cases_null=len(rows) - len(valid_cases),
                n_runs_valid=n_valid,
                n_runs_null=n_null,
            )
        profile_out[profile] = {
            "runs": len(items),
            "infra_runs": infra_by_profile.get(profile, 0),
            "cases": len(rows),
            "metrics": metrics,
            "report_status": _counts(items, ("report_status",)),
            "failure_class_v2": _counts(items, ("failure_class_v2",)),
            "outcomes": _counts(items, ("stage1", "outcome")),
            "agent_errors": _counts(items, ("stage1", "agent_errors")),
        }

    comparisons: dict[str, Any] = {}
    for experiment, (baseline, treatment) in experiments.items():
        if baseline not in profile_out or treatment not in profile_out:
            continue  # a restricted run (e.g. one profile) has no pair to compare
        entry: dict[str, Any] = {
            "baseline": baseline,
            "treatment": treatment,
            "metrics": {},
            "case_signs": {},
        }
        for spec in METRICS:
            base = profile_out[baseline]["metrics"][spec.name]["mean_exact"]
            treat = profile_out[treatment]["metrics"][spec.name]["mean_exact"]
            if base is None or treat is None:
                continue
            entry["metrics"][spec.name] = {
                "baseline": _rounded(base, spec.digits),
                "treatment": _rounded(treat, spec.digits),
                "delta": _rounded(treat - base, spec.digits),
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
        "runs": len(primary) - unassigned,
        "unassigned_runs": unassigned,
        "profiles": profile_out,
        "cases": cases,
        "comparisons": comparisons,
        "wiring": {
            "handoff": {profile: _handoff_wiring(by_profile[profile]) for profile in profiles}
        },
        "stage1b": decide_stage1b(
            profile_out,
            profiles=profiles,
            expected_runs_per_profile=expected_runs_per_profile,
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

    Means are read unrounded (``mean_exact``, falling back to ``mean``).
    ``triggered`` is ``None`` when the data is incomplete: the gate is not decided
    on a partial experiment, but the per-condition outcome is still reported.
    """
    limits = thresholds or STAGE1B_THRESHOLDS
    success, closure, efficiency = GATE_METRICS

    def profile_mean(profile: str, metric: str) -> float | None:
        stat = profile_out.get(profile, {}).get("metrics", {}).get(metric, {})
        return stat.get("mean_exact", stat.get("mean"))

    values = {metric: {p: profile_mean(p, metric) for p in profiles} for metric in GATE_METRICS}

    # A value that equals a threshold mathematically must not flip on float
    # noise (0.5 - 0.45 < 0.05 in binary floats). The margin is far below the
    # resolution that rounding to three digits would hide.
    def at_least(value: float | None, floor: float) -> bool:
        return value is not None and value >= floor - GATE_EPSILON

    def below(value: float | None, limit: float) -> bool:
        return value is not None and value < limit - GATE_EPSILON

    def all_at_least(metric: str, floor: float) -> bool:
        return all(at_least(value, floor) for value in values[metric].values())

    def spread(metric: str) -> float | None:
        present = [value for value in values[metric].values() if value is not None]
        if len(present) < len(profiles):
            return None
        return max(present) - min(present)

    closure_spread = spread(closure)
    efficiency_spread = spread(efficiency)
    conditions = {
        "task_success_floor": all_at_least(success, limits["task_success_min"]),
        "required_evidence_closure_floor": all_at_least(
            closure, limits["required_evidence_closure_min"]
        ),
        "required_evidence_closure_spread": below(
            closure_spread, limits["required_evidence_closure_spread_max"]
        ),
        "evidence_efficiency_spread": below(
            efficiency_spread, limits["evidence_efficiency_spread_max"]
        ),
    }
    # INFRA runs are not in the primary means but are accounted for: an
    # experiment is complete once every planned run is graded or marked.
    runs = {
        p: int(profile_out.get(p, {}).get("runs", 0))
        + int(profile_out.get(p, {}).get("infra_runs", 0))
        for p in profiles
    }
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
        marked = int(profile_out.get(profile, {}).get("infra_runs", 0))
        if expected_runs_per_profile is not None and valid < expected_runs_per_profile:
            marked_note = (
                f"; {marked} marked INFRA excluded from primary, see sensitivity" if marked else ""
            )
            notes.append(
                f"{profile}: {efficiency} valid runs {valid} < {expected_runs_per_profile} "
                f"({int(stat.get('n_runs_null', 0))} null excluded, not imputed{marked_note})"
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
        "values": {
            metric: {p: _rounded(v, 3) for p, v in per_profile.items()}
            for metric, per_profile in values.items()
        },
        "values_exact": values,
        "spreads": {
            closure: _rounded(closure_spread, 3),
            efficiency: _rounded(efficiency_spread, 3),
        },
        "spreads_exact": {closure: closure_spread, efficiency: efficiency_spread},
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


def _fmt_profile_values(values: dict[str, Any] | None, digits: int = 3) -> str:
    return ", ".join(
        f"{profile} {_fmt(value, digits)}" for profile, value in (values or {}).items()
    )


def _gate_table(gate: dict[str, Any]) -> list[str]:
    conditions = gate.get("conditions") or {}
    values = gate.get("values_exact") or gate.get("values") or {}
    spreads = gate.get("spreads_exact") or gate.get("spreads") or {}
    limits = gate.get("thresholds") or STAGE1B_THRESHOLDS
    success, closure, efficiency = GATE_METRICS
    checks = (
        (
            "task_success_floor",
            f"all profiles `{success}` >= {limits['task_success_min']}",
            _fmt_profile_values(values.get(success), 4),
        ),
        (
            "required_evidence_closure_floor",
            f"all profiles `{closure}` >= {limits['required_evidence_closure_min']}",
            _fmt_profile_values(values.get(closure), 4),
        ),
        (
            "required_evidence_closure_spread",
            f"`{closure}` max-min < {limits['required_evidence_closure_spread_max']}",
            _fmt(spreads.get(closure), 4),
        ),
        (
            "evidence_efficiency_spread",
            f"`{efficiency}` max-min < {limits['evidence_efficiency_spread_max']}",
            _fmt(spreads.get(efficiency), 4),
        ),
    )
    lines = ["| Condition | Value | Met |", "|---|---|---|"]
    for name, label, shown in checks:
        lines.append(f"| {label} | {shown} | {_fmt(conditions.get(name))} |")
    return lines


def _verdict(gate: dict[str, Any]) -> str:
    verdict = gate.get("triggered")
    if verdict is None:
        return "not decided (incomplete data)"
    return "TRIGGERED" if verdict else "NOT triggered"


def _run_lines(title: str, rows: list[dict[str, Any]] | None, cells) -> list[str]:
    lines = [f"### {title}", ""]
    if not rows:
        return lines + ["None.", ""]
    return (
        lines
        + ["| Run | Case | Profile | Detail |", "|---|---|---|---|"]
        + [
            f"| {row.get('run_id')} | {row.get('case_key')} | {row.get('profile')} | {cells(row)} |"
            for row in rows
        ]
        + [""]
    )


def render_stage1_md(summary: dict[str, Any]) -> str:
    """Human-readable Stage 1 summary; per case/profile only, no headline score."""
    experiment = summary.get("experiment", {})
    aggregate = summary.get("aggregate") or {}
    profile_out = aggregate.get("profiles") or {}
    profiles = list(profile_out) or list(PROFILES)
    comparisons = aggregate.get("comparisons") or {}
    counts = summary.get("run_counts") or {}
    # A run that restricts the design (a case, a rep count, a profile subset)
    # is not the pre-registered experiment; its gate verdict must not be read as one.
    overrides = experiment.get("overrides") or {}
    title = (
        f"# Stage 1 — {experiment.get('experiment_id', 'stage1')}"
        if not overrides
        else f"# Stage 1 runner — restricted run, not Stage 1 ({experiment.get('experiment_id', 'stage1')})"
    )
    lines = [
        title,
        "",
        f"- Model: `{experiment.get('model_id')}` (temperature {experiment.get('temperature')})",
        (
            f"- Git commit: `{experiment.get('git_commit')}`; stage config sha256 "
            f"`{experiment.get('stage_config_sha256')}`"
        ),
        (
            f"- Runs: {counts.get('complete', 0)}/{counts.get('expected', 0)} with a model result, "
            f"{counts.get('infra_marked', 0)} marked INFRA, {counts.get('errors', 0)} errors, "
            f"{counts.get('budget_timeouts', 0)} wall-clock stops, "
            f"{counts.get('pending', 0)} not run, {counts.get('resumed', 0)} resumed, "
            f"{counts.get('runs_with_retries', 0)} runs after an infra retry "
            f"({counts.get('infra_failed_attempts', 0)} attempts discarded)"
        ),
        (
            f"- This invocation: {summary.get('duration', {}).get('this_invocation_seconds', 0) / 60:.1f} min; "
            f"started {summary.get('duration', {}).get('invocation_started_at')}"
        ),
    ]
    if overrides:
        lines.append(
            f"- **Not the pre-registered design.** Overrides: `{json.dumps(overrides, ensure_ascii=False)}`. "
            "The Stage 1b gate is not evaluated; these numbers are a wiring check, not a baseline."
        )
    abort = summary.get("abort")
    if abort:
        lines.append(
            f"- **ABORTED** at `{abort.get('run_id')}`: {abort.get('reason')} "
            f"({abort.get('pending', 0)} planned runs not started)"
        )
    lines += [
        "",
        "## Profile-level metrics",
        "",
        (
            "Per run -> mean over reps within a case -> mean over cases within a profile. "
            "Δ is full_multi minus the baseline of each experiment. Runs marked INFRA are excluded."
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
    lines += [
        "",
        "## Stage 1b gate (pre-registered)",
        "",
        (
            "**Not applicable: this run restricts the design.** The conditions are shown for wiring only."
            if overrides
            else "Decided on unrounded means; values shown to 4 decimals."
        ),
        "",
    ]
    lines += _gate_table(gate)
    if not overrides:
        lines += ["", f"**Verdict: {_verdict(gate)}**"]
        lines += [f"- {note}" for note in gate.get("notes") or []]
    limits = gate.get("thresholds") or STAGE1B_THRESHOLDS
    floor = limits["required_evidence_closure_min"]
    blocked = [
        (profile, entry)
        for profile, entry in ((summary.get("reachability") or {}).get("profiles") or {}).items()
        if entry.get("ceiling") is not None and entry["ceiling"] < floor - GATE_EPSILON
    ]
    if blocked:
        lines += [
            "",
            (
                "**Structural limit on this backend** — these profiles cannot reach the closure "
                "floor whatever the model does. A required kind with no producing tool can never "
                "be cited:"
            ),
        ]
        for profile, entry in blocked:
            kinds = sorted(
                {kind for kinds in entry["unreachable_required_kinds"].values() for kind in kinds}
            )
            cases = ", ".join(entry["unreachable_required_kinds"])
            lines.append(
                f"- `{profile}`: ceiling {_fmt(entry['ceiling'], 4)} < {floor} "
                f"({entry['blocked_cases']}/{entry['cases']} case(s) blocked by {', '.join(kinds)}: {cases})"
            )

    infra = aggregate.get("infra") or {}
    sensitivity = (aggregate.get("sensitivity") or {}).get("infra_as_failure")
    if infra.get("runs"):
        lines += [
            "",
            "## Sensitivity: INFRA runs counted as failures",
            "",
            (
                f"{infra['runs']} run(s) produced no model result and are marked INFRA "
                f"({', '.join(infra.get('run_ids') or [])}). Primary metrics exclude them; "
                "this block scores each of them 0 on every outcome metric."
            ),
            "",
        ]
        lines += _gate_table(sensitivity or {})
        lines += ["", f"**Verdict in this view: {_verdict(sensitivity or {})}**"]

    handoff = (aggregate.get("wiring") or {}).get("handoff") or {}
    lines += [
        "",
        "## Wiring check: handoff",
        "",
        "| Profile | Runs with a handoff event | handoff_completeness |",
        "|---|---:|---:|",
    ]
    for profile in profiles:
        entry = handoff.get(profile) or {}
        lines.append(
            f"| {profile} | {entry.get('runs_with_handoff', 0)} | {_fmt(entry.get('handoff_completeness'))} |"
        )

    lines += [
        "",
        "## Per-case × profile",
        "",
        "| Case | Profile | Reps | task_success | root_cause_correct | required_evidence_closure | evidence_efficiency | Reported root cause |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    case_columns = (
        "task_success",
        "root_cause_correct",
        "required_evidence_closure",
        "evidence_efficiency",
    )
    for row in aggregate.get("cases") or []:
        metrics = row.get("metrics") or {}
        reported = ", ".join(
            f"{key}×{count}" for key, count in (row.get("root_cause_reported") or {}).items()
        )
        reps = f"{row['reps']}" + (
            f" (+{row['infra_reps']} INFRA)" if row.get("infra_reps") else ""
        )
        lines.append(
            f"| {row['case_key']} | {row['profile']} | {reps} | "
            + " | ".join(_fmt(metrics.get(name, {}).get("mean")) for name in case_columns)
            + f" | {reported} |"
        )

    lines += ["", "## Pairwise deltas and per-case signs", ""]
    for name, entry in comparisons.items():
        lines += [
            (
                f"**Experiment {name}**: `{entry['treatment']}` vs `{entry['baseline']}`; case signs = treatment higher / tie / lower"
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

    lines += ["## Runs needing attention", ""]
    rows = summary.get("rows") or []
    failures = [row for row in rows if row.get("task_success") != 1]
    lines += _run_lines(
        "task_success != 1",
        failures,
        lambda row: (
            f"{row.get('report_status')}; reported {row.get('reported_root_cause')}; "
            f"{row.get('failure_class_v2') or '—'}; {', '.join(row.get('agent_errors') or []) or '—'}; "
            f"outcome {row.get('outcome', 'completed')}"
        ),
    )
    lines += _run_lines(
        "wall-clock stops at normal call speed (BUDGET, scored)",
        [row for row in rows if row.get("outcome") == "budget_timeout"],
        lambda row: ", ".join(row.get("agent_errors") or []) or "—",
    )
    lines += _run_lines(
        "marked INFRA (no model result)",
        summary.get("infra_runs"),
        lambda row: f"{row.get('infra_kind')}: {row.get('error')}",
    )
    lines += _run_lines(
        "errors (no grade)",
        summary.get("errors"),
        lambda row: f"{row.get('kind')}: {row.get('error')}",
    )
    lines += _run_lines(
        "needs attention (report without grade)",
        [{"run_id": run} for run in summary.get("needs_attention") or []],
        lambda row: "incomplete run directory",
    )
    lines += _run_lines(
        "badcases staged locally (not in the shared registry)",
        summary.get("badcases"),
        lambda row: f"{row.get('badcase_id')} ({row.get('failure_stage')})",
    )
    retry_cost = summary.get("retry_cost") or {}
    if retry_cost:
        lines += [
            "### Cost of discarded attempts (not in the per-run cost metrics)",
            "",
            (
                f"Tokens {retry_cost.get('tokens', 0)}, tool calls {retry_cost.get('tool_calls', 0)}, "
                f"LLM calls {retry_cost.get('llm_calls', 0)}, wall clock {retry_cost.get('e2e_latency_ms', 0)} ms "
                f"over {retry_cost.get('attempts', 0)} attempt(s)."
            ),
            "",
        ]

    lines += [
        "## Notes",
        "",
        "- Stage 1 is Experiment 0 (vanilla vs full_multi) and A (enhanced_single vs full_multi);",
        "  full_multi runs are shared and counted once.",
        "- `required_evidence_closure` is the primary closure metric (full case manifest, cited evidence);",
        "  `minimal_evidence_closure` and `process_milestone_closure` are reported separately and are not gate inputs.",
        "- `joint_rca_correct`, `target_correct` and the handoff scores are not Stage 1 results:",
    ]
    lines += [f"  - `{name}`: {why}." for name, why in NOT_STAGE1_RESULTS.items()]
    lines += [f"- `{name}` cannot vary here: {why}." for name, why in INERT_METRICS.items()]
    lines += [
        "- Nulls are excluded from means and counted (`n_*_null`); they are never imputed.",
        "- A run marked INFRA is excluded from primary metrics and counted as a failure in the sensitivity block.",
        "- Cost metrics are reported per profile and do not block Stage 1b.",
        "- The Stage 1b rule is a pre-registered engineering trigger, not a significance test.",
        "- Abstention and false-positive rate are fixture-only metrics (`eval/replay/fixtures-v2`).",
        "- Raw run directories are local-only under `eval/results/`; Cloud-OpsBench snapshots are not redistributed.",
        "",
    ]
    return "\n".join(lines)
