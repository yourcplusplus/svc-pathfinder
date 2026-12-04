#!/usr/bin/env python3
"""Badcase Registry CLI (minimal, JSONL, no service/database)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from svc_pathfinder.eval.badcase import BadcaseRegistry


def main() -> None:
    parser = argparse.ArgumentParser(description="SvcPathfinder Badcase Registry")
    parser.add_argument("--root", default="eval/badcases")
    sub = parser.add_subparsers(dest="command", required=True)

    capture = sub.add_parser("capture")
    capture.add_argument("--run", required=True)
    capture.add_argument("--case-json")
    capture.add_argument("--expected", action="store_true")

    triage = sub.add_parser("triage")
    triage.add_argument("--id", required=True)
    triage.add_argument("--category", required=True)
    triage.add_argument("--root-cause", required=True)
    triage.add_argument("--expected-behavior", required=True)

    reproduce = sub.add_parser("reproduce")
    reproduce.add_argument("--id", required=True)

    link = sub.add_parser("link-fix")
    link.add_argument("--id", required=True)
    link.add_argument("--commit", required=True)
    link.add_argument("--test", required=True)
    link.add_argument("--kind", default="deterministic")

    record = sub.add_parser("record-test")
    record.add_argument("--id", required=True)
    record.add_argument("--commit", required=True)
    record.add_argument("--test", required=True)
    record.add_argument("--passed", action="store_true")
    record.add_argument("--command", default="")
    record.add_argument("--output-sha256", default="")

    reconcile = sub.add_parser("reconcile")
    reconcile.add_argument("--results", default="eval/results")

    promote = sub.add_parser("promote")
    promote.add_argument("--id", required=True)
    promote.add_argument("--target", default="runtime_regression")

    sub.add_parser("verify")
    sub.add_parser("list")

    args = parser.parse_args()
    registry = BadcaseRegistry(args.root)

    if args.command == "capture":
        case = json.loads(Path(args.case_json).read_text()) if args.case_json else None
        row = registry.capture(args.run, case=case, expected=args.expected)
        print(json.dumps(row.to_dict() if row else None, indent=2, ensure_ascii=False))
    elif args.command == "triage":
        row = registry.triage(
            args.id,
            category=args.category,
            root_cause=args.root_cause,
            expected_behavior=args.expected_behavior,
        )
        print(json.dumps(row.to_dict(), indent=2, ensure_ascii=False))
    elif args.command == "reproduce":
        row = registry.reproduce(args.id)
        print(json.dumps(row.to_dict(), indent=2, ensure_ascii=False))
    elif args.command == "link-fix":
        row = registry.link_fix(
            args.id, commit=args.commit, test=args.test, regression_kind=args.kind
        )
        print(json.dumps(row.to_dict(), indent=2, ensure_ascii=False))
    elif args.command == "record-test":
        row = registry.record_test(
            args.id,
            commit=args.commit,
            test=args.test,
            passed=args.passed,
            command=args.command,
            output_sha256=args.output_sha256,
        )
        print(json.dumps(row.to_dict(), indent=2, ensure_ascii=False))
    elif args.command == "reconcile":
        count = registry.reconcile(args.results)
        print(json.dumps({"captured": count}, indent=2))
    elif args.command == "promote":
        row = registry.promote(args.id, target=args.target)
        print(json.dumps(row.to_dict(), indent=2, ensure_ascii=False))
    elif args.command == "verify":
        errors = registry.verify()
        print(json.dumps({"ok": not errors, "errors": errors}, indent=2, ensure_ascii=False))
        raise SystemExit(1 if errors else 0)
    elif args.command == "list":
        print(json.dumps([row.to_dict() for row in registry.load()], indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
