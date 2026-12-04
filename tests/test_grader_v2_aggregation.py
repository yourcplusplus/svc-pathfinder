"""Stage 1 aggregation: run -> per-case mean over reps -> per-profile mean.

Covers GRADER_V2_DESIGN §14 (`test_grader_v2_aggregation.py`) and the §15.2 gate:
binary means, null exclusion with counts, and per-metric max-min for Stage 1b.
"""

from svc_pathfinder.eval.aggregate_v2 import (
    METRICS,
    PROFILES,
    aggregate_stage1,
    cost_metrics,
    decide_stage1b,
    render_stage1_md,
)

GATE_KEYS = ("task_success", "required_evidence_closure", "evidence_efficiency")


def _grade(profile, case_key, rep, *, success=1, closure=1, efficiency=0.5, tokens=100):
    latency = 1000 + rep
    return {
        "run_id": f"{profile}-{case_key.lower()}-r{rep}",
        "case_key": case_key,
        "case_id": f"system/service/{case_key}",
        "profile": profile,
        "report_status": "CONFIRMED" if success else "INSUFFICIENT_EVIDENCE",
        "failure_class_v2": None if success else "DOMAIN_JOINT_RCA_WRONG",
        "domain": {
            "task_success": success,
            "root_cause_correct": success,
            "forbidden_conclusion": 0,
        },
        "domain_v2": {
            "required_evidence_closure": closure,
            "joint_rca_correct": success,
            "target_correct": success,
            "minimal_evidence_closure": closure,
            "process_milestone_closure": closure,
        },
        "runtime_v2": {"evidence_efficiency": efficiency},
        "runtime": {"unauthorized": {"executed": 0}},
        "stage1": {
            "rep": rep,
            "reported_root_cause": "SERVICE_SELECTOR_MISMATCH" if success else None,
            "agent_errors": [],
            "budget_used": {
                "input_tokens": tokens,
                "output_tokens": 10,
                "llm_calls": 5,
                "tool_calls": 9,
                "wall_clock_ms": latency,
            },
            "cost": cost_metrics(
                {
                    "input_tokens": tokens,
                    "output_tokens": 10,
                    "llm_calls": 5,
                    "tool_calls": 9,
                },
                latency,
            ),
        },
    }


def _design(**by_profile) -> list[dict]:
    """The frozen layout: 3 profiles x 8 cases x 3 reps."""
    return [
        _grade(profile, f"H{index + 1}", rep, **by_profile.get(profile, {}))
        for profile in PROFILES
        for index in range(8)
        for rep in (1, 2, 3)
    ]


def _profile_out(values: dict[str, dict[str, float]], *, runs: int = 24, valid: int = 24):
    out = {}
    for profile, metrics in values.items():
        out[profile] = {
            "runs": runs,
            "metrics": {
                name: {"mean": value, "n_runs_valid": valid, "n_runs_null": runs - valid}
                for name, value in metrics.items()
            },
        }
    return out


def _balanced_out(**override) -> dict:
    base = {"task_success": 1.0, "required_evidence_closure": 1.0, "evidence_efficiency": 0.5}
    return _profile_out({profile: {**base, **override.get(profile, {})} for profile in PROFILES})


def test_profile_mean_is_mean_of_case_means_not_pooled_runs():
    grades = [
        _grade("vanilla", "H1", 1, efficiency=0.2),
        _grade("vanilla", "H1", 2, efficiency=0.4),
        _grade("vanilla", "H1", 3, efficiency=0.6),
        _grade("vanilla", "H2", 1, efficiency=0.1),
        _grade("vanilla", "H2", 2, efficiency=0.5),
    ]
    stat = aggregate_stage1(grades, profiles=("vanilla",))["profiles"]["vanilla"]["metrics"][
        "evidence_efficiency"
    ]
    # case means are 0.4 and 0.3 -> 0.35; pooling runs would give 0.36.
    assert stat["mean"] == 0.35
    assert (stat["n_cases_valid"], stat["n_runs_valid"]) == (2, 5)


def test_nulls_are_excluded_and_counted_never_imputed():
    grades = [
        _grade("full_multi", "H1", 1, efficiency=0.4),
        _grade("full_multi", "H1", 2, efficiency=None),
        _grade("full_multi", "H1", 3, efficiency=0.6),
        _grade("full_multi", "H2", 1, efficiency=0.5),
        _grade("full_multi", "H2", 2, efficiency=0.5),
        _grade("full_multi", "H2", 3, efficiency=0.5),
    ]
    result = aggregate_stage1(grades, profiles=("full_multi",))
    case_h1 = next(row for row in result["cases"] if row["case_key"] == "H1")
    assert case_h1["metrics"]["evidence_efficiency"] == {"mean": 0.5, "n_valid": 2, "n_null": 1}
    stat = result["profiles"]["full_multi"]["metrics"]["evidence_efficiency"]
    assert stat["mean"] == 0.5
    assert (stat["n_runs_valid"], stat["n_runs_null"]) == (5, 1)
    # Handoff metrics are null for single-agent runs: null mean, counted cases.
    single = aggregate_stage1(
        [_grade("vanilla", "H1", 1), _grade("vanilla", "H2", 1)], profiles=("vanilla",)
    )["profiles"]["vanilla"]["metrics"]["handoff_relevance"]
    assert single["mean"] is None
    assert (single["n_cases_null"], single["n_runs_null"]) == (2, 2)


