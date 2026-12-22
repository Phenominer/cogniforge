# Modules 12–14: Defensive controls, infrastructure and FinOps

Run `python -m unittest test_defense_infra_finops`. Demo outputs are deterministic, in-memory fixtures. No operational integrations are active.

| ID | Status | Implementation or boundary |
|---|---|---|
| 089 | Partial | Threshold rules on aggregate synthetic events, not ML-backed threat detection. |
| 090 | Partial | Explicit record-field redaction, not content classification. |
| 091 | Partial | Demo reference and redacted metadata only; no vault or retrieval. |
| 092 | Simulated | Mock dependency record, not discovered or validated dependencies. |
| 093 | Partial | Closed local role/operation allowlist; not process isolation. |
| 094 | Partial | SHA-256 artifact checksum; no independent signing or provenance. |
| 095 | Partial | Local access decision assertions; no security testing of external targets. |
| 096 | Partial | In-memory incident record construction, not persistence or case management. |
| 097 | Simulated | Registry of fixture node counts. |
| 098 | Simulated | Per-step fixture utilization and queue metrics. |
| 099 | Simulated | Capacity equals registered slots, one job per slot. |
| 100 | Simulated | Queue backlog per discrete time step. |
| 101 | Simulated | Health derived from backlog, not network probes. |
| 102 | Simulated | Peak fixture utilization. |
| 103 | Simulated | Peak fixture queue depth. |
| 104 | Simulated | Peak arrival capacity estimate, not load testing or autoscaling. |
| 105 | Partial | Approximate byte-based token counts; no provider tokenizer. |
| 106 | Simulated | Versioned illustrative rates; not provider prices. |
| 107 | Partial | In-memory per-project attribution. |
| 108 | Partial | In-memory reserve/reconcile checks; no durable, concurrent ledger. |
| 109 | Partial | Mean historical fixture rate extrapolation. |
| 110 | Partial | Simple threshold against historical mean, not statistical detection. |
| 111 | Simulated | Cost/quality comparison using illustrative inputs. |
| 112 | Simulated | Sum of illustrative inference and operating costs. |

No actual provider spend: **0**. Costs and qualities are hypothetical and not a vendor comparison.
