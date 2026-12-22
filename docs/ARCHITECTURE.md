# CogniForge local platform prototype — architecture

## Project objective
Make reusable AI engineering control components accessible to organizations while preserving custom engineering work and local organizational control over data, logs and credentials. CogniForge is not a model provider. The current implementation is a demonstration and a testable foundation rather than production infrastructure.

## Current component topology

```text
Browser / local Python client
  |  localhost bearer authentication
  v
gateway.py — FastAPI, bounded JSON, local key validation
  |---- GET /api/blueprint -> capabilities.json (public feature inventory)
  |---- POST /api/demo/{group} -> allowlisted synthetic module demos
  |---- POST /v1/chat/completions
           | model access policy
           | optional knowledge.py retrieval, authorized source grants
           | estimated context budget and output reservation
           | deterministic local response (no external model)
           v
        SQLite run metadata (no raw prompts or responses)
```

The separate operator CLI creates/revokes model keys, discovers schemas and files, ingests selected UTF-8 content, grants/revokes source use, records completed ingestion history, and adjusts per-key context limits. Raw ingested text and offline feature vectors remain in the organization's local SQLite file. Source content is not a request log. Keys are generated locally; only digests are persisted. No vendor telemetry, update service, or model-provider requests exist in this build.

The dashboard consumes the exact 128-feature capability inventory and renders searchable module cards. Each fixed demo runs synthetic inputs under explicit fixture scope and returns JSON; fixture state is independent of the long-lived gateway database. An internal library function taking a scope argument is not a real authenticated organizational security boundary. Model gateway keys are not real employee identities.

## Layering and engineering decisions

1. Identity and authorization: future integration point for real tenant and role policies; current runtime keys grant a single local demo model, with separate source-use grants. Authentication must not be confused with permission to use data.
2. Discovery: operator-specified local SQLite schemas and CSV/TXT/MD metadata. Relational discovery reads no rows; CSV validation parses rows but persists only headers/count.
3. Ingestion: UTF-8 text, bounded size, normalization/deduplication, fixed overlap chunks and source/version metadata.
4. Vector engineering: deterministic feature hashing, not trained embeddings; SQLite stores fixed-version vectors.
5. Retrieval: filter permissions before scoring; explainable lexical/cosine heuristic.
6. Context: approximate character estimate, persisted per-key budget and output reservation, no exact tokenizer.
7–16: isolated fixture-based components registered explicitly in the module demo router. Their precise status and limits live in capabilities.json and module-specific docs.

## Production architecture direction (not implemented)
A local installable control plane should hold organizational identity, policy and configuration, with adapters for organization-selected model providers and data stores. Use authenticated workload identities, encrypted credentials, TLS, database-level isolation, safe input contracts, observability and release controls. Keep vendor distribution separate: opt-in signed update artifacts, validated locally before installation, with no organization data or telemetry returned. A provider explicitly selected by the organization will receive only policy-authorized context; a cloud provider is distinct from CogniForge's vendor/update plane.

Do not expose this prototype to a network or point it at real organizational records. No production deployment, live security scanning, arbitrary extension execution, real external actions, paid inference or automatic updater is included.
