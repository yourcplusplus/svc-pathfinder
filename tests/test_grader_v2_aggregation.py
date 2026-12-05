"""Stage 1 aggregation: run -> per-case mean over reps -> per-profile mean.

Covers GRADER_V2_DESIGN §14 (`test_grader_v2_aggregation.py`) and the §15.2 gate:
binary means, null exclusion with counts, and the per-profile max-min of
team_evidence_coverage for Stage 1b.
"""

import json

import pytest

from svc_pathfinder.eval.aggregate_v2 import (
    FAILURE_METRICS,
    GATE_METRICS,
    METRIC_BY_NAME,
    METRICS,
    NOT_STAGE1_RESULTS,
    PROFILES,
    aggregate_stage1,
    cost_metrics,
    decide_stage1b,
    render_stage1_md,
)

GATE_KEYS = ("diagnosis_success", "team_evidence_coverage")


def _grade(
    profile,
    case_key,
    rep,
    *,
    success=1,
    closure=1,
    efficiency=0.5,
    tokens=100,
    team=None,
    citation=None,
):
    latency = 1000 + rep
    multi = profile == "full_multi"
    return {
        "run_id": f"{profile}-{case_key.lower()}-r{rep}",
        "case_key": case_key,
        "case_id": f"system/service/{case_key}",
        "profile": profile,
        "report_status": "CONFIRMED" if success else "INSUFFICIENT_EVIDENCE",
        "failure_class_v2": None if success else "DOMAIN_WRONG_ROOT_CAUSE",
        "domain": {
            "task_success": success,
            "root_cause_correct": success,
            "forbidden_conclusion": 0,
        },
        "domain_v2": {
            "diagnosis_success": success,
            "team_evidence_coverage": closure if team is None else team,
            "citation_coverage": closure if citation is None else citation,
            "required_evidence_closure": closure,
            "joint_rca_correct": success,
            "target_correct": success,
            "minimal_evidence_closure": closure,
            "process_milestone_closure": closure,
        },
        "runtime_v2": {
            "evidence_efficiency": efficiency,
            "handoff_events": 2 if multi else 0,
            "handoff_completeness": 0.667 if multi else None,
        },
        "runtime": {"unauthorized": {"executed": 0}},
        "stage1": {
            "outcome": "completed",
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


def _infra(grade: dict) -> dict:
    """The same run after the provider stayed down: marked, no model result."""
    grade["stage1"] = {"outcome": "infra_failed", "rep": grade["stage1"]["rep"]}
    grade["domain"] = {"task_success": None, "root_cause_correct": None}
    grade["domain_v2"] = {
        "diagnosis_success": None,
        "team_evidence_coverage": None,
        "citation_coverage": None,
        "required_evidence_closure": None,
    }
    grade["runtime_v2"] = {"evidence_efficiency": None}
    grade["report_status"] = None
    return grade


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
    base = {
        "diagnosis_success": 1.0,
        "team_evidence_coverage": 1.0,
        "evidence_efficiency": 0.5,
        "citation_coverage": 1.0,
    }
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
    assert case_h1["metrics"]["evidence_efficiency"] == {
        "mean": 0.5,
        "mean_exact": 0.5,
        "n_valid": 2,
        "n_null": 1,
    }
    stat = result["profiles"]["full_multi"]["metrics"]["evidence_efficiency"]
    assert stat["mean"] == 0.5
    assert (stat["n_runs_valid"], stat["n_runs_null"]) == (5, 1)
    # No handoff in a single-agent profile: the wiring check says so and stops.
    wiring = aggregate_stage1(
        [_grade("vanilla", "H1", 1), _grade("vanilla", "H2", 1)], profiles=("vanilla",)
    )["wiring"]["handoff"]["vanilla"]
    assert wiring == {"runs_with_handoff": 0, "handoff_completeness": None}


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
    assert metrics["diagnosis_success"]["mean"] == 0.5
    assert metrics["diagnosis_success"]["n_runs_valid"] == 6


def test_a_correct_diagnosis_is_scored_on_its_answer_not_on_what_it_cites():
    """Five right answers out of six show as 5/6 however little they cite."""
    grades = [
        _grade("vanilla", "H1", rep, closure=0, citation=0, team=0.667)
        for rep in (1, 2, 3)
    ] + [_grade("vanilla", "H2", 1, closure=0, citation=0, team=0.667)] * 2 + [
        _grade("vanilla", "H2", 3, success=0, closure=0, citation=0, team=0.667)
    ]
    metrics = aggregate_stage1(grades, profiles=("vanilla",))["profiles"]["vanilla"]["metrics"]
    assert metrics["diagnosis_success"]["mean"] == 0.833
    assert metrics["diagnosis_success"]["mean_exact"] == pytest.approx(5 / 6)
    assert metrics["team_evidence_coverage"]["mean"] == 0.667
    assert metrics["citation_coverage"]["mean"] == 0.0
    assert metrics["required_evidence_closure"]["mean"] == 0.0


def test_gate_triggers_only_when_all_three_conditions_hold():
    assert GATE_METRICS == ("diagnosis_success", "team_evidence_coverage")
    assert decide_stage1b(_balanced_out())["triggered"] is True

    floor = decide_stage1b(_balanced_out(vanilla={"team_evidence_coverage": 0.917}))
    assert floor["triggered"] is False
    assert floor["conditions"] == {
        "diagnosis_success_floor": True,
        "team_evidence_coverage_floor": False,
        "team_evidence_coverage_spread": False,
    }

    success = decide_stage1b(_balanced_out(full_multi={"diagnosis_success": 0.917}))
    assert success["conditions"]["diagnosis_success_floor"] is False
    assert success["triggered"] is False


def test_efficiency_and_citation_spreads_are_reported_next_to_the_gate_not_gated():
    wide = decide_stage1b(
        _balanced_out(
            vanilla={"evidence_efficiency": 0.4, "citation_coverage": 0.5},
            full_multi={"evidence_efficiency": 0.6, "citation_coverage": 1.0},
        )
    )
    assert wide["spreads"] == {"team_evidence_coverage": 0.0}
    assert wide["reported"]["spreads"] == {
        "evidence_efficiency": 0.2,
        "citation_coverage": 0.5,
    }
    assert wide["triggered"] is True


def test_team_coverage_spread_is_strictly_below_the_limit():
    edge = decide_stage1b(_balanced_out(vanilla={"team_evidence_coverage": 0.95}))
    assert edge["spreads"]["team_evidence_coverage"] == 0.05
    assert edge["conditions"]["team_evidence_coverage_floor"] is True  # 0.95 is a floor
    assert edge["conditions"]["team_evidence_coverage_spread"] is False  # < 0.05 is not met
    assert edge["triggered"] is False


def test_gate_is_not_decided_on_incomplete_data():
    values = {"diagnosis_success": 1.0, "team_evidence_coverage": 1.0}
    out = _profile_out({profile: values for profile in PROFILES})
    out["full_multi"]["runs"] = 22
    gate = decide_stage1b(out, expected_runs_per_profile=24)
    assert gate["triggered"] is None
    assert gate["complete"] is False
    assert all(gate["conditions"].values())
    assert any("incomplete" in note for note in gate["notes"])


def test_gate_notes_profiles_with_fewer_valid_runs_for_each_gate_metric():
    values = {"diagnosis_success": 1.0, "team_evidence_coverage": 1.0}
    out = _profile_out({profile: values for profile in PROFILES}, valid=23)
    gate = decide_stage1b(out, expected_runs_per_profile=24)
    assert gate["complete"] is True
    assert gate["triggered"] is True
    assert "vanilla: diagnosis_success valid runs 23 < 24 (1 null excluded, not imputed)" in (
        gate["notes"]
    )
    assert "full_multi: team_evidence_coverage valid runs 23 < 24" in (
        "\n".join(gate["notes"])
    )


def test_gate_is_decided_on_unrounded_means():
    """A mean that only rounds to the floor does not pass it."""
    below_floor = _balanced_out(vanilla={"team_evidence_coverage": 0.95})
    below_floor["vanilla"]["metrics"]["team_evidence_coverage"]["mean_exact"] = 0.9496
    gate = decide_stage1b(below_floor)
    assert gate["values"]["team_evidence_coverage"]["vanilla"] == 0.95  # display
    assert gate["conditions"]["team_evidence_coverage_floor"] is False
    assert gate["triggered"] is False

    # A spread that only rounds to the limit passes it.
    within = _balanced_out(vanilla={"team_evidence_coverage": 0.95})
    within["vanilla"]["metrics"]["team_evidence_coverage"]["mean_exact"] = 0.9504
    gate = decide_stage1b(within)
    assert gate["spreads"]["team_evidence_coverage"] == 0.05
    assert gate["spreads_exact"]["team_evidence_coverage"] == pytest.approx(0.0496)
    assert gate["conditions"]["team_evidence_coverage_spread"] is True
    assert gate["triggered"] is True

    # The same aggregate, end to end: per-case means are never rounded early.
    grades = [
        _grade("vanilla", "H1", 1, team=1),
        _grade("vanilla", "H1", 2, team=1),
        _grade("vanilla", "H1", 3, team=1),
        _grade("vanilla", "H2", 1, team=1),
        _grade("vanilla", "H2", 2, team=0),
        _grade("vanilla", "H2", 3, team=1),
    ]
    stat = aggregate_stage1(grades, profiles=("vanilla",))["profiles"]["vanilla"]["metrics"]
    assert stat["team_evidence_coverage"]["mean"] == 0.833
    assert stat["team_evidence_coverage"]["mean_exact"] == pytest.approx(5 / 6)


def test_infra_runs_are_excluded_listed_and_scored_as_failures_in_sensitivity():
    grades = _design()
    # The provider stayed down for two full_multi reps of H1.
    for grade in grades:
        if grade["run_id"] in ("full_multi-h1-r1", "full_multi-h1-r2"):
            _infra(grade)
    result = aggregate_stage1(grades, expected_runs_per_profile=24)

    # Primary: untouched by runs that have no model result.
    multi = result["profiles"]["full_multi"]
    assert (multi["runs"], multi["infra_runs"]) == (22, 2)
    assert multi["metrics"]["team_evidence_coverage"]["mean_exact"] == 1.0
    assert multi["metrics"]["team_evidence_coverage"]["n_runs_null"] == 0
    assert multi["outcomes"] == {"completed": 22}
    assert result["runs"] == 70
    assert result["infra"] == {
        "runs": 2,
        "run_ids": ["full_multi-h1-r1", "full_multi-h1-r2"],
        "by_profile": {
            "vanilla": [],
            "enhanced_single": [],
            "full_multi": ["full_multi-h1-r1", "full_multi-h1-r2"],
        },
    }
    case = next(
        row for row in result["cases"] if (row["case_key"], row["profile"]) == ("H1", "full_multi")
    )
    assert (case["reps"], case["infra_reps"]) == (1, 2)

    # Complete once every planned run is graded or marked; primary gate holds.
    gate = result["stage1b"]
    assert gate["complete"] is True
    assert gate["triggered"] is True
    assert any(
        note.startswith("full_multi: diagnosis_success valid runs 22 < 24")
        and "2 marked INFRA excluded from primary, see sensitivity" in note
        for note in gate["notes"]
    )
    # Sensitivity: each INFRA run is 0 on every outcome metric.
    view = result["sensitivity"]["infra_as_failure"]
    assert view["values"]["team_evidence_coverage"]["full_multi"] == 0.917
    assert view["values"]["diagnosis_success"]["full_multi"] == 0.917
    assert view["conditions"]["team_evidence_coverage_floor"] is False
    assert view["triggered"] is False
    # Every higher-is-better outcome is scored 0 there; safety and runtime are not.
    assert {"diagnosis_success", "team_evidence_coverage", "citation_coverage"} <= set(
        FAILURE_METRICS
    )
    assert not {"unauthorized_executed", "context_retention", "tokens_per_task"} & set(
        FAILURE_METRICS
    )


def test_infra_runs_make_the_gate_undecided_until_marked_or_graded():
    """An INFRA run without a grade record is a gap, not a silent exclusion."""
    grades = [grade for grade in _design() if grade["run_id"] != "full_multi-h1-r1"]
    result = aggregate_stage1(grades, expected_runs_per_profile=24)
    assert result["stage1b"]["complete"] is False
    assert result["stage1b"]["triggered"] is None


def test_gate_reports_a_null_metric_instead_of_guessing():
    out = _balanced_out()
    out["vanilla"]["metrics"]["team_evidence_coverage"]["mean"] = None
    gate = decide_stage1b(out)
    assert gate["triggered"] is False
    assert gate["spreads"]["team_evidence_coverage"] is None
    assert "vanilla: team_evidence_coverage is null" in gate["notes"]

    # A reported spread with a null in it is null, not 0.
    out = _balanced_out()
    out["vanilla"]["metrics"]["evidence_efficiency"]["mean"] = None
    gate = decide_stage1b(out)
    assert gate["reported"]["spreads"]["evidence_efficiency"] is None
    assert gate["triggered"] is True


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
        "wiring",
        "stage1b",
        "infra",
    }
    assert len(result["cases"]) == 24
    for profile in PROFILES:
        assert result["profiles"][profile]["runs"] == 24
        assert result["profiles"][profile]["metrics"]["diagnosis_success"]["mean"] == 1.0
    assert result["profiles"]["vanilla"]["metrics"]["tokens_per_task"]["mean"] == 110.0
    assert result["profiles"]["full_multi"]["metrics"]["e2e_latency_ms"]["mean"] == 1002
    # The handoff is a wiring check: present exactly where the profile has one.
    assert result["wiring"]["handoff"] == {
        "vanilla": {"runs_with_handoff": 0, "handoff_completeness": None},
        "enhanced_single": {"runs_with_handoff": 0, "handoff_completeness": None},
        "full_multi": {"runs_with_handoff": 24, "handoff_completeness": 0.667},
    }
    assert result["infra"]["runs"] == 0
    assert "sensitivity" not in result
    # root_cause_correct replaced the degenerate joint RCA in the main table.
    assert result["profiles"]["vanilla"]["metrics"]["root_cause_correct"]["mean"] == 1.0
    assert {
        "joint_rca_correct",
        "target_correct",
        "handoff_relevance",
        "handoff_completeness",
    } == set(NOT_STAGE1_RESULTS) - set(METRIC_BY_NAME)
    gate = result["stage1b"]
    assert gate["complete"] is True
    # The 0.2 efficiency spread is reported next to the gate; it is no condition.
    assert gate["triggered"] is True
    assert gate["spreads"] == {"team_evidence_coverage": 0.0}
    assert gate["reported"]["spreads_exact"] == {
        "evidence_efficiency": pytest.approx(0.2),
        "citation_coverage": 0.0,
    }


def test_pairwise_deltas_and_per_case_signs():
    result = aggregate_stage1(
        _design(vanilla={"efficiency": 0.4}, enhanced_single={"efficiency": 0.5})
    )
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
        {
            "input_tokens": 31574,
            "output_tokens": 2335,
            "llm_calls": 6,
            "tool_calls": 18,
            "wall_clock_ms": 1,
        },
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
        "experiment": {
            "experiment_id": "stage1",
            "model_id": "m",
            "temperature": 0.2,
            "git_commit": "abc",
            "stage_config_sha256": "def",
        },
        "run_counts": {
            "complete": complete,
            "expected": 72,
            "errors": errors,
            "resumed": 0,
            "runs_with_retries": 0,
            "infra_failed_attempts": 0,
        },
        "duration": {"this_invocation_seconds": 1500, "invocation_started_at": "t"},
        "aggregate": result,
        "rows": [],
    }


