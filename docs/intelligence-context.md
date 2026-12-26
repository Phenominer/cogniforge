# Database chat context management

## Design

Each turn reconstructs the facts it needs. The gateway owns identity, authorization, the database connection, publication and query policy. The browser submits a question and opaque handles. It never supplies trusted chat history. The language model cannot change privileges through a conversation.

| Layer | Contents | Lifetime |
|---|---|---|
| Published knowledge | Discovery revision, approvals, identities, field membership, definitions, lineage | SQLite, until changed or invalidated |
| Search index | Approved document text in SQLite, scoped vectors and digests in Qdrant | Persistent for the selected Phase 2 pilot |
| Turn | Intent, eligible columns, key evidence, retrieved hints, plan, SQL template and results | One LangGraph invocation with tracing disabled |
| Follow-up | Last successful validated aggregate plan including any equality filter | Opaque handle, twenty minutes from issuance |
| Consent | Digest of exact external request, provider and credential versions, actor and context | Single use, ten minutes |
| Browser | Visible conversation, SQL evidence and returned table | Current panel, cleared by New chat, source change or navigation |

The gateway holds at most 512 plan and consent entries combined. Entries expire at lookup and are pruned on insertion. Oldest handles can be evicted early. Restarting the process clears them. New chat drops the browser reference. It does not immediately purge the old handle from process memory. Use a single gateway worker. A distributed deployment would need a shared protected store with atomic consume and expiry.

## Turn isolation

The scope binds organization, source, authenticated user, a digest of the current session credential, publication, source snapshot, connection credential version and CA fingerprint. The gateway checks access before planning, again before executing a plan, and before returning a result. If a consulted graph index changes during a request, the answer is discarded. New publication, changed source configuration or another session invalidates prior context. A revoked viewer cannot use a previous handle to query.

Only the last successful plan is carried forward. A follow-up such as “Break that down by month” keeps the previous measure and filters and adds a calendar grouping. An explicit independent question starts a fresh plan. Metadata questions preserve an existing aggregate handle. An error does not advance the conversation. Long-range pronoun resolution and retrieval of past query rows are outside this version.

## Retrieval and external budget

1. Restrict the current publication to classified Public or Internal fields. Sensitive suggestions and sensitive-name patterns receive an additional exclusion in live analytics.
2. Intersect with base tables and types from the live data dictionary. Only eligible endpoints can appear in verified key links.
3. When the source has a ready Phase 2 index, retrieve relevant excerpts. Use them to order model candidates, suggest tables and surface reviewed definitions. Other published sources can use structured queries without a vector index.
4. External planning further intersects with the current export allowlist. Limit column metadata to roughly 8,000 serialized characters, at most 40 links and a 20,000-byte total request. The output cap is the smaller of 1,500 tokens and the configured profile limit. These are conservative transport limits, not exact provider token counts.
5. Include the previous plan only when its referenced columns remain exportable and it has no filter value. A preview is bound to the exact request. Raw results, chat transcript, driver credentials and candidate SQL are excluded. The question itself may contain sensitive text. Inspect it before consent.

Audit events record actor, action and source. Application code does not write raw prompts, database rows or chat transcripts to the audit table. Network gateways, database statement logs and external provider retention are separate operational concerns.

## Recovery

If context expires, begin a new chat and restate the question. If discovery changed, refresh the schema and republish. If the provider returns an invalid plan, no provider SQL is executed. Simplify the question or choose local planning. If a query exceeds the result cap, narrow the grouping or use a top ranking. If a connection rejects database reads, confirm the scoped database account and source privileges with the operator.
