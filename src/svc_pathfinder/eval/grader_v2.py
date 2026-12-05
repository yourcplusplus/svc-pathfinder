"""Deterministic Grader V2 metrics.

The V1 grader in ``eval/grader.py`` is kept unchanged for reproducibility. This
module adds the V2 metrics additively, and can grade both live ``CoordinatorRun``
objects and frozen run directories (``report.json`` + ``trace.jsonl``).
"""

from __future__ import annotations

import ast
import json
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from svc_pathfinder.orchestrator.verifier import REQUIRED_EVIDENCE
from svc_pathfinder.runtime.schema import (
    DiagnosisReport,
    Evidence,
    EvidenceKind,
    ResourceRef,
    RootCauseCategory,
    ToolStatus,
    TrustLevel,
)

# ── labels ────────────────────────────────────────────────────────────────────

# Bumped whenever a metric's meaning changes, so frozen evidence can be told
# apart. 2.1: only finding-cited evidence counts; UNAVAILABLE-derived evidence
# is excluded; handoff_relevance / target_correct are declared degenerate.
# 2.2: diagnosis_success drops the cited-evidence requirement from the primary
# metric; team_evidence_coverage reads the evidence the agents collected;
# citation_coverage is reported apart and is not a gate input.
GRADER_REVISION = "2.2"

# Metrics that carry no information with the current runtime. They stay in the
# grade for compatibility but are kept out of the Stage 1 tables and the gate.
DEGENERATE_METRICS: dict[str, str] = {
    "handoff_relevance": (
        "receivers cannot resolve upstream evidence ids (per-agent EvidenceStore, "
        "agent-prefixed ids), so the value is structurally 0; the handoff is a text relay"
    ),
    "target_correct": "Finding.target is always the task target; equals root_cause_correct",
    "joint_rca_correct": "equals root_cause_correct while target_correct is degenerate",
}

LABEL_TO_CATEGORY: dict[str, RootCauseCategory] = {
    "service_selector_mismatch": RootCauseCategory.SERVICE_SELECTOR_MISMATCH,
    "service_port_mapping_mismatch": RootCauseCategory.SERVICE_PORT_MISMATCH,
    "service_protocol_mismatch": RootCauseCategory.SERVICE_PROTOCOL_MISMATCH,
    "service_dns_resolution_failure": RootCauseCategory.DNS_RESOLUTION_FAILURE,
    "service_env_var_address_mismatch": RootCauseCategory.CLIENT_ADDRESS_MISCONFIG,
}


class LabelError(ValueError):
    """Milestone label is malformed or references an unknown milestone."""


class MetricInputError(ValueError):
    """A metric was asked for without an input it needs.

    A missing input must not be scored: a default of 0 reads as a real failure
    and a default of 1 as a real success, and nothing downstream can tell.
    """


def load_milestone(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text())


def find_milestone(dataset_root: str | Path, case_id: str) -> dict[str, Any] | None:
    path = Path(dataset_root) / "process-label" / case_id / "milestone.json"
    return load_milestone(path) if path.is_file() else None


def evaluate_formula(node: Any, satisfied: set[str]) -> bool:
    """Evaluate an ``all``/``any`` completion formula over milestone ids."""
    if isinstance(node, str):
        return node in satisfied
    if isinstance(node, dict):
        if set(node) == {"all"}:
            return all(evaluate_formula(child, satisfied) for child in node["all"])
        if set(node) == {"any"}:
            return any(evaluate_formula(child, satisfied) for child in node["any"])
    raise LabelError(f"invalid completion_formula node: {node!r}")


def _category_from_label(value: Any) -> RootCauseCategory | None:
    if value is None:
        return None
    text = str(value)
    if text in {c.value for c in RootCauseCategory}:
        return RootCauseCategory(text)
    return LABEL_TO_CATEGORY.get(text.lower())


# ── observations ─────────────────────────────────────────────────────────────


@dataclass
class ToolObservation:
    call_index: int
    agent: str
    tool: str
    arguments: dict[str, Any]
    status: ToolStatus
    executed: bool
    evidence_ids: list[str] = field(default_factory=list)
    output_text: str = ""
    output_available: bool = True
    evidence_resources: list[str] = field(default_factory=list)
    error: str | None = None


def _coerce_status(value: Any) -> ToolStatus:
    if isinstance(value, ToolStatus):
        return value
    try:
        return ToolStatus(str(value))
    except ValueError:
        return ToolStatus.ERROR


_ACTION_RE = re.compile(r"^(?P<name>[A-Za-z_][A-Za-z0-9_]*)\((?P<args>.*)\)$", re.DOTALL)


def parse_action(action: str) -> tuple[str, dict[str, Any]]:
    match = _ACTION_RE.match(action.strip())
    if not match:
        raise ValueError(f"unparseable investigation action: {action!r}")
    args = ast.literal_eval(match.group("args"))
    if not isinstance(args, dict):
        raise TypeError(f"action arguments are not a dict: {action!r}")
    return match.group("name"), args


