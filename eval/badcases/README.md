# Badcase Registry (minimal)

Evaluation Engineering, not an Agent Runtime module. JSONL + files only; no
database, service, dashboard, or Langfuse dependency.

## Layout

```text
eval/badcases/
├── index.jsonl          # one row per badcase
├── incoming/            # raw capture records (one per capture)
└── curated/BC-001/
    ├── case.json        # full record
    └── README.md        # optional human review
```

## Lifecycle

```text
CAPTURED -> TRIAGED -> REPRODUCED -> FIXED -> REGRESSION_VERIFIED
```

Invariants enforced by `scripts/badcase.py verify`:

- `FIXED` requires an existing `fix_commit`;
- `REGRESSION_VERIFIED` requires an existing executable test node;
- `REGRESSION_VERIFIED` requires a valid `promoted_target`;
- every index row has `curated/<id>/case.json`;
- status and category are from the allowed sets.

## Signature

```text
case_id + profile + failure_stage + failure_class
        + normalized(error_code) + normalized(top_tool_status)
```

Same signature: `occurrence_count += 1`, append `source_run_refs`, no new Badcase.

## Expected failures are not captured

- task success;
- report status in the case's `acceptable_status` and root cause correct/`UNKNOWN`;
- expected `INSUFFICIENT_EVIDENCE` / `no_fault` / recovered `tool_failure`;
- missing `grade.json`/`report.json` **is** captured as `runner_crash`.

## Data policy

- Store references and redacted summaries only.
- Never store API keys, auth headers, or raw Cloud-OpsBench snapshots.
- `redact_text()` removes `sk-*`, `api_key=...`, `Authorization: Bearer ...`.

## CLI

```bash
python scripts/badcase.py capture --run <run_dir> [--case-json case.json] [--expected]
python scripts/badcase.py triage --id BC-001 --category runtime --root-cause ... --expected-behavior ...
python scripts/badcase.py reproduce --id BC-001
python scripts/badcase.py link-fix --id BC-001 --commit <sha> --test <pytest node>
python scripts/badcase.py promote --id BC-001 --target runtime_regression
python scripts/badcase.py verify
python scripts/badcase.py list
```

## Seeded from v1.0–v1.3

BC-001–BC-008 are historical fixes. See `docs/BADCASE_REPORT.md` for which ones
have real regression protection and which are only `FIXED` (contract test only).
