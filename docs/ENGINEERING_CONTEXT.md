# Engineering continuity / project context

This document records implementation state and decisions for future development. It contains no user conversation, credentials or machine-specific dependencies.

## Release baseline
- Standalone Python FastAPI + SQLite, loopback port 8111, no real model dependency.
- Retained earlier gateway/knowledge tests and local synthetic examples; additional module logic in platform_modules/.
- capabilities.json is the ordered 001–128 scope register for the blueprint. A feature may be working on bounded fixture inputs, partial, simulated or planned. No status implies production readiness.
- Fixture demos and main runtime intentionally have different lifecycles. The former have fresh isolated local state; the latter persists keys, source metadata, chunks and authorized run metadata.
- Tests: run `python -m unittest -v` inside the project directory. Verify the extracted package, then exercise UI and API on loopback.
- No telemetry, paid inference, real org data, public credentials or generated local state should enter source control.

## Priority continuation
1. Merge the separately verified identity/policy service or implement production-quality org identity as a deliberate migration, then replace local demo keys with organization-scoped identities and enforce data-use permissions throughout the runtime.
2. Add an explicit provider adapter contract and opt-in provider integration with exact tokenizer accounting and guarded credentials; retain deterministic simulator for offline regression tests.
3. Convert module demos into shared service interfaces with real state management, authorization and versioned configuration; route actual workflows through them only after integration tests.
4. Expand the data catalog and ingestion with approved read-only connectors, schema dependency tracking and durable job metadata; preserve tenant isolation before real data is used.
5. Tie trace spans to configuration revisions and regression outcomes; implement actionable failure localization with measured evidence.
6. Design signed distribution and local rollback; no mandatory analytics or outbound organization metadata. 
7. Harden deployment and security review before use beyond loopback.

Review the manifest and module-specific docs before claiming any feature complete. Never promote a fixture-only simulation to a live capability without real integration and acceptance tests.