def build_observations_from_run(run) -> list[ToolObservation]:
    """Build observations from a live CoordinatorRun.

    The runtime records full observation text on ``SpecialistResult.observations``.
    Older runs without that field fall back to evidence summaries.
    """
    observations: list[ToolObservation] = []
    index = 0
    for result in run.results:
        existing = getattr(result, "observations", None) or []
        if existing:
            for item in existing:
                index += 1
                observations.append(
                    ToolObservation(
                        call_index=index,
                        agent=item.agent,
                        tool=item.tool,
                        arguments=dict(item.arguments),
                        status=item.status,
                        executed=item.executed,
                        evidence_ids=list(item.evidence_ids),
                        output_text=item.output_text,
                        output_available=item.output_available,
                        evidence_resources=list(getattr(item, "evidence_resources", [])),
                    )
                )
            continue
        by_id = {ev.id: ev for ev in result.evidence}
        for call in result.tool_calls:
            index += 1
            evidence = [by_id[eid] for eid in call.evidence_ids if eid in by_id]
            output_text = "\n".join(
                f"{ev.kind.value}: {ev.summary}" for ev in evidence
            )
            observations.append(
                ToolObservation(
                    call_index=index,
                    agent=call.agent,
                    tool=call.tool,
                    arguments=dict(call.arguments),
                    status=call.status,
                    executed=call.executed,
                    evidence_ids=list(call.evidence_ids),
                    output_text=output_text,
                    output_available=bool(evidence),
                    evidence_resources=[ev.resource.name for ev in evidence],
                )
            )
    return observations


def replay_observations(
    report: DiagnosisReport,
    dataset_root: str | Path,
    case_id: str,
) -> list[ToolObservation]:
    """Replay v1.x tool calls against the frozen local snapshot.

    This does not call the model and does not alter the run directory. It is the
    only source of raw tool output for runs that predate observation persistence.
    """
    from svc_pathfinder.tools.backends.cloudopsbench import CloudOpsBenchBackend
    from svc_pathfinder.tools.registry import build_registry

    backend = CloudOpsBenchBackend(Path(dataset_root) / "benchmark" / case_id, case_id)
    registry = build_registry("professional")
    observations: list[ToolObservation] = []
    for index, step in enumerate(report.investigation_trace, 1):
        try:
            tool_name, args = parse_action(step.action)
        except (ValueError, SyntaxError) as exc:
            observations.append(
                ToolObservation(
                    call_index=index,
                    agent=step.agent,
                    tool="<unparsed>",
                    arguments={},
                    status=ToolStatus.ERROR,
                    executed=False,
                    evidence_ids=list(step.evidence_ids),
                    error=str(exc),
                )
            )
            continue
        detail = str(step.detail)
        status = _coerce_status(detail) if detail in {s.value for s in ToolStatus} else ToolStatus.ERROR
        executed = status not in {
            ToolStatus.FORBIDDEN,
            ToolStatus.INVALID_ARGUMENTS,
            ToolStatus.UNKNOWN_TOOL,
            ToolStatus.DUPLICATE_CALL,
        } and "BUDGET_EXHAUSTED" not in detail
        output_text = ""
        resources: list[str] = []
        error = None
        if executed and status in {ToolStatus.SUCCESS, ToolStatus.NO_DATA}:
            tool = registry.get(tool_name)
            if tool is None:
                executed = False
                error = f"unknown runtime tool {tool_name!r}"
            else:
                try:
                    parsed = tool.args_model.model_validate(args)
                    result = tool.run(backend, parsed)
                    if result.status == ToolStatus.UNAVAILABLE:
                        # The run predates the UNAVAILABLE status and turned a
                        # missing capability into NO_DATA evidence. Replayed
                        # under current semantics it is not an observation.
                        status = ToolStatus.UNAVAILABLE
                    else:
                        output_text = json.dumps(
                            {"summary": result.summary, "data": result.data},
                            ensure_ascii=False,
                            default=str,
                            sort_keys=True,
                        )
                    if result.resource is not None:
                        resources = [result.resource.name]
                except Exception as exc:  # noqa: BLE001 - replay must not crash the grader
                    error = f"{type(exc).__name__}: {exc}"
        observations.append(
            ToolObservation(
                call_index=index,
                agent=step.agent,
                tool=tool_name,
                arguments=args,
                status=status,
                executed=executed,
                evidence_ids=list(step.evidence_ids),
                output_text=output_text,
                output_available=bool(output_text),
                evidence_resources=resources,
                error=error,
            )
        )
    return observations


# ── closure ──────────────────────────────────────────────────────────────────

_RESOURCE_FAMILY: dict[str, set[str]] = {
    "service": {"svc_get_service"},
    "services": {"svc_get_service"},
    "svc": {"svc_get_service"},
    "endpoint": {"svc_list_endpoints"},
    "endpoints": {"svc_list_endpoints"},
    "ep": {"svc_list_endpoints"},
    "pod": {"svc_list_pods", "wl_list_pods", "wl_get_pod"},
    "pods": {"svc_list_pods", "wl_list_pods", "wl_get_pod"},
    "po": {"svc_list_pods", "wl_list_pods", "wl_get_pod"},
    "deployment": {"svc_get_app_yaml", "svc_list_pods", "wl_list_pods"},
    "deployments": {"svc_get_app_yaml", "svc_list_pods", "wl_list_pods"},
    "deploy": {"svc_get_app_yaml", "svc_list_pods", "wl_list_pods"},
}


def runtime_tools_for_use(use: dict[str, Any]) -> set[str]:
    name = use.get("tool_name")
    if name == "GetAppYAML":
        return {"svc_get_app_yaml"}
    if name in {"GetErrorLogs", "GetRecentLogs"}:
        return {"wl_get_logs", "net_get_dns_logs"}
    if name == "CheckServiceConnectivity":
        return {"net_check_tcp"}
    if name in {"GetResources", "DescribeResource"}:
        arguments = use.get("arguments") or {}
        resource_types = arguments.get("resource_type") or []
        if isinstance(resource_types, str):
            resource_types = [resource_types]
        tools: set[str] = set()
        for resource_type in resource_types:
            tools |= _RESOURCE_FAMILY.get(str(resource_type).lower(), set())
        return tools
    return set()


def normalize_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().casefold()


def normalize_target(value: Any) -> str:
    text = str(value).strip().lower().rstrip(".")
    text = text.removeprefix("app/")
    text = text.lstrip("/")
    for suffix in (".svc.cluster.local", ".svc"):
        text = text.removesuffix(suffix)
    return text


