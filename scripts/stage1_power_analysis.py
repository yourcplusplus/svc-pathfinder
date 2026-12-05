#!/usr/bin/env python3
"""Stage 1 power analysis: what the pre-registered gate can and cannot show.

Simulates the frozen design (8 cases x 3 reps x 3 profiles) from per-run
behaviour rates. No model is called. It answers two questions that the smokes
cannot, because each case ran once per smoke there:

* how likely is the Stage 1b gate to trigger under a given behaviour, and
* how large must a difference between full_multi and enhanced_single be before
  24 runs per profile can show it.

The rates below are assumptions, read off the 39 local runs of 2026-12-05
(two 18-run smokes + a 3-run dry run, all graded with 2.2) and rounded. They are the input, not a result; change
them and rerun. A rate of ``p_diag`` is the share of runs with a correct,
acceptable, authorized diagnosis. ``log_skip`` is the share of non-DNS runs in
which the agent never collects the ``log`` kind.

Usage: ``python scripts/stage1_power_analysis.py [--trials N] [--seed S] [--json]``
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter, defaultdict

PROFILES = ("vanilla", "enhanced_single", "full_multi")
NON_DNS_CASES, DNS_CASES, REPS = 5, 3, 3
DIAGNOSIS_FLOOR, TEAM_FLOOR, TEAM_SPREAD_MAX = 0.95, 0.95, 0.05
EPSILON = 1e-9

# profile -> (p_diag, log_skip)
SCENARIOS = {
    # Pooled: diagnosis 12/13 for each profile (every miss on the DNS case C5);
    # log skipped on non-DNS runs 7/10, 3/10 and 0/10.
    "A as observed": {
        "vanilla": (0.92, 0.70),
        "enhanced_single": (0.92, 0.30),
        "full_multi": (0.92, 0.0),
    },
    "B single agents collect logs": {
        "vanilla": (0.92, 0.30),
        "enhanced_single": (0.92, 0.15),
        "full_multi": (0.92, 0.0),
    },
    "C all three near-perfect": {
        "vanilla": (0.98, 0.10),
        "enhanced_single": (0.98, 0.10),
        "full_multi": (0.98, 0.0),
    },
    # Control: the two architectures are identical, so any "winner" is noise.
    "N control (E and F identical)": {
        "vanilla": (0.92, 0.70),
        "enhanced_single": (0.92, 0.0),
        "full_multi": (0.92, 0.0),
    },
}


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _quantile(values: list[float], share: float) -> float:
    return sorted(values)[int(share * (len(values) - 1))]


def _cell(delta: float, margin: float) -> str:
    """`>` / `=` / `<` once the difference leaves the pre-registered margin."""
    if abs(delta) <= margin + EPSILON:
        return "="
    return ">" if delta > 0 else "<"


def simulate(rates: dict[str, tuple[float, float]], trials: int, rng: random.Random) -> dict:
    diagnosis = defaultdict(list)
    team = defaultdict(list)
    passed = Counter()
    cell = Counter()
    runs = (NON_DNS_CASES + DNS_CASES) * REPS
    for _ in range(trials):
        diag_mean, team_mean, diag_runs = {}, {}, {}
        for profile in PROFILES:
            p_diag, log_skip = rates[profile]
            diag = [rng.random() < p_diag for _ in range(runs)]
            # A non-DNS case needs three kinds and the two config kinds were
            # collected in every observed run; only the log is in question.
            coverage = [(2 + (rng.random() >= log_skip)) / 3 for _ in range(NON_DNS_CASES * REPS)]
            coverage += [1.0] * (DNS_CASES * REPS)
            # Counts stay whole: the margin is "one run", and (k/24 - j/24) * 24
            # is not exact in binary floats.
            diag_runs[profile] = sum(diag)
            diag_mean[profile] = diag_runs[profile] / runs
            team_mean[profile] = _mean(coverage)
            diagnosis[profile].append(diag_mean[profile])
            team[profile].append(team_mean[profile])
        floors = all(value >= DIAGNOSIS_FLOOR - EPSILON for value in diag_mean.values())
        team_floor = all(value >= TEAM_FLOOR - EPSILON for value in team_mean.values())
        spread = max(team_mean.values()) - min(team_mean.values()) < TEAM_SPREAD_MAX - EPSILON
        passed["diagnosis floor"] += floors
        passed["team floor"] += team_floor
        passed["team spread"] += spread
        passed["gate"] += floors and team_floor and spread
        f, e = "full_multi", "enhanced_single"
        # Pre-registered margins: within one run of 24 on diagnosis, within the
        # gate's spread limit on team coverage.
        cell[
            (
                "diagnosis F " + _cell(diag_runs[f] - diag_runs[e], 1),
                "team F " + _cell(team_mean[f] - team_mean[e], TEAM_SPREAD_MAX),
            )
        ] += 1
    return {
        "diagnosis": {p: (_mean(diagnosis[p]), _quantile(diagnosis[p], 0.05), _quantile(diagnosis[p], 0.95)) for p in PROFILES},
        "team": {p: (_mean(team[p]), _quantile(team[p], 0.05), _quantile(team[p], 0.95)) for p in PROFILES},
        "passed": {name: count / trials for name, count in passed.items()},
        "cells": {" / ".join(key): count / trials for key, count in cell.most_common()},
    }


def _band(mean: float, low: float, high: float) -> str:
    return f"{mean:.3f} [{low:.3f}, {high:.3f}]"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trials", type=int, default=40000)
    parser.add_argument("--seed", type=int, default=20261205)
    parser.add_argument("--json", action="store_true", help="print JSON instead of markdown")
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("--trials must be >= 1")

    results = {
        name: simulate(rates, args.trials, random.Random(args.seed))
        for name, rates in SCENARIOS.items()
    }
    if args.json:
        print(json.dumps({"trials": args.trials, "seed": args.seed, "scenarios": results}, indent=2))
        return

    print(f"Stage 1 power analysis: {args.trials} simulated experiments per scenario, seed {args.seed}.")
    print("Rates are assumptions (profile: diagnosis rate / log-skip rate on non-DNS cases); means are per profile over 24 runs.\n")
    for name, rates in SCENARIOS.items():
        result = results[name]
        print(f"### {name}")
        print("| Profile | assumed rates | diagnosis_success | team_evidence_coverage |")
        print("|---|---|---|---|")
        for profile in PROFILES:
            p_diag, log_skip = rates[profile]
            print(
                f"| `{profile}` | {p_diag:.2f} / {log_skip:.2f} | "
                f"{_band(*result['diagnosis'][profile])} | {_band(*result['team'][profile])} |"
            )
        passed = result["passed"]
        print(
            f"\nP(diagnosis floor) {passed['diagnosis floor']:.1%}; "
            f"P(team floor) {passed['team floor']:.1%}; "
            f"P(team max-min < 0.05) {passed['team spread']:.1%}; "
            f"**P(gate triggers) {passed['gate']:.1%}**\n"
        )
        print("| full_multi vs enhanced_single | share of experiments |")
        print("|---|---:|")
        for key, share in result["cells"].items():
            if share >= 0.005:
                print(f"| {key} | {share:.1%} |")
        print()


if __name__ == "__main__":
    main()
