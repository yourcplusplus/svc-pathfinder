#!/usr/bin/env python3
"""Compare agent prompt hashes between a git ref and the working tree.

Proves the blast radius of a prompt change: which agents changed, which did not.
The baseline is a commit; the candidate is the working tree. Raw prompts are not
written, only their sha256 and length.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import subprocess
from pathlib import Path

AGENTS: dict[str, str] = {
    "vanilla": "src/svc_pathfinder/specialists/vanilla_agent.py",
    "enhanced_single": "src/svc_pathfinder/specialists/single_agent.py",
    "service_config": "src/svc_pathfinder/specialists/service_config.py",
    "backend_workload": "src/svc_pathfinder/specialists/backend_workload.py",
    "dns_network": "src/svc_pathfinder/specialists/dns_network.py",
}
# The context assembler truncates the system prompt at system_budget_tokens * 4.
ASSEMBLER_CAP_CHARS = 1500 * 4


def prompt_at(ref: str | None, path: str) -> str:
    if ref is None:
        source = Path(path).read_text()
    else:
        source = subprocess.check_output(
            ["git", "show", f"{ref}:{path}"], text=True, stderr=subprocess.DEVNULL
        )
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "SYSTEM_PROMPT"
            for target in node.targets
        ):
            return str(ast.literal_eval(node.value))
    raise ValueError(f"no SYSTEM_PROMPT assignment in {path}@{ref or 'worktree'}")


def _head() -> str:
    return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()


def compare(baseline: str, out: Path | None) -> dict:
    agents: dict[str, dict] = {}
    for name, path in AGENTS.items():
        before = prompt_at(baseline, path)
        after = prompt_at(None, path)
        agents[name] = {
            "path": path,
            "before_sha256": hashlib.sha256(before.encode()).hexdigest(),
            "after_sha256": hashlib.sha256(after.encode()).hexdigest(),
            "before_chars": len(before),
            "after_chars": len(after),
            "changed": before != after,
            "within_assembler_cap": len(after) <= ASSEMBLER_CAP_CHARS,
        }
    document = {
        "baseline_ref": baseline,
        "generated_at_head": _head(),  # candidate is the working tree on top of this head
        "assembler_cap_chars": ASSEMBLER_CAP_CHARS,
        "agents": agents,
        "changed": [name for name, info in agents.items() if info["changed"]],
        "unchanged": [name for name, info in agents.items() if not info["changed"]],
    }
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n")
    return document


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", default="5aa5790", help="git ref of the baseline prompts")
    parser.add_argument("--out", default="eval/v2/prompt_hashes.json")
    args = parser.parse_args()
    document = compare(args.baseline, Path(args.out))
    print(json.dumps({"changed": document["changed"], "unchanged": document["unchanged"]}, indent=2))


if __name__ == "__main__":
    main()