def test_summary_md_lists_every_metric_and_the_gate_verdict():
    result = aggregate_stage1(_design())
    text = render_stage1_md(_summary(result))
    assert "**Verdict: TRIGGERED**" in text
    for spec in METRICS:
        assert f"| {spec.group} | `{spec.name}` |" in text
    for key in GATE_KEYS:
        assert key in text
    assert "72/72 with a model result, 0 marked INFRA, 0 errors" in text
    # Degenerate and handoff scores are explained, not tabled as results.
    for name in NOT_STAGE1_RESULTS:
        assert f"| result | `{name}` |" not in text
        assert f"`{name}`: " in text
    assert "| Case | Profile | Reps | diagnosis_success | root_cause_correct |" in text
    assert "| full_multi | 24 | 0.667 |" in text
    # What the floor means at this size is spelled out, not left to be inferred.
    assert (
        "With 24 runs per profile a per-run 0/1 metric moves in steps of 1/24: "
        "the 0.95 floor on `diagnosis_success` admits at most 1 failed run(s) per profile."
    ) in text
    # Citation quality is reported as such.
    assert "| citation | `citation_coverage` |" in text

    # Two full_multi runs missing: the gate must say so instead of deciding.
    short = aggregate_stage1(_design()[:-2], expected_runs_per_profile=24)
    undetermined = render_stage1_md(_summary(short, complete=70, errors=2))
    assert "**Verdict: not decided (incomplete data)**" in undetermined
    assert "70/72 with a model result, 0 marked INFRA, 2 errors" in undetermined
    assert "gate not decided" in undetermined


