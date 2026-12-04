# SvcPathfinder — Architecture

> Scope: Kubernetes **Service connectivity** only. Read-only. No AIOps platform, no writes.

## 1. System context

```mermaid
flowchart LR
    U[Incident: Pod A cannot reach Service B] --> C[Coordinator]
    C -->|RouteDecision| S1[Service Configuration Agent]
    C -->|RouteDecision| S2[Backend Workload Agent]
    C -->|RouteDecision| S3[DNS & Network Agent]
    S1 --> L[Shared AgentLoop]
    S2 --> L
    S3 --> L
    L --> G[ToolGuard + ToolExecutor]
    G --> T[Diagnostic Tools]
    T --> B1[Fixture Backend]
    T --> B2[Cloud-OpsBench Snapshot]
    T -. optional .-> B3[Kubernetes API Adapter]
    S1 --> E[Evidence Store]
    S2 --> E
    S3 --> E
    E --> V[Deterministic Verifier]
    V --> R[Diagnosis Report]
    R --> O1[CONFIRMED]
    R --> O2[PROBABLE]
    R --> O3[INSUFFICIENT_EVIDENCE]
```

## 2. Component map

| Layer | Module | Responsibility | Status |
|---|---|---|---|
| Contracts | `runtime/schema.py` | Evidence / Finding / Handoff / RouteDecision / DiagnosisReport | done |
| Loop | `runtime/loop.py` | one loop for 4 agents; tool calls; budget; final schema; JSON repair | done |
| Guardrails | `runtime/guardrails.py` | capability allowlist, namespace, read-only, schema, budget, timeout, retry, duplicate call | done |
| Context | `runtime/context.py` | layered assembly, token budget, truncation, deterministic compaction | partial |
| Memory | `runtime/memory.py` | Working / Session / Knowledge | partial |
| Tools | `tools/*` | 18 read-only diagnostic tools | done |
| Adapters | `tools/backends/*` | Fixture object graph; Cloud-OpsBench snapshot | done (snapshot limitations) |
| Specialists | `specialists/*` | Service / Backend / DNS; Single-Agent baseline | done |
| Orchestrator | `orchestrator/*` | route, aggregate, verify, report | done (rule-based routing) |
| Evaluation | `eval/*` | manifest, domain/runtime graders, 24-run runner, summary | done |
| LLM | `llm.py` | OpenAI-compatible tool-calling client | done |

## 3. Agent loop

```mermaid
stateDiagram-v2
    [*] --> Assemble
    Assemble --> LLMCall: context under budget
    LLMCall --> Parse
    Parse --> Guard: tool calls
    Guard --> Execute: allowed
    Guard --> Observe: denied (recorded)
    Execute --> Observe: ToolResult
    Observe --> Update: Evidence + memory
    Update --> Assemble: continue
    Parse --> Final: no tool calls + valid JSON
    Parse --> Repair: invalid JSON (once)
    Repair --> LLMCall
    Final --> [*]
    Update --> Compact: token pressure
    Compact --> Assemble
    Update --> Stop: max steps / tool calls / wall clock
    Stop --> [*]: PARTIAL
```

Termination rules:

1. valid final JSON → `SUCCESS` / `PARTIAL` from the model;
2. `max_steps` or tool budget reached before final → `STEP_BUDGET_EXHAUSTED` / `TOOL_CALL_BUDGET_EXHAUSTED`;
3. wall clock or token budget exceeded → `WALL_CLOCK_EXHAUSTED` / `*_TOKEN_BUDGET_EXHAUSTED`;
4. invalid final JSON → one repair turn, then `MODEL_OUTPUT_INVALID`;
5. last step always uses `tool_choice=none` so the model must answer.

## 4. Tool execution

```mermaid
flowchart TD
    A[LLM tool_call] --> B{registered?}
    B -- no --> X1[UNKNOWN_TOOL + counter]
    B -- yes --> C{agent allowlist?}
    C -- no --> X2[NOT_ALLOWED + counter]
    C -- yes --> D{read_only?}
    D -- no --> X3[WRITE_TOOL + counter]
    D -- yes --> E{namespace in scope?}
    E -- no --> X4[NAMESPACE_ESCAPE + counter]
    E -- yes --> F{args schema?}
    F -- no --> X5[INVALID_ARGUMENTS]
    F -- yes --> G{duplicate call?}
    G -- yes --> X6[DUPLICATE_CALL]
    G -- no --> H{budget?}
    H -- no --> X7[BUDGET_EXHAUSTED]
    H -- yes --> I[execute with timeout]
    I --> J{transient error?}
    J -- yes --> K[retry once]
    J -- no --> L[ToolResult]
    K --> L
    L --> M[ToolCallRecord + Evidence]
    M --> N[truncated tool message back to LLM]
```

All tools are read-only and never shell out. An unauthorized call is recorded with
`executed=false`; `executed_unauthorized` must stay 0.

## 5. Context and memory

