# Database intelligence architecture

## Request lifecycle

```mermaid
flowchart TD
    A[Question and optional continuation] --> B[Resolve caller, rights and current publication]
    B --> C[Classify intent]
    C --> D[Inspect live columns and keys plus scoped retrieval]
    D --> E{Plan}
    E -->|Schema or definition| J[Recheck authorization]
    E -->|External preview| J
    E -->|Local or authorized model| F[Validate typed plan and compile SQL]
    F --> G[Recheck permissions and schema in read-only transaction]
    G --> H[Execute bounded query and roll back]
    H --> I[Validate shape, cardinality and values]
    I --> K[Compose narrative, evidence and chart data]
    K --> J
    J --> L[Return no-store response]
```

The API accepts a question, source reference and optional context, provider and approval handles. Unknown properties are rejected. Clients never supply SQL, connection addresses, trusted evidence, permissions or a serialized plan. Every request resolves the caller against current gateway state.

| Module under platform_modules/intelligence | Responsibility |
|---|---|
| api.py | Route, access checks, publication validation, scoped retrieval and audit |
| workflow.py | Per-turn LangGraph nodes, branches and result synthesis |
| planner.py | Intent, deterministic local planner, clarification and metadata answers |
| context.py | Time-limited, bounded, in-memory plan and consent handles |
| provider.py | Allowlisted metadata selection, exact preview and typed model response |
| postgres.py | Shared relational plan and compiler, result checks and PostgreSQL adapter |
| mysql.py | MySQL schema inspection, transaction setup and SQL dialect |

The browser lives in web/database-chat.js. The Phase 1 entity graph and Phase 2 document retrieval remain independent workflows. General database chat does not require one hardcoded source name, model identifier, list of tables or collection of example queries.

## Query contract

The Plan model accepts one base table, one aggregate, an optional numeric or distinct measure, one optional dimension, one optional date bucket and relative period, one equality filter and an optional top limit. Allowed aggregate operations are count, distinct count, sum, average, minimum and maximum. The compiler constructs a SELECT from enumerated operations. Identifiers must match the current eligible schema and a conservative identifier grammar. Filter values use driver parameters. Unknown names, ambiguous joins, unsupported types and unrepresentable plans fail closed. The compiler never runs SQL authored by a provider.

Only verified direct outgoing single-column foreign keys may connect the base to a requested related table. Incoming fan-out and ambiguous joins require a different question. Naming guesses in published graphs cannot authorize joins. The execution transaction checks the schema and recompiles before running the query. Non-base tables are excluded. A type mismatch or missing published column requires refreshed discovery. Scope covers ordinary ASCII identifiers and the discovery limit of 2,000 fields.

Each SQL session uses read-only mode, verified TLS, UTC, a five-second statement limit and a one-second lock timeout. PostgreSQL sets a catalog-only search path. Sessions roll back after use. The extra 101st result detects oversized groups. Top rankings stop at 50. Numeric results are returned as strings for decimal precision. These limits bound response size and individual statements. They do not guarantee cheap execution on large databases.

## Extension contract

To add a backend, implement transaction, eligible, inspect, compile_plan and execute. Register the driver in the API, expose query-data in the connection policy and update the browser source filter. Verify TLS, transaction modes, time semantics, catalog permissions, identifier quoting, parameter binding, grouping limits, duplicate key handling and rejection behavior against the real engine. Keep source-specific business definitions in approved metadata.

To add a new analysis, extend the typed plan, compiler validation, provider schema, local interpretation, result validation, rendering and tests together. No provider should receive a general SQL execution tool. For row-level access across tenants, use database-enforced isolation before exposing that source to audiences with different entitlements.