def test_bools_and_missing_paths_are_not_numeric_values():
    grade = _grade("vanilla", "H1", 1)
    grade["domain_v2"]["required_evidence_closure"] = True
    grade["runtime_v2"] = {}
    stat = aggregate_stage1([grade], profiles=("vanilla",))["profiles"]["vanilla"]["metrics"]
    assert stat["required_evidence_closure"]["n_runs_valid"] == 0
    assert stat["evidence_efficiency"]["mean"] is None


def test_binary_metric_is_the_pass_rate_over_reps_then_cases():
    grades = [
        _grade("enhanced_single", "H1", 1, success=0),
        _grade("enhanced_single", "H1", 2, success=1),
        _grade("enhanced_single", "H1", 3, success=1),
        _grade("enhanced_single", "H2", 1, success=0),
        _grade("enhanced_single", "H2", 2, success=0),
        _grade("enhanced_single", "H2", 3, success=1),
    ]
    metrics = aggregate_stage1(grades, profiles=("enhanced_single",))["profiles"][
        "enhanced_single"
    ]["metrics"]
    # case means 2/3 and 1/3 -> 0.5 (same as 3/6 with equal rep counts)
    assert metrics["task_success"]["mean"] == 0.5
    assert metrics["task_success"]["n_runs_valid"] == 6


def test_gate_triggers_only_when_all_four_conditions_hold():
    assert decide_stage1b(_balanced_out())["triggered"] is True

    floor = decide_stage1b(_balanced_out(vanilla={"required_evidence_closure": 0.917}))
    assert floor["triggered"] is False
    assert floor["conditions"] == {
        "task_success_floor": True,
        "required_evidence_closure_floor": False,
        "required_evidence_closure_spread": False,
        "evidence_efficiency_spread": True,
    }

    success = decide_stage1b(_balanced_out(full_multi={"task_success": 0.917}))
    assert success["conditions"]["task_success_floor"] is False
    assert success["triggered"] is False


def test_gate_spread_is_computed_per_metric():
    # Closure is saturated (no spread) while efficiency differs: no trigger.
    wide = decide_stage1b(
        _balanced_out(vanilla={"evidence_efficiency": 0.4}, full_multi={"evidence_efficiency": 0.6})
    )
    assert wide["spreads"] == {"required_evidence_closure": 0.0, "evidence_efficiency": 0.2}
    assert wide["conditions"]["evidence_efficiency_spread"] is False
    assert wide["triggered"] is False

    edge = decide_stage1b(_balanced_out(vanilla={"evidence_efficiency": 0.45}))
    assert edge["spreads"]["evidence_efficiency"] == 0.05
    assert edge["conditions"]["evidence_efficiency_spread"] is False


def test_gate_is_not_decided_on_incomplete_data():
    values = {
        "task_success": 1.0,
        "required_evidence_closure": 1.0,
        "evidence_efficiency": 0.5,
    }
    out = _profile_out({profile: values for profile in PROFILES})
    out["full_multi"]["runs"] = 22
    gate = decide_stage1b(out, expected_runs_per_profile=24)
    assert gate["triggered"] is None
    assert gate["complete"] is False
    assert all(gate["conditions"].values())
    assert any("incomplete" in note for note in gate["notes"])


def test_gate_notes_profiles_with_fewer_valid_efficiency_runs():
    out = _profile_out(
        {
            profile: {
                "task_success": 1.0,
                "required_evidence_closure": 1.0,
                "evidence_efficiency": 0.5,
            }
            for profile in PROFILES
        },
        valid=23,
    )
    gate = decide_stage1b(out, expected_runs_per_profile=24)
    assert gate["complete"] is True
    assert gate["triggered"] is True
    assert any(
        "evidence_efficiency valid runs 23 < 24" in note and note.startswith("vanilla")
        for note in gate["notes"]
    )


def test_gate_reports_null_metric_instead_of_guessing():
    out = _balanced_out()
    out["vanilla"]["metrics"]["evidence_efficiency"]["mean"] = None
    gate = decide_stage1b(out)
    assert gate["triggered"] is False
    assert gate["spreads"]["evidence_efficiency"] is None
    assert "vanilla: evidence_efficiency is null" in gate["notes"]