def test_summary_md_names_the_model_as_requested_and_as_served():
    result = aggregate_stage1(_design())
    summary = _summary(result)
    summary["experiment"].update(
        model_id_requested="alias-chat", served_models=["served-flash"], temperature=0.2
    )
    text = render_stage1_md(summary)
    assert (
        "- Model: requested alias `alias-chat`, served as `served-flash` "
        "(results are labelled by the served model; temperature 0.2)" in text
    )
    # More than one served model: there is no single label and the summary says so.
    summary["experiment"]["served_models"] = ["served-a", "served-b"]
    assert "served by more than one model (`served-a`, `served-b`); no single model label" in (
        render_stage1_md(summary)
    )


def test_summary_md_names_infra_runs_and_shows_the_sensitivity_gate():
    grades = _design()
    for grade in grades:
        if grade["run_id"] == "full_multi-h1-r1":
            _infra(grade)
    result = aggregate_stage1(grades, expected_runs_per_profile=24)
    summary = _summary(result, complete=71)
    summary["run_counts"]["infra_marked"] = 1
    summary["infra_runs"] = [
        {
            "run_id": "full_multi-h1-r1",
            "case_key": "H1",
            "profile": "full_multi",
            "infra_kind": "provider_unavailable",
            "error": "LLM_ERROR: LLMHTTPError: LLM HTTP 503: upstream",
        }
    ]
    summary["retry_cost"] = {
        "tokens": 1200,
        "tool_calls": 0,
        "llm_calls": 3,
        "e2e_latency_ms": 9000,
        "attempts": 3,
    }
    # A wall-clock stop made of normal-speed calls is a scored BUDGET failure.
    summary["rows"] = [
        {
            "run_id": "full_multi-h1-r2",
            "case_key": "H1",
            "profile": "full_multi",
            "diagnosis_success": 0,
            "outcome": "budget_timeout",
            "agent_errors": ["WALL_CLOCK_EXHAUSTED"],
        }
    ]
    summary["run_counts"]["budget_timeouts"] = 1
    text = render_stage1_md(summary)

    assert (
        "71/72 with a model result, 1 marked INFRA, 0 errors, 1 wall-clock stops, 0 not run" in text
    )
    assert "### diagnosis_success != 1" in text
    assert "| full_multi-h1-r2 | H1 | full_multi |" in text
    assert "WALL_CLOCK_EXHAUSTED" in text
    assert "## Sensitivity: INFRA runs counted as failures" in text
    assert "full_multi-h1-r1" in text
    assert "**Verdict in this view: TRIGGERED**" in text  # one failure still clears 0.95
    assert (
        "| full_multi-h1-r1 | H1 | full_multi | "
        "provider_unavailable: LLM_ERROR: LLMHTTPError: LLM HTTP 503: upstream |" in text
    )
    assert "| H1 | full_multi | 2 (+1 INFRA) |" in text  # the case row names its gap
    assert "Tokens 1200, tool calls 0, LLM calls 3, wall clock 9000 ms over 3 attempt(s)." in text


