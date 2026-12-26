# Phase 3 — Database chat

Database chat is an aggregate analytics prototype for published direct PostgreSQL and MySQL 8 sources. It discovers names, types and keys at runtime. A new organization supplies its own source, publication and permissions. Application code contains no customer schema or business metric catalog.

## Start here

1. Install the project and database requirements in the gateway environment. Start the gateway with one process per database. For optional hybrid retrieval, follow the [Phase 2 model setup](phase-two-rag.md#running-the-local-pilot).
2. Configure a direct source with verified TLS and a dedicated database account. Limit its read privileges to the data the entire permitted audience may access. An account used only for metadata discovery may lack permission to run aggregates.
3. Discover and classify fields. Publish a current graph in Knowledge. Include join columns on both sides. Use **Review definitions** to make approved phrases searchable. A published graph works for structured analytics even if the optional single-source vector index is off.
4. Give the user **View** and **Run live read-only analytics** for the source. Organization owners and administrators inherit these rights. A service key needs both `view` and `query-data`. The existing data-access command replaces grants, so preserve any other required actions.
5. Open Knowledge → Database chat. Choose a source. Start with **List tables** or **Show foreign keys**. The panel only appears for accessible, discovered direct sources with a current publication in the workspace. If the publication is missing, check discovery revision, field classifications and current publication status.
6. Inspect **Query and evidence** for the source, publication, SQL template, measure, grouping, time window and parameter value. A table preserves exact returned values. Charts display up to the first twelve groups by magnitude with negative values marked in red.

### Try a conversation

Use actual labels from your catalog in place of the placeholders.

| Question | What it does |
|---|---|
| List tables | Lists eligible base tables and field coverage |
| Describe <table> | Shows approved column names and discovered types |
| Show foreign keys for <table> | Lists available single-column key evidence |
| Can a <parent> have multiple <children>? | Checks a direct foreign key, single-column uniqueness and repeated non-null references in the visible data. This check covers all visible rows without extra filters. |
| Define <column> | Looks for a reviewed definition in the active graph index |
| How many rows in <schema.table>? | Counts visible records |
| Break that down by <category> | Reuses the previous measure and adds a category |
| Average <numeric_column> for <table> by <category> | Calculates grouped averages |
| Count <table> by month using <date_column> | Groups by UTC calendar month |
| Top 5 <table> by <category> count | Ranks categories by count |
| Count <table> where <category> = <value> | Applies one bound equality filter |

If multiple timestamps are possible, include the date column in a complete question. Use **New chat** to switch topics. The local planner understands a bounded English grammar. It does not infer the meaning of an undefined metric, resolve arbitrary multi-hop relationships, compare arbitrary date ranges or execute open-ended SQL. A new question may require restating the entity. Check filters and units, especially before combining currencies or comparing rates.

## Optional model planning

Choose a configured chat provider in the Planner selector. The default planner runs locally without a chat model. External planning is a separate operation from Phase 2 answer selection. It requires export-metadata, provider view and inference, current model credentials, and a source export allowlist. The preview includes the exact question, permitted metadata, allowed links and any eligible previous plan. Review the payload for sensitive language and cost before authorizing one call. No database output is sent to the provider. The provider can only propose the same supported plan shape. Results are summarized locally.

## Verification and limits

Run from the repository root with the project environment active.

```powershell
python -m unittest tests.test_intelligence
python -m tests.intelligence_browser_smoke
python -m unittest discover
```

The browser test uses Playwright and Edge. The HTTP tests use a disposable organization, test SQL adapter and mock provider. A separate live PostgreSQL check exercised schema inspection, a count and a grouped follow-up. MySQL SQL generation was exercised offline. Validate that connector against your own MySQL 8 instance before wider use.

This prototype supports direct sources and aggregate queries. It does not offer per-person database impersonation, row-level user isolation within a shared source, differential privacy, arbitrary detail records, composite joins, unrestricted question answering or automatic business-definition approval. Group labels are database values. Only grant analytics to people entitled to see the underlying source scope. Disable live access by revoking query-data or disabling the database credential. Existing graph search remains separate.

- [LangGraph architecture and extension points](intelligence-architecture.md)
- [Context management and data boundaries](intelligence-context.md)

## Multi-part ownership and sharing questions

The local sharing analysis handles a specific relationship pattern. Name the parent, resource and sharing tables and ask for multiple ownership, sharing and non-owner access together. The workflow checks a direct ownership key, two bridge references to the same resource key and a bridge actor column matching the owner column name. It tests both directions against all included rows. No direction or two plausible directions produces a clarification.

The current lifecycle convention requires status equal to accepted, an acceptance timestamp and no revocation timestamp in the status, accepted_at and revoked_at columns. This is evidence of a recorded share, not a guarantee of application access. Other lifecycle conventions need a different mapping. The three counts can overlap. The query groups resource rows by owner and uses distinct owners and recipients for the accepted shares, excluding self-ownership from the recipient count. No individual identifiers are returned.