def test_frozen_design_aggregates_to_72_runs_and_reports_no_headline_score():
    result = aggregate_stage1(
        _design(vanilla={"efficiency": 0.4}, enhanced_single={"efficiency": 0.6}),
        expected_runs_per_profile=24,
    )
    assert result["runs"] == 72
    assert set(result) == {
        "runs",
        "unassigned_runs",
        "profiles",
        "cases",
        "comparisons",
        "stage1b",
    }
    assert len(result["cases"]) == 24
    for profile in PROFILES:
        assert result["profiles"][profile]["runs"] == 24
        assert result["profiles"][profile]["metrics"]["task_success"]["mean"] == 1.0
    assert result["profiles"]["vanilla"]["metrics"]["tokens_per_task"]["mean"] == 110.0
    assert result["profiles"]["full_multi"]["metrics"]["e2e_latency_ms"]["mean"] == 1002
    assert all(
        result["profiles"][profile]["metrics"][name]["mean"] is None
        for profile in ("vanilla", "enhanced_single")
        for name in ("handoff_completeness", "handoff_relevance")
    )
    gate = result["stage1b"]
    assert gate["complete"] is True
    assert gate["triggered"] is False  # efficiency spread 0.2
    assert gate["spreads"] == {"required_evidence_closure": 0.0, "evidence_efficiency": 0.2}


def test_pairwise_deltas_and_per_case_signs():
    result = aggregate_stage1(_design(vanilla={"efficiency": 0.4}, enhanced_single={"efficiency": 0.5}))
    experiment_0 = result["comparisons"]["0"]
    assert (experiment_0["baseline"], experiment_0["treatment"]) == ("vanilla", "full_multi")
    assert experiment_0["metrics"]["evidence_efficiency"] == {
        "baseline": 0.4,
        "treatment": 0.5,
        "delta": 0.1,
    }
    assert experiment_0["case_signs"]["evidence_efficiency"] == {
        "treatment_higher": 8,
        "tie": 0,
        "treatment_lower": 0,
        "n_cases": 8,
    }
    # Experiment A has no efficiency difference at all.
    assert result["comparisons"]["A"]["case_signs"]["evidence_efficiency"]["tie"] == 8
    assert result["comparisons"]["A"]["metrics"]["evidence_efficiency"]["delta"] == 0.0


def test_runs_with_an_unknown_profile_are_counted_not_silently_dropped():
    stray = _grade("vanilla_typo", "H1", 1)
    result = aggregate_stage1([_grade("vanilla", "H1", 1), stray])
    assert result["runs"] == 1
    assert result["unassigned_runs"] == 1
    assert "vanilla_typo" not in result["profiles"]


def test_cost_metrics_use_the_task_budget_and_runner_wall_clock():
    assert cost_metrics(
        {"input_tokens": 31574, "output_tokens": 2335, "llm_calls": 6, "tool_calls": 18, "wall_clock_ms": 1},
        12000,
    ) == {
        "tokens_per_task": 33909,
        "input_tokens_per_task": 31574,
        "output_tokens_per_task": 2335,
        "llm_calls_per_task": 6,
        "tool_calls_per_task": 18,
        "e2e_latency_ms": 12000,
    }
    assert cost_metrics(None, None)["tokens_per_task"] == 0


def _summary(result: dict, *, complete: int = 72, errors: int = 0) -> dict:
    return {
        "experiment": {"experiment_id": "stage1", "model_id": "m", "temperature": 0.2, "git_commit": "abc", "stage_config_sha256": "def"},
        "run_counts": {"complete": complete, "expected": 72, "errors": errors, "resumed": 0, "runs_with_retries": 0, "infra_failed_attempts": 0},
        "duration": {"this_invocation_seconds": 1500, "invocation_started_at": "t"},
        "aggregate": result,
        "rows": [],
    }


def test_summary_md_lists_every_metric_and_the_gate_verdict():
    result = aggregate_stage1(_design())
    text = render_stage1_md(_summary(result))
    assert "**Verdict: TRIGGERED**" in text
    for spec in METRICS:
        assert f"`{spec.name}`" in text
    for key in GATE_KEYS:
        assert key in text
    assert "72/72 complete" in text

    # Two full_multi runs missing: the gate must say so instead of deciding.
    short = aggregate_stage1(_design()[:-2], expected_runs_per_profile=24)
    undetermined = render_stage1_md(_summary(short, complete=70, errors=2))
    assert "**Verdict: not decided (incomplete data)**" in undetermined
    assert "70/72 complete, 2 errors" in undetermined
    assert "gate not decided" in undetermined