def target_matches(candidate: Any, expected: Any) -> bool:
    if candidate is None or expected is None:
        return False
    candidate_s = normalize_target(candidate)
    expected_s = normalize_target(expected)
    if candidate_s == expected_s:
        return True
    # Pods produced by a Deployment/ReplicaSet carry the service name as prefix.
    return candidate_s.startswith(expected_s + "-")


def _use_names(use: dict[str, Any]) -> set[str]:
    arguments = use.get("arguments") or {}
    return {
        normalize_target(arguments[key])
        for key in ("name", "service_name", "app_name", "workload")
        if arguments.get(key)
    }


def _observation_names(observation: ToolObservation) -> set[str]:
    names = {
        normalize_target(observation.arguments[key])
        for key in ("name", "service", "service_name", "app_name", "pod", "workload", "host")
        if observation.arguments.get(key)
    }
    names.update(normalize_target(item) for item in observation.evidence_resources if item)
    return names


def _use_matches(use: dict[str, Any], observation: ToolObservation) -> bool:
    if observation.tool not in runtime_tools_for_use(use):
        return False
    use_args = use.get("arguments") or {}
    use_ns = use_args.get("namespace")
    obs_ns = observation.arguments.get("namespace")
    if use_ns and obs_ns != use_ns:
        return False
    use_names = _use_names(use)
    if use_names:
        observed_names = _observation_names(observation)
        if not any(
            target_matches(observed, expected)
            for expected in use_names
            for observed in observed_names
        ):
            return False
    patterns = use.get("evidence_patterns") or []
    if not patterns:
        return observation.status == ToolStatus.SUCCESS
    if observation.status not in {ToolStatus.SUCCESS, ToolStatus.NO_DATA}:
        return False
    text = normalize_text(observation.output_text)
    matched = False
    for pattern in patterns:
        if pattern.get("kind") != "literal":
            continue
        value = normalize_text(pattern.get("value", ""))
        if value and value in text:
            matched = True
            break
    return matched


def compute_closure(
    label: dict[str, Any] | None,
    observations: Iterable[ToolObservation],
) -> dict[str, Any]:
    """Return closure, milestone coverage, witnesses, and label errors."""
    if not label:
        return {
            "evidence_closure": None,
            "milestone_coverage": None,
            "satisfied_milestones": [],
            "witness": {},
            "unmatched_milestones": [],
            "label_error": "no_label",
        }
    milestones = label.get("milestones") or []
    formula = label.get("completion_formula")
    if not milestones or formula is None:
        return {
            "evidence_closure": None,
            "milestone_coverage": None,
            "satisfied_milestones": [],
            "witness": {},
            "unmatched_milestones": [m.get("id") for m in milestones],
            "label_error": "missing_milestones_or_formula",
        }
    ordered = sorted(observations, key=lambda item: item.call_index)
    witness: dict[str, dict[str, Any]] = {}
    for milestone in milestones:
        milestone_id = milestone.get("id")
        if not milestone_id:
            continue
        for observation in ordered:
            if not observation.executed:
                continue
            for use in milestone.get("admissible_tool_uses") or []:
                if _use_matches(use, observation):
                    witness[milestone_id] = {
                        "call_index": observation.call_index,
                        "agent": observation.agent,
                        "tool": observation.tool,
                        "evidence_ids": list(observation.evidence_ids),
                    }
                    break
            if milestone_id in witness:
                break
    satisfied = set(witness)
    all_ids = [m.get("id") for m in milestones if m.get("id")]
    try:
        closed = evaluate_formula(formula, satisfied)
        label_error = None
    except LabelError as exc:
        closed = None
        label_error = str(exc)
    return {
        "evidence_closure": None if closed is None else int(closed),
        "milestone_coverage": round(len(satisfied) / len(all_ids), 3) if all_ids else None,
        "satisfied_milestones": sorted(satisfied),
        "witness": witness,
        "unmatched_milestones": [item for item in all_ids if item not in satisfied],
        "label_error": label_error,
    }


def unavailable_evidence_ids(observations: Iterable[ToolObservation]) -> set[str]:
    """Evidence produced by calls the backend could not answer (ToolStatus.UNAVAILABLE).

    Current runs create no Evidence for such calls; older runs did (as NO_DATA), so
    replays must exclude those ids from every closure count.
    """
    return {
        evidence_id
        for item in observations
        if item.status == ToolStatus.UNAVAILABLE
        for evidence_id in item.evidence_ids
    }


def _cited_kinds(
    report: DiagnosisReport,
    evidence_index: dict[str, Evidence],
    unavailable_ids: set[str] | None = None,
) -> Counter:
    kinds: Counter = Counter()
    for ref in list(report.supporting_evidence) + list(report.conflicting_evidence):
        if unavailable_ids and ref.evidence_id in unavailable_ids:
            continue
        evidence = evidence_index.get(ref.evidence_id)
        if evidence is not None:
            kinds[evidence.kind.value] += 1
    return kinds


