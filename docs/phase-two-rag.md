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

## First ticket implementation

The private Python catalog in `platform_modules/orchestration/catalog.py` uses the latest publication per source as a complete replacement. A single legacy publication can be imported on initialization. With multiple legacy publications, publish a fresh graph to establish ordering. Entity names can change while field keys retain continuity. Splits and merges receive fresh IDs. Physical column renames that remove all matching keys lose continuity.

Call `documents` inside a read transaction after resolving organization and source permissions. Supply the model's token counter including special tokens and its input limit. Oversized individual entries fail the export. Only the text property is intended for embedding. Local review hashes bind exact text to a build. Leave the reviewed set empty until an authorized curator has checked definitions and relation phrases. Mixed-classification entities omit entity definitions and links. This helper assumes published entity names are safe identifiers. Check names for sensitive content before enabling indexing.

Run `python -m unittest tests.test_graph_catalog tests.test_identity_knowledge`. The synthetic budget uses character count to exercise grouping independently of model installation.

## Running the local pilot

Use one gateway process per SQLite file. With the project environment active, run the following once before starting the gateway.

```powershell
python -m pip install -r requirements.txt
python -m platform_modules.orchestration.embedding
python gateway.py serve
```

The installer verifies SHA-256 hashes for the tokenizer and ONNX weights from BAAI/bge-small-en-v1.5 revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`. Files live under ignored `data/bge`. Inference runs offline on CPU, with CLS pooling, 384 dimensions, L2 normalization, cosine distance and a query instruction. Format catalog1 targets 192 tokens per group with a hard ceiling of 512 including special tokens. An overlong individual entry fails the job visibly. Shorten it and republish.

1. In Data, discover PostgreSQL or MySQL and classify fields. Publish a graph in Knowledge. Review entity names as well as definitions for sensitive information.
2. A source viewer with **publish-knowledge** chooses **Enable search**. Only one source is active per organization database. Search stays off until enabled. The worker polls every two seconds.
3. Choose **Review definitions**. Check the exact phrases safe to index, including relationship descriptions. Saving replaces the approved set for the current publication. Identical phrases on the same publication share approval. Every new publication starts with definitions and links withheld. Changed selected metadata requires a new publication.
4. Search by name or English question. Results combine SQLite FTS5 and Qdrant ranks, group up to five entities and follow confirmed paths up to four hops. Local answers quote cited lines. Search never executes user SQL or reads live rows. Open the published graph from results when it is in the workspace's latest 30 builds.
5. Inspect update time, lag, cumulative embeddings and failure type. **Retry indexing** resets backoff. **Disable search** blocks queries immediately. Wait for cleanup before enabling a different pilot. Phase One editing stays available.

### Operations and rollback

SQLite triggers advance a durable per-source generation in the same transaction as invalidation. The worker coalesces jobs, checks generation before work and before marking a snapshot ready, and reconciles every five minutes. Failures retry with exponential backoff up to five minutes. Metadata-only changes can update vector payloads without inference. Invalidation followed by cleanup can require a fresh backfill. A changed field grouping may require several new vectors.

Protect the gateway database, its adjacent `.vectors` directory and backups with the same access restrictions. Stop the gateway before copying both. Qdrant runs embedded without a network listener. Collections use a digest of organization, source and model format. New model versions use separate collections and must pass size, distance and count checks before serving. Search pauses during a version change. Restore the previous package and verified model files to reconcile against the previous collection. Retire unused collections and backups under the organization's retention policy.

### Optional provider path

External answers are disabled by default. Keep them disabled until an independently authorized synthetic live smoke test passes. Use an isolated test organization for that test. The gateway environment switch is `COGNIFORGE_GRAPH_ANSWERS=1`. Remove it and restart to disable external requests. The pilot uses the configured chat adapter and model to select verbatim supporting lines. Every returned citation and quote must match supplied evidence. Invalid output or call failures fall back to retrieval.

The caller needs source view and export-metadata plus provider view and inference. Every field of each included entity and link endpoint must be on the current AI allowlist. **Preview AI answer** shows the exact payload and destination. Review for sensitive content manually, as the question filter is heuristic. Approval permits one call within ten minutes. Usage counts are returned when supplied. Monetary costs depend on provider pricing and are not calculated. Questions and excerpts are not written to search logs.

### Synthetic verification

Run `python -m unittest discover` after installing model files. Optional Edge checks require Playwright and run with `python -m tests.graph_browser_smoke` and `python -m tests.browser_smoke`. Run `python -m tests.graph_benchmark` for 40 development questions and append `--final` for 20 reserved questions. The generated labels have not received independent curator review.

Windows CPU, Intel64 Family 6 Model 140 Stepping 1, 16 entities, 32 fields, 40 vectors. Development results after the bridge-field fix were 48/48 required entities, 44/44 fields and 4/4 paths for each mode. The reserved set included four unanswerable questions. Retrieval timing excludes HTTP, generation and cold start.

| Reserved set | Entities in top five | Fields | Complete paths | False strong matches on negatives | p95 |
| --- | --- | --- | --- | --- | --- |
| Keyword | 14/24 | 10/20 | 4/4 | 0/4 | 1.6 ms |
| Vector | 23/24 | 18/20 | 4/4 | 0/4 | 11.4 ms |
| Hybrid | 23/24 | 18/20 | 4/4 | 0/4 | 12.3 ms |

Hybrid and vector misses were cases 3 and 12, “outstanding amount” and “intended recipients”. Keyword misses were 2–8 and 10–12. A separate 2,000-field synthetic run built 160 vectors in 13.2 seconds and returned the exact requested field in 23 ms. Reopening the test database reused all vectors. A single revised definition republished and reviewed before reconciliation required one new embedding. These measurements cover synthetic data only. Review real pilot misses, citations, access and freshness before wider rollout.