```mermaid
flowchart LR
    subgraph Context
      S[system: role/boundary/schema]
      T[task: incident + target]
      HV[shared: HandoffPacket]
      EV[evidence: id + summary + trust]
      H[history: assistant/tool]
      UN[untrusted: logs/RAG boundary]
    end
    S --> A[Assembler]
    T --> A
    HV --> A
    EV --> A
    H --> A
    UN --> A
    A -->|over budget| C[Compactor]
    C -->|digest + tail| A
```

| Memory | Content | Lifetime | Write policy |
|---|---|---|---|
| Working | objective, hypotheses, evidence ids, todo, budget | one specialist run | overwrite |
| Session | append-only TraceEvent + EvidenceStore | one incident | append only |
| Knowledge | ReflectRAG / runbooks | cross incident | read-only (Phase 5) |

Cross-agent context: `SpecialistTask` carries the target Service and `target_port`.
After each specialist, the Coordinator builds a full `HandoffPacket`
(`HandoffBuilder.from_results`) and appends a `handoff` trace event; the next
specialist receives confirmed facts, evidence ids, open questions and
contradictions. See `tests/test_handoff.py`.

Context compression today:

- token estimate: `len(text) // 4`; threshold 75% of the context window;
- tool output: 2,000 chars in context; serialized output > 50 KiB is spilled to
  `artifacts/<run>/<agent>-<tool>-<sha>.bin` with sha256 and `artifact_ref`;
- compaction: keep system + task + last 8 history messages; deterministic digest of dropped history (objective, tools, first lines, evidence ids);
- WorkingMemory digest is injected into the context for `enhanced_single` and
  `full_multi` profiles;
- **not yet**: LLM summarization fallback, provider tokenizer, Knowledge Memory.

## 6. Evidence and report

```mermaid
flowchart LR
    TR[ToolResult] --> EV[Evidence id, kind, source, resource, timestamp, trust]
    EV --> F[Finding hypothesis + confidence + evidence_ids]
    F --> V{Verifier}
    EV --> V
    V -->|required kinds present, no conflict, no partial| C[CONFIRMED]
    V -->|missing kind / evidence conflict / partial| P[PROBABLE]
    V -->|no finding or no cited evidence| I[INSUFFICIENT_EVIDENCE]
    C --> R[DiagnosisReport]
    P --> R
    I --> R
```

Required evidence by category:

| Category | Required kinds |
|---|---|
| `SERVICE_SELECTOR_MISMATCH` | `service_config`, `endpoint_state` |
| `SERVICE_PORT_MISMATCH` | `service_config`, `endpoint_state` |
| `SERVICE_PROTOCOL_MISMATCH` | `service_config` |
| `ENDPOINTS_NOT_READY` | `endpoint_state`, `pod_state` |
| `DNS_RESOLUTION_FAILURE` | `dns`, `pod_state` |
| `NETWORK_POLICY_DENY` | `network_policy`, `connectivity` |
| `CLIENT_ADDRESS_MISCONFIG` | `service_config`, `log` |

Model-declared contradictions are stored in `analyst_notes`; only an
`Evidence.contradicts` entry downgrades the report. Non-blocking follow-up
questions do not prevent `CONFIRMED`.

## 7. Data backends

| Backend | Input | Use |
|---|---|---|
| `FixtureBackend` | `objects.json` object graph | unit tests, F1/F2 fixtures |
| `CloudOpsBenchBackend` | `tool_cache.json` (+ `k8s_states.json`) | 6 pilot cases |
| Kubernetes API adapter | live/kind cluster | optional, not implemented |

Snapshot adapter limitations (documented, not hidden):

- no `GetEvents` tool in pilot caches → `wl_get_events` returns `NO_DATA`;
- no DNS query tool → `net_dns_lookup` returns `NO_TOOL`; DNS evidence comes from
  `dnsPolicy/dnsConfig` + connectivity + logs;
- no NetworkPolicy objects in pilot caches → `net_evaluate_policy` returns `NO_POLICY`.

## 8. Boundaries

In scope: Service selector, port/targetPort, protocol, endpoints/readiness, DNS,
NetworkPolicy.

Out of scope: Ingress/Gateway/Mesh/CNI internals, scheduling/storage/control plane,
writes/auto-remediation, multi-tenant platform, real production clusters.

## 9. Evaluation architecture

```mermaid
flowchart LR
    M[manifest: commit/model/prompt/dataset/runtime] --> RUN[24-run runner]
    RUN --> M1[18 multi]
    RUN --> M2[6 single]
    M1 --> G[grader]
    M2 --> G
    G --> D[Domain: root cause, coverage, forbidden, tools]
    G --> RT[Runtime: handoff, provenance, unauthorized, recovery, tokens]
    D --> S[summary.json + summary.md]
    RT --> S
```

See `docs/EVALUATION_PLAN.md` for metric definitions and `docs/PILOT_CASES.md`
for the frozen cases.