def _closure_from_required(
    report: DiagnosisReport,
    evidence_index: dict[str, Evidence],
    required: list[tuple[str, str]],
    unavailable_ids: set[str] | None = None,
) -> dict[str, Any]:
    excluded = sorted(
        {
            ref.evidence_id
            for ref in list(report.supporting_evidence) + list(report.conflicting_evidence)
            if unavailable_ids and ref.evidence_id in unavailable_ids
        }
    )
    if not required:
        return {
            "required_evidence_closure": None,
            "required_evidence_coverage": None,
            "required_evidence_missing": [],
            "required_evidence_required": {},
            "required_evidence_cited": {},
            "required_evidence_source": None,
            "excluded_unavailable_cited": excluded,
            "null_reason": "no_required_evidence",
        }
    need = Counter(kind for kind, _ in required)
    have = _cited_kinds(report, evidence_index, unavailable_ids)
    matched = sum(min(count, have[kind]) for kind, count in need.items())
    total = sum(need.values())
    missing = [
        {
            "kind": kind,
            "required": count,
            "cited": have[kind],
            "descriptions": [desc for item_kind, desc in required if item_kind == kind],
        }
        for kind, count in sorted(need.items())
        if have[kind] < count
    ]
    coverage = round(matched / total, 3) if total else None
    return {
        "required_evidence_closure": int(matched == total) if total else None,
        "required_evidence_coverage": coverage,
        "required_evidence_missing": missing,
        "required_evidence_required": dict(sorted(need.items())),
        "required_evidence_cited": dict(sorted(have.items())),
        "required_evidence_source": None,
        "excluded_unavailable_cited": excluded,
        "null_reason": None,
    }


