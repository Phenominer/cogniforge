# Team and knowledge workspace

Use a separate gateway database and OS trust boundary per organization. The initial release runs on Windows loopback. Install requirements.txt and requirements-db.txt, restart the gateway, then reload the page. Existing database connections and service key grants are preserved.

## Start the organization

1. Register an organization if this is a fresh gateway. Double-click **Connection Access.cmd** in the project folder. The local operator can issue an owner invitation only while no owner has activated. For a different gateway file run the access module with the same --db option as the gateway.
2. Select **Invite organization owner**, enter the owner's email and privately copy the single-use invitation code. A replacement for the same pending email invalidates the previous code. No email is sent.
3. In the browser choose **Sign in → Join with invitation**. Enter the email, code and a password of at least 15 characters. Future sign-ins use email and password. Codes expire after 24 hours. In-memory browser sessions expire after eight hours or sign-out. Reloading requires sign-in again.
4. Use **Team → Roles** to define named roles. Select permissions per source, then assign roles under **Members**. Permissions accumulate across roles. An organization administrator can administer all sources, roles and members except the protected owner account. Give this permission only to trusted people. Existing API keys do not become administrators.
5. A source viewer sees the entire catalog for that source. The AI allowlist controls external enrichment only. It does not hide metadata from viewers. Separate sources if viewers require different visibility. Disabling a member revokes their sessions. Revocation cannot recall data already displayed or transmitted.

## Build knowledge

Local drafts accept the full discovery limit of 2,000 fields. Search for a table and choose **Select visible** to select only the matches, or leave search empty to select all. The external path remains limited to 100 approved fields. Service key operators can grant draft and publication permissions separately under Connection Access. In **Inspect**, select an entity to view its field membership, change its business definition or add a directed relationship. Apply changes, then save the draft. Only the latest saved version can be published. A change to an approved entity requires a new draft.

- Discover an approved source in Data. In Knowledge select Build draft, choose fields and preview. Local mode runs the LangGraph grouping and validation steps on saved field metadata. It does not read database records. Each source group becomes a draft entity. Inspect each draft before accepting it. The reviewer can publish or reject. Published entities are visible to source viewers. Catalog revisions or changed selected fields invalidate earlier builds.
- Optional AI enrichment requires a protected AI inventory with a fixed HTTPS endpoint ending in /models and an API compatible with /chat/completions on the same origin. Add the connection and run model discovery. Open Models, select Configure and save the model, instructions and output limit. Test inference requires confirmation and sends only a fixed prompt with a 32-token completion limit. Provider charges may apply. The active profile can be changed without changing the adapter code. Provider-specific response formats or token parameters may need additional adapters.
- In Data → Reviews classify fields. A user with authorize-export chooses up to 100 reviewed Public or Internal fields in AI allowlist. This replaces the previous list for the source. Field changes invalidate their approvals. External builds require view, curate and export-metadata for the source plus view and inference on the provider. Keep these roles separate if independent review is required. The system allows the same authorized person to build and approve.
- Select a compatible model and preview the exact prompt, fields, destination and output cap. Authorizing one call consumes a single-use ten-minute preview. Input charges and total cost are not capped. If a request fails or the model returns unusable JSON, the provider may still charge. No automatic retry occurs. Never include secrets in descriptions or instructions.
- The graph validates that selected fields occur exactly once and that each proposed relationship references an existing entity. Relationships remain suggestions until reviewed. AI-generated text is untrusted. No SQL tools are available to the model. The workflow persists draft and approval state in SQLite. It does not resume interrupted in-flight model calls.

## Extension points

The identity store resolves member roles. The connection policy defines supported resource actions. The workflow API receives a registry of protocol adapters. The LangGraph builder accepts a generation callback and operates without database credentials. This initial implementation supports one active profile per provider connection. Retrieval, graph traversal over live data, embeddings, production SSO, MFA and monetary budget enforcement are outside this release.

Run python -m unittest discover. The optional Edge smoke test requires Playwright and runs via python -m tests.browser_smoke. Both use temporary organizations.
