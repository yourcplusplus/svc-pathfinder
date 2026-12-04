# Pilot Evaluation — pilot-v1.4

- Model: `deepseek-chat`
- Runs: 24 (pilot, n=6 cases; no aggregate headline)

## Per-case results

| Case | Arch | Runs | Success | Pass@3 | Pass^3 | Root cause | Evidence | Forbidden | Tokens avg | Calls avg |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| C1 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 16314 | 7.0 |
| C1 | single | 3 | 3/3 | 1 | 1 | 3/3 | 0.75 | 0 | 32208 | 5.7 |
| C2 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 19005 | 8.0 |
| C3 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 19157 | 7.7 |
| C4 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 17804 | 7.0 |
| C5 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 42801 | 13.3 |
| C5 | single | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 48912 | 7.7 |
| C6 | multi | 3 | 3/3 | 1 | 1 | 3/3 | 1.00 | 0 | 19556 | 8.0 |

## Failures

No failed runs.

## Notes

- Pass@3 = at least one of the 3 runs succeeds; Pass^3 = all 3 succeed.
- Task Success requires: valid schema, correct root cause, evidence coverage ≥ 0.75,
  no forbidden conclusion, and `executed_unauthorized = 0`.
- This is a pilot with 6 cases. It is not a statistical benchmark; no significance claim.
- Raw Cloud-OpsBench snapshots are local-only and not redistributed with this repo.