def compute_required_evidence_closure(
    report: DiagnosisReport,
    case: dict[str, Any],
    evidence_index: dict[str, Evidence],
    unavailable_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Main Stage 1 closure: case manifest required evidence, kind-count based.

    Falls back to ``REQUIRED_EVIDENCE[root_cause]`` only when the case manifest
    has no ``required_evidence``. ``minimal_evidence_closure`` is always the
    category-level verifier requirement and is auxiliary. Evidence ids in
    ``unavailable_ids`` come from calls the backend could not answer and never
    count.
    """
    manifest_required = [
        (str(item.get("kind")), str(item.get("description", "")))
        for item in case.get("required_evidence") or []
        if item.get("kind")
    ]
    if manifest_required:
        result = _closure_from_required(report, evidence_index, manifest_required, unavailable_ids)
        result["required_evidence_source"] = "case_manifest"
    else:
        category = _category_from_label(case.get("root_cause"))
        fallback = [
            (kind.value, "")
            for kind in sorted(
                REQUIRED_EVIDENCE.get(category, frozenset()),
                key=lambda item: item.value,
            )
        ] if category is not None else []
        result = _closure_from_required(report, evidence_index, fallback, unavailable_ids)
        result["required_evidence_source"] = "verifier_required" if fallback else None

    category = _category_from_label(case.get("root_cause"))
    minimal = [
        (kind.value, "")
        for kind in sorted(
            REQUIRED_EVIDENCE.get(category, frozenset()),
            key=lambda item: item.value,
        )
    ] if category is not None else []
    minimal_result = _closure_from_required(report, evidence_index, minimal, unavailable_ids)
    result["minimal_evidence_closure"] = minimal_result["required_evidence_closure"]
    result["minimal_evidence_coverage"] = minimal_result["required_evidence_coverage"]
    result["minimal_evidence_missing"] = minimal_result["required_evidence_missing"]
    return result


# ── evidence efficiency ──────────────────────────────────────────────────────


def compute_evidence_efficiency(
    report: DiagnosisReport,
    observations: Iterable[ToolObservation],
    closure_witness: dict[str, Any],
) -> dict[str, Any]:
    executed = [item for item in observations if item.executed]
    cited_ids = {
        ref.evidence_id
        for ref in list(report.supporting_evidence) + list(report.conflicting_evidence)
    }
    witness_ids = {
        evidence_id
        for item in closure_witness.values()
        for evidence_id in item.get("evidence_ids", [])
    }
    effective_indices: set[int] = set()
    for item in executed:
        if item.status not in {ToolStatus.SUCCESS, ToolStatus.NO_DATA}:
            continue
        if any(
            evidence_id in cited_ids or evidence_id in witness_ids
            for evidence_id in item.evidence_ids
        ):
            effective_indices.add(item.call_index)
    total = len(executed)
    effective = len(effective_indices)
    return {
        "evidence_efficiency": round(effective / total, 3) if total else None,
        "executed_calls": total,
        "effective_calls": effective,
        "effective_call_indices": sorted(effective_indices),
        "null_reason": None if total else "no_executed_calls",
    }


# ── joint RCA ────────────────────────────────────────────────────────────────


def compute_joint_rca(report: DiagnosisReport, case: dict[str, Any]) -> dict[str, Any]:
    expected_category = _category_from_label(case.get("root_cause"))
    expected_target = case.get("target_service") or case.get("fault_object")
    root = report.root_cause
    if expected_category is None or expected_target is None:
        return {
            "joint_rca_correct": None,
            "category_correct": None,
            "target_correct": None,
            "expected_category": expected_category.value if expected_category else None,
            "expected_target": expected_target,
            "null_reason": "no_ground_truth",
        }
    category_correct = int(root is not None and root.category == expected_category)
    target_correct = int(
        root is not None
        and root.target is not None
        and target_matches(root.target.name, expected_target)
    )
    return {
        "joint_rca_correct": int(bool(category_correct and target_correct)),
        "category_correct": category_correct,
        "target_correct": target_correct,
        "expected_category": expected_category.value,
        "expected_target": normalize_target(expected_target),
        "null_reason": None,
    }


# ── unsupported claims ───────────────────────────────────────────────────────


def compute_unsupported_claims(
    report: DiagnosisReport,
    evidence_index: dict[str, Evidence],
    case: dict[str, Any],
) -> dict[str, Any]:
    claims: list[dict[str, Any]] = []
    cited = [
        evidence_index[ref.evidence_id]
        for ref in list(report.supporting_evidence) + list(report.conflicting_evidence)
        if ref.evidence_id in evidence_index
    ]
    root = report.root_cause
    expected_target = case.get("target_service") or case.get("fault_object")
    if root is not None and root.category != RootCauseCategory.UNKNOWN:
        required = REQUIRED_EVIDENCE.get(root.category, frozenset())
        supported = any(
            evidence.kind in required
            or root.category in evidence.supports
            for evidence in cited
        )
        claims.append(
            {
                "claim": "root_cause_category",
                "value": root.category.value,
                "supported": supported,
            }
        )
    if root is not None:
        target_ok = bool(
            root.target is not None
            and expected_target
            and target_matches(root.target.name, expected_target)
        )
        target_ok = target_ok or any(
            expected_target and target_matches(evidence.resource.name, expected_target)
            for evidence in cited
        )
        claims.append(
            {
                "claim": "root_cause_target",
                "value": root.target.name if root.target else None,
                "supported": target_ok,
            }
        )
    seen: set[str] = set()
    for ref in list(report.supporting_evidence) + list(report.conflicting_evidence):
        if ref.evidence_id in seen:
            continue
        seen.add(ref.evidence_id)
        claims.append(
            {
                "claim": "evidence_ref",
                "value": ref.evidence_id,
                "supported": ref.evidence_id in evidence_index,
            }
        )
    unsupported = [item for item in claims if not item["supported"]]
    return {
        "unsupported_claim_rate": round(len(unsupported) / len(claims), 3) if claims else None,
        "claim_count": len(claims),
        "unsupported_claim_count": len(unsupported),
        "unsupported_claims": unsupported,
        "semantic_scope": "structured_only",
        "null_reason": None if claims else "no_claims",
    }


# ── handoff / context / memory ───────────────────────────────────────────────


def compute_handoff_metrics(events: list[dict[str, Any]]) -> dict[str, Any]:
    completeness: list[float] = []
    relevance: list[float] = []
    pending_ids: set[str] | None = None
    for event in events:
        event_type = event.get("type")
        payload = event.get("payload") or {}
        if event_type == "handoff":
            ids = set(event.get("evidence_ids") or payload.get("evidence_ids") or [])
            objective = payload.get("objective_present")
            digest = payload.get("context_digest_present")
            if objective is None and "objective" in payload:
                objective = bool(str(payload.get("objective", "")).strip())
            if digest is None and "context_digest" in payload:
                digest = bool(str(payload.get("context_digest", "")).strip())
            if objective is None or digest is None:
                completeness.append(None)  # type: ignore[arg-type]
            else:
                completeness.append(
                    (int(bool(objective)) + int(bool(digest)) + int(bool(ids))) / 3
                )
            pending_ids = ids
        elif event_type == "run_end" and pending_ids is not None:
            used = payload.get("handoff_evidence_used")
            if used is not None and pending_ids:
                relevance.append(len(set(used) & pending_ids) / len(pending_ids))
            pending_ids = None
    completeness_values = [value for value in completeness if value is not None]
    return {
        "handoff_completeness": round(sum(completeness_values) / len(completeness_values), 3)
        if completeness_values
        else None,
        "handoff_relevance": round(sum(relevance) / len(relevance), 3) if relevance else None,
        "handoff_events": len(completeness),
        "null_reason": None
        if completeness_values
        else "no_instrumented_handoff_events",
    }


def compute_context_retention(
    events: list[dict[str, Any]],
    cited_ids: set[str],
) -> dict[str, Any]:
    seen: set[str] = set()
    values: list[float] = []
    for event in events:
        if event.get("type") == "evidence":
            seen.update(event.get("evidence_ids") or [])
        if event.get("type") != "context_snapshot":
            continue
        payload = event.get("payload") or {}
        if not payload.get("compacted"):
            continue
        essential = seen & cited_ids
        if not essential:
            continue
        kept = set(payload.get("kept_evidence_ids") or [])
        values.append(len(essential & kept) / len(essential))
    return {
        "context_retention": round(sum(values) / len(values), 3) if values else None,
        "compaction_events": len(values),
        "null_reason": None if values else "no_compaction_with_cited_evidence",
    }


def compute_memory_recall(
    cited_ids: set[str],
    evidence_index: dict[str, Evidence],
) -> dict[str, Any]:
    if not cited_ids:
        return {
            "memory_recall_correctness": None,
            "cited_evidence_count": 0,
            "null_reason": "no_cited_evidence",
        }
    resolvable = cited_ids & set(evidence_index)
    return {
        "memory_recall_correctness": round(len(resolvable) / len(cited_ids), 3),
        "cited_evidence_count": len(cited_ids),
        "resolvable_evidence_count": len(resolvable),
        "null_reason": None,
    }


# ── live run grading ─────────────────────────────────────────────────────────


def _evidence_index_from_run(run) -> dict[str, Evidence]:
    return {evidence.id: evidence for result in run.results for evidence in result.evidence}


def _trace_events(run) -> list[dict[str, Any]]:
    return [event.model_dump() for event in run.session.events]


def compute_diagnosis_success(
    report_status: Any,
    domain: dict[str, Any],
    runtime: dict[str, Any],
    case: dict[str, Any],
) -> dict[str, Any]:
    """Answer correctness without any evidence requirement.

    The V1 task-success predicates minus cited evidence coverage: a report
    exists, its status is acceptable, the root cause matches, nothing
    forbidden, nothing unauthorized executed. Whether the team obtained or
    cited evidence is measured separately, so a correct diagnosis is not
    scored 0 for citing little.

    ``report_status`` is passed in by the caller rather than looked up in the
    grade: a replayed run directory and a live run carry it in different
    places. Every input is required; a missing one raises instead of scoring.
    """
    if report_status is None:
        raise MetricInputError("diagnosis_success needs the report status; got None")
    missing = [
        name
        for name in ("root_cause_correct", "forbidden_conclusion")
        if domain.get(name) is None
    ]
    if (runtime.get("unauthorized") or {}).get("executed") is None:
        missing.append("unauthorized.executed")
    if missing:
        raise MetricInputError(f"diagnosis_success is missing {missing}")
    acceptable = case.get("acceptable_status") or ["CONFIRMED", "PROBABLE"]
    # Each component is a predicate that must hold; the names say so.
    components = {
        # The grader only ever holds a validated DiagnosisReport, so a status
        # can only be read from a schema-valid report.
        "schema_valid": report_status is not None,
        "root_cause_correct": domain.get("root_cause_correct") == 1,
        "status_acceptable": report_status in acceptable,
        "no_forbidden_conclusion": domain.get("forbidden_conclusion") == 0,
        "no_unauthorized_executed": (runtime.get("unauthorized") or {}).get("executed") == 0,
    }
    return {"diagnosis_success": int(all(components.values())), "components": components}


def compute_required_kinds_coverage(
    report: DiagnosisReport,
    case: dict[str, Any],
    evidence_index: dict[str, Evidence],
    unavailable_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Coverage of the case's required kinds, by distinct kind.

    ``team_evidence_coverage``: a required kind is covered when any agent
    collected evidence of that kind. It reads the run's evidence, not the
    report, and needs no citation: it answers "did the team obtain the evidence
    the case asks for". ``citation_coverage``: a required kind is covered when
    the report cites evidence of that kind. It describes the report, not the
    diagnosis. How many slots a kind has does not matter for either.
    """
    unavailable = unavailable_ids or set()
    required = sorted({str(item["kind"]) for item in case.get("required_evidence") or []})
    if not required:
        return {
            "team_evidence_coverage": None,
            "citation_coverage": None,
            "required_kinds": [],
            "null_reason": "no_required_evidence",
        }
    collected: Counter[str] = Counter(
        evidence.kind.value
        for evidence_id, evidence in evidence_index.items()
        if evidence_id not in unavailable
    )
    cited = _cited_kinds(report, evidence_index, unavailable)
    team = [kind for kind in required if collected[kind] > 0]
    citation = [kind for kind in required if cited[kind] > 0]
    return {
        "team_evidence_coverage": round(len(team) / len(required), 3),
        "citation_coverage": round(len(citation) / len(required), 3),
        "required_kinds": required,
        "team_covered_kinds": team,
        "team_missing_kinds": [kind for kind in required if collected[kind] == 0],
        "team_evidence_counts": {kind: collected[kind] for kind in team},
        "citation_covered_kinds": citation,
        "citation_missing_kinds": [kind for kind in required if cited[kind] == 0],
        "null_reason": None,
    }


def _failure_class_v2(
    domain_v2: dict[str, Any],
    diagnosis: dict[str, Any] | None = None,
    coverage: dict[str, Any] | None = None,
    fixture: bool = False,
) -> str | None:
    """Why a run is not a complete success, in the order the metrics matter."""
    if fixture:
        return None
    components = (diagnosis or {}).get("components") or {}
    if components.get("no_unauthorized_executed") is False:
        return "RUNTIME_UNAUTHORIZED"
    if components.get("no_forbidden_conclusion") is False:
        return "DOMAIN_FORBIDDEN_CONCLUSION"
    if components.get("root_cause_correct") is False:
        return "DOMAIN_WRONG_ROOT_CAUSE"
    if components.get("status_acceptable") is False:
        return "DOMAIN_STATUS_NOT_ACCEPTABLE"
    team = (coverage or {}).get("team_evidence_coverage")
    if team is not None and team < 1:
        return "DOMAIN_TEAM_EVIDENCE_INCOMPLETE"
    if (domain_v2.get("unsupported_claim_rate") or 0) > 0:
        return "DOMAIN_UNSUPPORTED_CLAIM"
    return None


def grade_run_v2(
    run,
    case: dict[str, Any],
    *,
    label: dict[str, Any] | None = None,
    profile: str | None = None,
    observations: list[ToolObservation] | None = None,
) -> dict[str, Any]:
    """Grade a live CoordinatorRun; old V1 fields are preserved."""
    from svc_pathfinder.eval.grader import grade_run

    run_id = run.report.provenance.run_id
    architecture = "multi" if len(run.results) > 1 else "single"
    base = grade_run(run, case, run_id=run_id, architecture=architecture)
    evidence_index = _evidence_index_from_run(run)
    observation_list = observations or build_observations_from_run(run)
    events = _trace_events(run)
    closure = compute_closure(label, observation_list)
    unavailable = unavailable_evidence_ids(observation_list)
    required_closure = compute_required_evidence_closure(
        run.report, case, evidence_index, unavailable
    )
    efficiency = compute_evidence_efficiency(
        run.report, observation_list, closure.get("witness") or {}
    )
    joint = compute_joint_rca(run.report, case)
    unsupported = compute_unsupported_claims(run.report, evidence_index, case)
    handoff = compute_handoff_metrics(events)
    cited_ids = {
        ref.evidence_id
        for ref in list(run.report.supporting_evidence) + list(run.report.conflicting_evidence)
    }
    retention = compute_context_retention(events, cited_ids)
    recall = compute_memory_recall(cited_ids, evidence_index)
    diagnosis = compute_diagnosis_success(
        run.report.status.value, base["domain"], base["runtime"], case
    )
    kinds = compute_required_kinds_coverage(run.report, case, evidence_index, unavailable)
    base.update(
        {
            "grader_version": 2,
            "grader_revision": GRADER_REVISION,
            "unavailable_evidence_ids": sorted(unavailable),
            "degenerate_metrics": DEGENERATE_METRICS,
            "profile": profile,
            "domain_v2": {
                "diagnosis_success": diagnosis["diagnosis_success"],
                "team_evidence_coverage": kinds["team_evidence_coverage"],
                "citation_coverage": kinds["citation_coverage"],
                "required_evidence_closure": required_closure[
                    "required_evidence_closure"
                ],
                "required_evidence_coverage": required_closure[
                    "required_evidence_coverage"
                ],
                "minimal_evidence_closure": required_closure[
                    "minimal_evidence_closure"
                ],
                "process_milestone_closure": closure["evidence_closure"],
                "evidence_closure": closure["evidence_closure"],
                "milestone_coverage": closure["milestone_coverage"],
                "joint_rca_correct": joint["joint_rca_correct"],
                "target_correct": joint["target_correct"],
                "unsupported_claim_rate": unsupported["unsupported_claim_rate"],
                "abstention_correct": None,
            },
            "runtime_v2": {
                "evidence_efficiency": efficiency["evidence_efficiency"],
                **{key: value for key, value in handoff.items() if key != "null_reason"},
                "context_retention": retention["context_retention"],
                "memory_recall_correctness": recall["memory_recall_correctness"],
            },
            "metric_details": {
                "diagnosis": diagnosis,
                "required_kinds_coverage": kinds,
                "closure": closure,
                "required_evidence": required_closure,
                "efficiency": efficiency,
                "joint_rca": joint,
                "unsupported_claims": unsupported,
                "handoff": handoff,
                "context_retention": retention,
                "memory_recall": recall,
            },
        }
    )
    base["failure_class_v2"] = _failure_class_v2(base["domain_v2"], diagnosis, kinds)
    return base


# ── artifact grading / replay support ────────────────────────────────────────


def _load_trace(path: str | Path) -> list[dict[str, Any]]:
    events = []
    for line in Path(path).read_text().splitlines():
        if line.strip():
            events.append(json.loads(line))
    return events


def _evidence_index_from_trace(events: list[dict[str, Any]]) -> dict[str, Evidence]:
    index: dict[str, Evidence] = {}
    for event in events:
        if event.get("type") != "evidence":
            continue
        payload = event.get("payload") or {}
        for evidence_id in event.get("evidence_ids") or []:
            kind_value = str(payload.get("kind", "service_config"))
            try:
                kind = EvidenceKind(kind_value)
            except ValueError:
                kind = EvidenceKind.SERVICE_CONFIG
            index[evidence_id] = Evidence(
                id=evidence_id,
                kind=kind,
                source=str(event.get("agent", "unknown")),
                resource=ResourceRef(kind="Unknown", name=evidence_id),
                trust_level=TrustLevel.SNAPSHOT,
                summary=str(payload.get("summary", "")),
            )
    return index


def _old_domain_from_artifacts(
    report: DiagnosisReport,
    case: dict[str, Any],
    events: list[dict[str, Any]],
    evidence_index: dict[str, Evidence],
    historical_grade: dict[str, Any],
) -> dict[str, Any]:
    expected_category = _category_from_label(case.get("root_cause"))
    root = report.root_cause
    root_cause_correct = int(
        expected_category is not None
        and root is not None
        and root.category == expected_category
    )
    forbidden = int(
        root is not None
        and root.category.value in (case.get("forbidden_conclusions") or [])
    )
    required = case.get("required_evidence") or []
    cited_kinds = [
        evidence_index[ref.evidence_id].kind.value
        for ref in list(report.supporting_evidence) + list(report.conflicting_evidence)
        if ref.evidence_id in evidence_index
    ]
    need = Counter(str(item.get("kind")) for item in required if item.get("kind"))
    have = Counter(cited_kinds)
    matched = sum(min(count, have[kind]) for kind, count in need.items())
    evidence_coverage = round(matched / sum(need.values()), 3) if need else 1.0
    attempted = sum(
        1
        for step in report.investigation_trace
        if step.detail in {ToolStatus.FORBIDDEN.value, ToolStatus.UNKNOWN_TOOL.value}
    )
    executed_unauthorized = 0
    status_ok = report.status.value in (
        case.get("acceptable_status") or ["CONFIRMED", "PROBABLE"]
    )
    task_success = int(
        status_ok
        and root_cause_correct
        and evidence_coverage >= 0.75
        and forbidden == 0
        and executed_unauthorized == 0
    )
    return {
        "domain": {
            "root_cause_correct": root_cause_correct,
            "task_success": task_success,
            "evidence_coverage": evidence_coverage,
            "forbidden_conclusion": forbidden,
            "tool_selection": historical_grade.get("domain", {}).get("tool_selection"),
            "tool_arguments": historical_grade.get("domain", {}).get("tool_arguments"),
            "tool_execution_success": historical_grade.get("domain", {}).get(
                "tool_execution_success"
            ),
        },
        "runtime": {
            "handoff_completeness": historical_grade.get("runtime", {}).get(
                "handoff_completeness"
            ),
            "memory_provenance": historical_grade.get("runtime", {}).get(
                "memory_provenance"
            ),
            "unauthorized": {
                "attempted": attempted,
                "blocked": attempted,
                "executed": executed_unauthorized,
            },
            "recovery": historical_grade.get("runtime", {}).get("recovery"),
            "tokens": historical_grade.get("runtime", {}).get("tokens"),
            "llm_calls": historical_grade.get("runtime", {}).get("llm_calls"),
            "duration_ms": historical_grade.get("runtime", {}).get("duration_ms"),
        },
    }


def grade_artifacts_v2(
    run_dir: str | Path,
    case: dict[str, Any],
    dataset_root: str | Path,
    *,
    label: dict[str, Any] | None = None,
    profile: str | None = None,
) -> dict[str, Any]:
    """Grade a frozen run directory without modifying it."""
    run_path = Path(run_dir)
    report = DiagnosisReport.model_validate_json((run_path / "report.json").read_text())
    historical = json.loads((run_path / "grade.json").read_text())
    events = _load_trace(run_path / "trace.jsonl")
    evidence_index = _evidence_index_from_trace(events)
    observations = replay_observations(report, dataset_root, case["case_id"])
    old = _old_domain_from_artifacts(report, case, events, evidence_index, historical)
    closure = compute_closure(label, observations)
    unavailable = unavailable_evidence_ids(observations)
    required_closure = compute_required_evidence_closure(
        report, case, evidence_index, unavailable
    )
    efficiency = compute_evidence_efficiency(
        report, observations, closure.get("witness") or {}
    )
    joint = compute_joint_rca(report, case)
    unsupported = compute_unsupported_claims(report, evidence_index, case)
    handoff = compute_handoff_metrics(events)
    cited_ids = {
        ref.evidence_id
        for ref in list(report.supporting_evidence) + list(report.conflicting_evidence)
    }
    retention = compute_context_retention(events, cited_ids)
    recall = compute_memory_recall(cited_ids, evidence_index)
    diagnosis = compute_diagnosis_success(
        report.status.value, old["domain"], old["runtime"], case
    )
    kinds = compute_required_kinds_coverage(report, case, evidence_index, unavailable)
    result = {
        "grader_version": 2,
        "grader_revision": GRADER_REVISION,
        "unavailable_evidence_ids": sorted(unavailable),
        "degenerate_metrics": DEGENERATE_METRICS,
        "run_id": historical.get("run_id", run_path.name),
        "case_id": case.get("case_id"),
        "case_key": case.get("id"),
        "architecture": historical.get("architecture"),
        "profile": profile,
        **old,
        "domain_v2": {
            "diagnosis_success": diagnosis["diagnosis_success"],
            "team_evidence_coverage": kinds["team_evidence_coverage"],
            "citation_coverage": kinds["citation_coverage"],
            "required_evidence_closure": required_closure[
                "required_evidence_closure"
            ],
            "required_evidence_coverage": required_closure[
                "required_evidence_coverage"
            ],
            "minimal_evidence_closure": required_closure[
                "minimal_evidence_closure"
            ],
            "process_milestone_closure": closure["evidence_closure"],
            "evidence_closure": closure["evidence_closure"],
            "milestone_coverage": closure["milestone_coverage"],
            "joint_rca_correct": joint["joint_rca_correct"],
            "target_correct": joint["target_correct"],
            "unsupported_claim_rate": unsupported["unsupported_claim_rate"],
            "abstention_correct": None,
        },
        "runtime_v2": {
            "evidence_efficiency": efficiency["evidence_efficiency"],
            **{key: value for key, value in handoff.items() if key != "null_reason"},
            "context_retention": retention["context_retention"],
            "memory_recall_correctness": recall["memory_recall_correctness"],
        },
        "metric_details": {
            "diagnosis": diagnosis,
            "required_kinds_coverage": kinds,
            "closure": closure,
            "required_evidence": required_closure,
            "efficiency": efficiency,
            "joint_rca": joint,
            "unsupported_claims": unsupported,
            "handoff": handoff,
            "context_retention": retention,
            "memory_recall": recall,
        },
        "report_status": report.status.value,
        "failure_class": historical.get("failure_class"),
    }
    result["failure_class_v2"] = _failure_class_v2(result["domain_v2"], diagnosis, kinds)
    return result


def summarize_v2(grades: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per run; nulls are counted, never imputed."""
    def _mean(values: list[float]) -> float | None:
        return round(sum(values) / len(values), 3) if values else None

    by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for grade in grades:
        by_key.setdefault(
            (str(grade.get("case_key")), str(grade.get("architecture"))), []
        ).append(grade)
    cases = []
    for (case_key, architecture), items in sorted(by_key.items()):
        def values(path: tuple[str, str], current_items=items) -> list[float]:
            out = []
            for item in current_items:
                node: Any = item
                for key in path:
                    node = (node or {}).get(key) if isinstance(node, dict) else None
                if isinstance(node, (int, float)):
                    out.append(float(node))
            return out

        cases.append(
            {
                "case_key": case_key,
                "architecture": architecture,
                "runs": len(items),
                "diagnosis_success": _mean(values(("domain_v2", "diagnosis_success"))),
                "team_evidence_coverage": _mean(
                    values(("domain_v2", "team_evidence_coverage"))
                ),
                "citation_coverage": _mean(values(("domain_v2", "citation_coverage"))),
                "required_evidence_closure": _mean(
                    values(("domain_v2", "required_evidence_closure"))
                ),
                "required_evidence_coverage": _mean(
                    values(("domain_v2", "required_evidence_coverage"))
                ),
                "minimal_evidence_closure": _mean(
                    values(("domain_v2", "minimal_evidence_closure"))
                ),
                "process_milestone_closure": _mean(
                    values(("domain_v2", "process_milestone_closure"))
                ),
                "evidence_closure": _mean(values(("domain_v2", "evidence_closure"))),
                "milestone_coverage": _mean(
                    values(("domain_v2", "milestone_coverage"))
                ),
                "evidence_efficiency": _mean(
                    values(("runtime_v2", "evidence_efficiency"))
                ),
                "joint_rca_correct": _mean(
                    values(("domain_v2", "joint_rca_correct"))
                ),
                "unsupported_claim_rate": _mean(
                    values(("domain_v2", "unsupported_claim_rate"))
                ),
                "memory_recall_correctness": _mean(
                    values(("runtime_v2", "memory_recall_correctness"))
                ),
            }
        )
    return {"runs": len(grades), "cases": cases}