def test_summary_md_reports_an_aborted_experiment():
    # Eight vanilla runs done, the ninth aborted the experiment: 64 not run.
    result = aggregate_stage1(_design()[:8], expected_runs_per_profile=24, profiles=("vanilla",))
    summary = _summary(result, complete=8)
    summary["abort"] = {
        "reason": "fatal: LLM HTTP 401",
        "run_id": "enhanced_single-h1-r1",
        "pending": 48,
    }
    text = render_stage1_md(summary)
    assert (
        "**ABORTED** at `enhanced_single-h1-r1`: fatal: LLM HTTP 401 (48 planned runs not started)"
        in text
    )
    assert "**Verdict: not decided (incomplete data)**" in text


def test_summary_md_labels_a_requested_stop_as_incomplete():
    result = aggregate_stage1(_design()[:9], expected_runs_per_profile=24)
    summary = _summary(result, complete=9)
    summary["stopped_after"] = {"limit": 9, "started": 9, "remaining": 63}
    text = render_stage1_md(summary)
    assert (
        "**Stopped on request** after 9 new run(s) (`--stop-after 9`); 63 planned run(s) not "
        "started. Incomplete: the gate is not decided and nothing here is a result." in text
    )
    assert "**Verdict: not decided (incomplete data)**" in text


def test_a_restricted_run_is_labelled_as_not_stage1_and_gets_no_verdict():
    result = aggregate_stage1(_design(), expected_runs_per_profile=24)
    summary = _summary(result)
    summary["experiment"]["overrides"] = {"case_keys": ["C5"], "reps": 1}
    text = render_stage1_md(summary)

    assert text.startswith("# Stage 1 runner — restricted run, not Stage 1")
    overrides = summary["experiment"]["overrides"]
    assert (
        f"**Not the pre-registered design.** Overrides: `{json.dumps(overrides)}`. "
        "The Stage 1b gate is not evaluated"
    ) in text
    assert "**Verdict:" not in text
    assert "**Not applicable: this run restricts the design.**" in text
    # The conditions are still computed and shown: that is the wiring check.
    assert "all profiles `diagnosis_success` >= 0.95" in text
    assert "Reported next to the gate, not conditions:" in text
