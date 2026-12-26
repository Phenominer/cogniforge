# CogniForge Phase Two — Searchable knowledge and grounded answers

**Proposed release plan** · Start with one approved SQL source and a local embedding model.

Users should be able to ask “How are users connected to organizations?” and see the approved entities, membership fields, relationship path and business definitions behind the answer. If the graph lacks a confirmed link, show what is known and ask for clarification.

## Scope and architecture

Use the published Phase One graph and current discovery approvals as the source of truth. Keep SQLite for workflow state. Pilot a local sentence embedding model and a persistent local Qdrant vector store. Reuse the existing knowledge module’s context budgeting where compatible. Keep its document search separate from graph search.

Exclude raw rows, sample values, query results, drafts, rejected content, unreviewed fields, Confidential and Restricted fields, and SQL execution. Review free-text definitions for sensitive content before indexing. Treat vectors and backups as protected data. A published graph alone does not authorize external transmission.

## Delivery sequence

### 1. Establish the searchable catalog

- Map each published entity to a stable identifier scoped to organization and source. Preserve identity through renames and issue new identifiers for splits. Track publication, schema revision, field approvals and lineage.
- Create one entity summary plus field groups sized to the embedding model’s token limit. Include approved names, meanings and relationships only when both endpoints qualify. Retain parent identifiers and field references for citations.
- **Exit test** — Export a synthetic 2,000-field graph without truncation or excluded content. Verify splits, duplicate names and missing definitions.

### 2. Connect embeddings and vector storage

- Add an embedding adapter separate from chat generation. Benchmark a pinned local model such as BGE-small-en-v1.5 on English questions. Record model revision, vector dimension, normalization and document format. Test multilingual alternatives if users ask in multiple languages.
- Store vectors with scoped identifiers, revision and content digest. Keep approved text in the catalog. Build a keyword index over the same eligible content for exact names. Isolate each organization and restrict store access to the backend.
- **Exit test** — Backfill published content, restart, and verify repeat runs create no duplicates. Reject incompatible vector dimensions.

### 3. Keep the index current

- Write a durable indexing event in the same SQLite transaction as publication or invalidation. A worker reads current approvals and upserts only changed chunks, including affected relationship summaries. Reuse unchanged vectors when only revision references change.
- Immediately exclude superseded, deleted or revoked content at query time, even if cleanup is delayed. Recheck access before returning results. Permission changes alone should not require re-embedding.
- Retry failed jobs with backoff, expose failures, and reconcile periodically. Ignore outdated events. For model upgrades, build a parallel index, validate it, then switch over with a rollback option.
- **Exit test** — Change one definition, replay events out of order, revoke access during a worker outage and verify no stale results or unnecessary embedding calls.

### 4. Deliver permission-aware search

- Resolve the caller’s current organization and allowed sources before searching. Filter both keyword and vector candidates by scope. Merge ranks, group matching fields by entity and expand only published, authorized links within the context budget.
- Add a Knowledge search box with matched fields, definitions, source, version and a link to the graph. Show ambiguous matches separately. Provide an index status view with pending jobs, last successful update and retry controls for authorized operators.
- **Exit test** — Test exact identifiers, synonyms, bridge tables, ambiguous terms, missing answers and identical entity names in different sources.

### 5. Ground answers in retrieved evidence

- Add an opt-in answer path using the configured chat provider. Keep search usable without generation. For external calls, enforce provider rights, metadata export permissions, field allowlists and consent. Exclude unapproved text and check the question for sensitive content before transmission.
- Send only the permitted excerpts that fit the budget. Treat retrieved text as data. Validate citation identifiers against the supplied evidence. Return search results alone if evidence is weak, citations fail or the provider is unavailable.
- **Exit test** — With a mock provider, inspect the exact outbound payload and verify blocked fields never leave the application. Run a separately authorized live smoke test with synthetic metadata before enabling external answers.

## Proposed pilot release gates

Build a reviewed set of 60 questions using synthetic schemas and approved definitions. Reserve 20 unseen questions for final evaluation. Label required entities, fields and links, including cases where no answer is possible. Compare keyword-only, vector-only and hybrid search on the same examples.

| Measure | Initial target |
| --- | --- |
| Required entities found in the top five | At least 90% recall on answerable questions |
| Multi-table questions | All required links present in at least 85% of cases |
| Access and revocation tests | Zero unauthorized results, citations or outbound excerpts |
| Grounding | Every factual answer cites supporting published evidence, verified by review |
| Search latency on pilot hardware | 95th percentile under one second, excluding generation |
| Freshness under normal load | Single-definition changes searchable within one minute |

Record hardware, catalog size, sample counts and misses alongside results. Track latency, indexing lag, failures, embedding volume and provider costs without logging raw questions or excerpts by default.

## Rollout and rollback

Enable search for one source behind a feature flag. Review misses with a curator, then enable grounded answers separately. Expand only after the pilot gates pass. Disable generation first if answer quality drops. Disable search on authorization failures and preserve Phase One editing and publication throughout.

**First implementation ticket** — Build the eligibility filter, stable entity identifiers, and synthetic test catalog. Verify the exact documents eligible for indexing before connecting any model.
