"""Minimal Badcase Registry: capture, triage, reproduce, fix-link, promote, verify.

This is Evaluation Engineering, not an Agent Runtime module. It stores references
and redacted summaries, never raw benchmark snapshots or credentials.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STATUS_ORDER = [
    "CAPTURED",
    "TRIAGED",
    "REPRODUCED",
    "FIXED",
    "REGRESSION_VERIFIED",
]

CATEGORIES = {
    "planning",
    "tool_calling",
    "runtime",
    "context",
    "memory",
    "evidence",
    "domain",
    "infra",
    "grader",
    "harness",
}

TARGETS = {
    "development_regression",
    "runtime_regression",
    "model_evaluation",
    "frozen_evaluation",
}

_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"(?i)(api[_-]?key\s*[=:]\s*)\S+"),
    re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)\S+"),
]


def redact_text(text: str) -> str:
    redacted = text
    for pattern in _SECRET_PATTERNS:
        redacted = pattern.sub("[REDACTED]", redacted)
    return redacted


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize(value: Any) -> str:
    if value is None:
        return "none"
    text = re.sub(r"\d+", "#", str(value).lower())
    return re.sub(r"\s+", "_", text.strip())[:80]


def signature_for(
    *,
    case_id: str,
    profile: str,
    failure_stage: str,
    failure_class: str | None,
    error_code: str | None,
    top_tool_status: str | None,
) -> str:
    return "|".join(
        [
            case_id,
            profile,
            failure_stage,
            failure_class or "none",
            _normalize(error_code),
            _normalize(top_tool_status),
        ]
    )


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:
        return None


@dataclass
class Badcase:
    badcase_id: str
    signature: str
    case_id: str
    profile: str
    failure_stage: str
    failure_class: str | None
    error_code: str | None
    top_tool_status: str | None
    status: str = "CAPTURED"
    category: str | None = None
    symptom: str | None = None
    root_cause: str | None = None
    expected_behavior: str | None = None
    source_type: str = "historical_run"
    source_run_refs: list[str] = field(default_factory=list)
    occurrence_count: int = 1
    fix_commit: str | None = None
    regression_test: str | None = None
    regression_kind: str | None = None
    promoted_target: str | None = None
    test_evidence: dict[str, Any] | None = None
    review_notes: str | None = None
    created_at: str = field(default_factory=_now)
    last_seen: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Badcase":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in data.items() if k in known})


class BadcaseRegistry:
    def __init__(self, root: str | Path = "eval/badcases") -> None:
        self.root = Path(root)
        self.index_path = self.root / "index.jsonl"
        self.incoming = self.root / "incoming"
        self.curated = self.root / "curated"

    # ── persistence ─────────────────────────────────────────────────────────
    def load(self) -> list[Badcase]:
        if not self.index_path.is_file():
            return []
        rows = []
        for line in self.index_path.read_text().splitlines():
            line = line.strip()
            if line:
                rows.append(Badcase.from_dict(json.loads(line)))
        return rows

    def save(self, rows: list[Badcase]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with self.index_path.open("w") as handle:
            for row in rows:
                handle.write(json.dumps(row.to_dict(), ensure_ascii=False) + "\n")

    def _next_id(self, rows: list[Badcase]) -> str:
        numbers = [
            int(row.badcase_id.split("-")[1])
            for row in rows
            if row.badcase_id.startswith("BC-") and row.badcase_id.split("-")[1].isdigit()
        ]
        return f"BC-{max(numbers, default=0) + 1:03d}"

    # ── capture ─────────────────────────────────────────────────────────────
    def capture(
        self,
        run_dir: str | Path,
        *,
        case: dict[str, Any] | None = None,
        expected: bool = False,
        source_type: str = "historical_run",
    ) -> Badcase | None:
        run = Path(run_dir)
        grade = _read_json(run / "grade.json")
        report = _read_json(run / "report.json")
        manifest = _read_json(run / "manifest.json") or {}

        if expected:
            return None
        if grade is not None and grade.get("domain", {}).get("task_success") == 1:
            return None
        if grade is not None and report is not None and case:
            acceptable = set(case.get("acceptable_status") or [])
            status = report.get("status")
            root = (report.get("root_cause") or {}).get("category")
            expected_unknown = root in (None, "UNKNOWN")
            if status in acceptable and (expected_unknown or root == case.get("root_cause")):
                return None

        run_id = grade.get("run_id") if grade else run.name
        case_id = (grade or {}).get("case_id") or (case or {}).get("case_id") or "unknown"
        profile = (
            (manifest.get("profile") or {}).get("name")
            or (case or {}).get("profile")
            or "unknown"
        )
        failure_class = (grade or {}).get("failure_class")
        failure_stage = "runner_crash" if grade is None else "agent_loop"
        tool_calls = []
        for step in (report or {}).get("investigation_trace", []):
            tool_calls.append(step)
        error_code = None
        top_tool_status = None
        if tool_calls:
            top_tool_status = tool_calls[0].get("detail")
        signature = signature_for(
            case_id=case_id,
            profile=profile,
            failure_stage=failure_stage,
            failure_class=failure_class,
            error_code=error_code,
            top_tool_status=top_tool_status,
        )
        rows = self.load()
        existing = next((row for row in rows if row.signature == signature), None)
        if existing is not None:
            existing.occurrence_count += 1
            existing.last_seen = _now()
            ref = redact_text(str(run))
            if ref not in existing.source_run_refs:
                existing.source_run_refs.append(ref)
            self.save(rows)
            return existing

        badcase = Badcase(
            badcase_id=self._next_id(rows),
            signature=signature,
            case_id=case_id,
            profile=profile,
            failure_stage=failure_stage,
            failure_class=failure_class,
            error_code=error_code,
            top_tool_status=top_tool_status,
            source_type=source_type,
            source_run_refs=[redact_text(str(run))],
            symptom=redact_text(
                (report or {}).get("incident_summary")
                or (case or {}).get("query")
                or "no grade.json produced"
            ),
        )
        rows.append(badcase)
        self.save(rows)
        self._write_case(badcase)
        self._append_incoming(badcase)
        return badcase

    def _write_case(self, badcase: Badcase) -> None:
        directory = self.curated / badcase.badcase_id
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "case.json").write_text(
            json.dumps(badcase.to_dict(), indent=2, ensure_ascii=False)
        )

    def _append_incoming(self, badcase: Badcase) -> None:
        self.incoming.mkdir(parents=True, exist_ok=True)
        with (self.incoming / f"{badcase.badcase_id}.json").open("a") as handle:
            handle.write(json.dumps(badcase.to_dict(), ensure_ascii=False) + "\n")

    # ── lifecycle ───────────────────────────────────────────────────────────
    def _get(self, rows: list[Badcase], badcase_id: str) -> Badcase:
        for row in rows:
            if row.badcase_id == badcase_id:
                return row
        raise KeyError(badcase_id)

    def triage(
        self,
        badcase_id: str,
        *,
        category: str,
        root_cause: str,
        expected_behavior: str,
    ) -> Badcase:
        if category not in CATEGORIES:
            raise ValueError(f"unknown category {category!r}")
        rows = self.load()
        row = self._get(rows, badcase_id)
        if row.status != "CAPTURED":
            raise ValueError(f"{badcase_id} is {row.status}, expected CAPTURED")
        row.category = category
        row.root_cause = root_cause
        row.expected_behavior = expected_behavior
        row.status = "TRIAGED"
        self.save(rows)
        self._write_case(row)
        return row

    def reproduce(self, badcase_id: str) -> Badcase:
        rows = self.load()
        row = self._get(rows, badcase_id)
        if row.status != "TRIAGED":
            raise ValueError(f"{badcase_id} is {row.status}, expected TRIAGED")
        directory = self.curated / badcase_id
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "repro.md").write_text(
            "\n".join(
                [
                    f"# {badcase_id} reproduction",
                    "",
                    f"- case: `{row.case_id}`",
                    f"- profile: `{row.profile}`",
                    f"- failure_stage: `{row.failure_stage}`",
                    f"- failure_class: `{row.failure_class}`",
                    f"- source runs: {row.source_run_refs}",
                    "",
                    "Reproduce with the deterministic fixture or ScriptedLLM test linked",
                    "in `regression_test` after the fix. Raw benchmark data stays local.",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        row.status = "REPRODUCED"
        self.save(rows)
        self._write_case(row)
        return row

    def link_fix(
        self,
        badcase_id: str,
        *,
        commit: str,
        test: str,
        regression_kind: str = "deterministic",
    ) -> Badcase:
        rows = self.load()
        row = self._get(rows, badcase_id)
        if row.status != "REPRODUCED":
            raise ValueError(f"{badcase_id} is {row.status}, expected REPRODUCED")
        if not _commit_exists(commit):
            raise ValueError(f"commit {commit!r} not found")
        if not test.strip():
            raise ValueError("regression test node id is required")
        row.fix_commit = commit
        row.regression_test = test
        row.regression_kind = regression_kind
        row.status = "FIXED"
        self.save(rows)
        self._write_case(row)
        return row

    def record_test(
        self,
        badcase_id: str,
        *,
        commit: str,
        test: str,
        passed: bool,
        command: str,
        output_sha256: str,
    ) -> Badcase:
        rows = self.load()
        row = self._get(rows, badcase_id)
        if row.status not in {"FIXED", "REGRESSION_VERIFIED"}:
            raise ValueError(f"{badcase_id} is {row.status}, expected FIXED")
        if not _commit_exists(commit):
            raise ValueError(f"commit {commit!r} not found")
        if test != row.regression_test:
            raise ValueError("test evidence must match regression_test")
        row.test_evidence = {
            "commit": commit,
            "test": test,
            "passed": passed,
            "command": redact_text(command),
            "output_sha256": output_sha256,
            "recorded_at": _now(),
        }
        self.save(rows)
        self._write_case(row)
        return row

    def promote(self, badcase_id: str, *, target: str = "runtime_regression") -> Badcase:
        if target not in TARGETS:
            raise ValueError(f"unknown target {target!r}")
        rows = self.load()
        row = self._get(rows, badcase_id)
        if row.status != "FIXED":
            raise ValueError(f"{badcase_id} is {row.status}, expected FIXED")
        if not row.fix_commit or not _commit_exists(row.fix_commit):
            raise ValueError("FIXED requires an existing fix_commit")
        if not row.regression_test or not _test_exists(row.regression_test):
            raise ValueError("promotion requires an existing regression test")
        evidence = row.test_evidence or {}
        if not evidence.get("passed"):
            raise ValueError("promotion requires a passing test execution record")
        if evidence.get("test") != row.regression_test:
            raise ValueError("test evidence does not match regression_test")
        if not evidence.get("commit") or not _commit_exists(evidence["commit"]):
            raise ValueError("test evidence commit not found")
        row.promoted_target = target
        row.status = "REGRESSION_VERIFIED"
        self.save(rows)
        self._write_case(row)
        return row

    # ── reconciliation ──────────────────────────────────────────────────────
    def reconcile(self, results_root: str | Path) -> int:
        """Capture runs that have no grade.json/report.json (e.g. SIGKILL)."""
        created = 0
        for run_dir in sorted(Path(results_root).glob("*/runs/*")):
            if not run_dir.is_dir():
                continue
            if (run_dir / "grade.json").is_file() and (run_dir / "report.json").is_file():
                continue
            row = self.capture(run_dir)
            if row is not None:
                created += 1
        return created

    # ── verification ────────────────────────────────────────────────────────
    def verify(self) -> list[str]:
        errors: list[str] = []
        rows = self.load()
        for row in rows:
            if row.status not in STATUS_ORDER:
                errors.append(f"{row.badcase_id}: unknown status {row.status}")
                continue
            if row.category is not None and row.category not in CATEGORIES:
                errors.append(f"{row.badcase_id}: unknown category {row.category}")
            if STATUS_ORDER.index(row.status) >= STATUS_ORDER.index("FIXED"):
                if not row.fix_commit:
                    errors.append(f"{row.badcase_id}: {row.status} without fix_commit")
                elif not _commit_exists(row.fix_commit):
                    errors.append(f"{row.badcase_id}: fix_commit not found")
            if row.status == "REGRESSION_VERIFIED":
                if not row.regression_test:
                    errors.append(f"{row.badcase_id}: REGRESSION_VERIFIED without test")
                elif not _test_exists(row.regression_test):
                    errors.append(f"{row.badcase_id}: test node not found")
                evidence = row.test_evidence or {}
                if not evidence.get("passed"):
                    errors.append(f"{row.badcase_id}: REGRESSION_VERIFIED without passing test evidence")
                elif evidence.get("test") != row.regression_test:
                    errors.append(f"{row.badcase_id}: test evidence mismatch")
                elif not evidence.get("commit") or not _commit_exists(evidence["commit"]):
                    errors.append(f"{row.badcase_id}: test evidence commit not found")
                if row.promoted_target not in TARGETS:
                    errors.append(f"{row.badcase_id}: invalid promoted_target")
            if not (self.curated / row.badcase_id / "case.json").is_file():
                errors.append(f"{row.badcase_id}: missing curated/case.json")
        return errors


def _commit_exists(commit: str) -> bool:
    result = subprocess.run(
        ["git", "cat-file", "-e", f"{commit}^{{commit}}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0


def _test_exists(node: str) -> bool:
    path_part = node.split("::", 1)[0]
    function = node.split("::")[-1]
    path = Path(path_part)
    return path.is_file() and f"def {function}" in path.read_text()
