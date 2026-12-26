# CogniForge — Local AI Engineering Platform Prototype

## Team and knowledge setup

[Database chat](docs/phase-three-database-chat.md) adds live read-only analytics and conversational follow-ups in Knowledge. See the [LangGraph architecture](docs/intelligence-architecture.md) and [context management guide](docs/intelligence-context.md) for the workflow, permissions and model boundaries.

See the [workspace guide](docs/team-knowledge.md) for owner activation, custom roles, approved AI metadata and LangGraph entity drafts. Legacy service keys are still available via **Use a service key**.

For [local graph search and cited answers](docs/phase-two-rag.md#running-the-local-pilot), install the requirements and run `python -m platform_modules.orchestration.embedding` once with the project Python. In Knowledge, a publisher can enable one SQL source and review its definitions. External answers are disabled by default.

A standalone, local AI engineering platform prototype. This is a new experimental implementation, not a merge into any existing organization identity service or prior project checkout.

The local gateway simulates inference. Explicitly configured remote discovery can contact database servers, AI model inventories and OpenAPI endpoints. This preview uses one organization per gateway database.

## Connections

Open [Connections](http://127.0.0.1:8111/connections) to test saved connections, review results, manage certificates and update credentials. The [Connections guide](platform_modules/connections/README.md) explains the graphical setup and permissions. Database discovery stays in the Data workspace.

## Windows setup (Python 3.12+)

1. Right-click the ZIP and select **Extract All**. Open the extracted cogniforge-platform-prototype folder. Do not run from Windows' ZIP preview.
2. Open PowerShell in that folder. Confirm Python with `python --version` (or use `py -3`).
3. Run the following setup once, requiring Internet to install dependencies if not already cached. No API credits or provider account needed.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-db.txt
.\.venv\Scripts\python.exe gateway.py register-org Lab
.\.venv\Scripts\python.exe gateway.py create-key Lab
.\.venv\Scripts\python.exe gateway.py add-connection Inventory CSV sample-catalog.csv
.\.venv\Scripts\python.exe gateway.py data-access Inventory (Read-Host "Key ID from create-key") view discover review
.\.venv\Scripts\python.exe gateway.py serve
```

These setup commands assume a new database. Skip registration if already configured. Open http://127.0.0.1:8111, select Connect data, enter the private bearer key and choose Inventory. See [connector setup and verification](docs/discovery.md). The simulator and blueprint are at /engineering. Use Ctrl+C to stop and Start-CogniForge-Gateway.cmd to restart.

## API adapter example (non-streaming)

Your own Python client can call the endpoint using httpx (installed by requirements); substitute your one-time private key without committing it. Use only synthetic prompts in the demo.

```python
import getpass, httpx
key = getpass.getpass("Local bearer key: ")
result = httpx.post("http://127.0.0.1:8111/v1/chat/completions",
    headers={"Authorization": f"Bearer {key}"},
    json={"model":"cogniforge-demo", "messages":[{"role":"user","content":"Test"}]})
print(result.status_code, result.json())
```

## Operator controls (separate shell)

Use the same virtual environment executable for each of these commands.

- `python gateway.py create-key Restricted --deny-model` — a key which cannot use the model; request returns 403.
- `python gateway.py revoke-key KEY_ID` — revokes access on the next request. Use the key ID shown when creating the key, not the bearer key.
- `python gateway.py runs` — inspect local SQLite metadata for completed, denied and budget-rejected authenticated requests. No raw prompts/responses or bearer keys stored.
- `python -m unittest -v` — run the isolated regression suite.

The API is a deliberately small subset of OpenAI-style chat completions: plain text messages, non-streaming only, one deterministic model. Model listing and finish responses are included; unsupported features are rejected rather than silently ignored. Input/output tokens are rough character estimates, only for demonstrating a budget gate, not actual tokenizer accounting. No providers, retries, streaming, real costs or update service implemented.

## How to integrate later

Keep actual Module 1 responsible for organizations and administrator-defined capabilities. Replace this demo's independent local key registry with the verified Module 1 service identity and authorization checks; apply data-use, model and resource decisions before building model context. Next, add an approved model adapter behind the gateway, bounded requests, provider-specific tokenizer accounting, and per-organization audit access. Test using synthetic data. The update service is a separate future component, with signed/versioned packages received only after admin authorization; it must not receive keys or customer prompts.

The server binds to loopback on purpose. Do not expose it on an organizational network until HTTPS, production credential management, organization isolation, rate limits, retention, authorization, and operational review have been implemented. The local SQLite file stores digests of high-entropy bearer keys plus metadata; keep it private. The ZIP intentionally excludes any database, keys, or generated cache. Ingested document contents and computed vectors remain in the local SQLite database; do not use sensitive data in this prototype.

## Five additional blueprint slices (not five complete modules)

The feature IDs refer to the original CogniForge 128-capability plan, documented in capabilities.json.

| Module | Implemented scope | Not implemented |
|---|---|---|
| 02 Data connectivity & discovery | Scoped metadata adapters, private agent, searchable catalog, steward review, drift holds | Live remote verification, cloud buckets, MongoDB, PDF, full constraints, workflow scheduler |
| 03 Loading & ingestion | 019 whitespace/Unicode normalization, 020 dedup, 021 bounded text validation, 022 overlapping word chunks, 023 source/version lineage, 024 manual idempotent refresh | OCR, general ETL, scheduled syncing/CDC |
| 04 Embeddings & vectors | 025 fixed offline hash64-v1 vector configuration, 027 sequential indexing, 029 hybrid feature overlap/cosine, 031 vector version, 032 refresh/re-index on source replacement | No trained semantic model, no vector DB adapters, ANN, benchmarking, automatic migrations |
| 05 Retrieval & knowledge | 033 deterministic lexical + hashed-vector ranking, 038 source grants checked before selecting content | No LLM rewrite, rerank model, text-to-SQL, GraphRAG or real model call |
| 06 Tokenization & context | 042 approximate character estimate; 043 pre-call context gate; 044 output reservation and greedy context selection | No real tokenizer registry, conversation memory, compression, full context debugger |

The original Module 01 service is not integrated; any identity demonstration in this prototype is independent. Module 08's gateway is a limited preview. The lab is a single-operator demonstration, with independent local keys and explicit source use grants. It does not claim to replace your existing role-policy module.

### Exercise all five modules end to end
Use the same virtual environment executable as above. In the examples below, replace KEY_ID and SOURCE_ID with IDs (not bearer keys) printed by the commands.

1. `python sample_fixture.py` creates a synthetic SQLite source (only if it does not exist).
2. `python gateway.py catalog CampusFixture synthetic-campus.sqlite` records tables/columns/primary keys without reading staff records. Run `python sample_fixture.py --add-column`, then repeat catalog to see schema drift.
3. `python gateway.py ingest RefundPolicy sample-policy.txt` ingests normalized text, writes chunks and deterministic vectors. Repeat without changing text to observe dedup. Edit the sample text and ingest again to observe version changes.
4. `python gateway.py create-key Lab` creates a model-capable local client. Keep ID and bearer key private.
5. `python gateway.py grant-source KEY_ID SOURCE_ID` explicitly authorizes that client to use the ingested source.
6. Start the server and open http://127.0.0.1:8111. Paste the bearer key and type 'refund period'; select **Include authorized local knowledge** and run. The mock response reports selected chunks and source/version references, not a real answer from an LLM.
7. In a separate terminal, run `python gateway.py revoke-source KEY_ID SOURCE_ID`, then retest. No knowledge is selected. Changing a source also clears existing grants, so content changes are fail-closed until reapproved.
8. Run `python gateway.py runs` to inspect local run metadata. The simulator does not persist user input prompts or generation text. The separately ingested knowledge text remains in SQLite.

The use_knowledge flag is a nonstandard opt-in extension to the demo API. The ordinary chat endpoint remains compatible with the subset documented above.

## V3: deeper local diagnostics (standalone preview, not merged)

This prototype builds on the V2 Knowledge Lab and V3 local diagnostics experiments. New features:

- **M02:** `python gateway.py discover-file Courses sample-catalog.csv` records UTF-8 CSV column names, row count and schema revision; TXT/MD report format and size only. CSV cells and document bodies are not persisted by discovery. CSV rows are parsed for validation and count, so this is not schema-only read of the input file itself. Only local explicit operator paths are supported. Add a column and run again to see schema drift; value-only changes do not change the schema revision. This is a limited file connector/discovery slice, not general database/cloud connectors.
- **M03:** `python gateway.py history SOURCE_ID` shows completed ingestion versions, content fingerprints, chunk counts, format and completion time. Repeated normalized content creates no new version. TXT and Markdown are supported by ingestion; CSV is metadata-only. Old chunk text is replaced, not versioned for rollback. Existing V2 databases gain the history table on startup, but old historical versions are not retroactively fabricated. Failed ingestion attempts are not durable jobs.
- **M04/M05:** results include lexical overlap, signed hashed-vector cosine and configured ranking weights for selected authorized chunks. This is an explainable heuristic, not a learned reranker. Source permission filtering still occurs before scoring; unauthorized source identifiers or scores are not returned.
- **M06:** `python gateway.py set-context-limit KEY_ID 512` sets a per-key estimated context limit between 256 and 4096. Other keys stay independent; operator settings persist in SQLite. Context diagnostics account for original prompt estimate, reserved output, selected retrieval cost, skipped candidates and remaining budget. These are estimates, not exact provider tokens or billing.
- **Gateway UI:** five stages show authorization, retrieval, context, mock model and audit status on successful calls, with JSON diagnostics. Errors still show the standard status/error code. No detailed failure-stage telemetry, full timing waterfall or persistent per-stage traces yet.

Run `python -m unittest -v` for the isolated regression suite. Fresh local databases are recommended for the demo; back up existing lab databases before testing upgrades. Do not use real organizational data. File discovery parses local supplied files only; it performs no network requests or attachment processing. No live LLM call, hosted deployment, telemetry or signed updater.

## Unified platform prototype

The dashboard lists all 16 modules / 128 original requirements with explicit implementation status and scope. Static capability metadata is available at `GET /api/blueprint`. The local bearer key authorizes fixed synthetic demonstrations at `POST /api/demo/{group}`. The group is an allowlisted identifier displayed in the UI, not a command or code path. No external requests or arbitrary execution are supported. Each demonstration uses temporary or in-memory synthetic state and is not a continuous real-world pipeline.

- [Architecture](docs/ARCHITECTURE.md)
- [Engineering continuity](docs/ENGINEERING_CONTEXT.md)
- [Capability inventory](capabilities.json)

The actual gateway and local knowledge subsystem are integrated; other module demonstrations exercise isolated reusable logic. This snapshot tracks 2 working bounded local slices, 70 partial, 34 simulated and 22 planned requirements, not 128 completed features. The combined suite contains 71 regression tests. They share a local dashboard and authorization gate, not a production data plane. The manifest is the authoritative scope register for this release.

## Durable deterministic evaluation (follow-up prototype)

An operator may register and evaluate bounded, local JSON fixtures without a model or network. Run the commands from the package folder using its local Python environment:

1. `python gateway.py eval-register Returns sample-eval-dataset.json`
2. `python gateway.py eval-run Returns 1 baseline sample-eval-baseline.json`
3. `python gateway.py eval-run Returns 1 candidate sample-eval-candidate.json`
4. `python gateway.py eval-compare BASELINE_RUN_ID CANDIDATE_RUN_ID` (replace with returned identifiers).
5. `python gateway.py eval-history Returns`

The supplied baseline passes both cases. The candidate intentionally fails the known case; its 50% pass rate and regression block eligibility. This is a genuine deterministic comparison of submitted outputs, not live model quality measurement. The versioned datasets and case assertion results are persisted in the local SQLite database. Candidate answer strings and retrieval/citation IDs are not stored in the results. Dataset evidence and expected answers ARE stored, so use synthetic content only. See [durable evaluation notes](docs/durable_evaluation.md).

### Open the evaluation report in a browser
Use the two returned run IDs in `python eval_report.py BASELINE_RUN_ID CANDIDATE_RUN_ID --output report.html`. Double-click the resulting file for a local, static visual comparison and the dataset's recorded run history. No gateway key, browser storage, external scripts or server endpoint is needed for this operator-only export. The same deterministic gate applies; the report does not deploy anything.

## Module 01 — register a local organization

Use a fresh database per organization. From PowerShell in the repository run

```powershell
.venv\Scripts\python.exe gateway.py --db data/college.sqlite register-org "College Lab"
.venv\Scripts\python.exe gateway.py --db data/college.sqlite create-key "Lab app"
.venv\Scripts\python.exe gateway.py --db data/college.sqlite serve --port 8112
```

Open http://127.0.0.1:8112/engineering and paste the key into the key field. Choose **Check organization**, send a simulated request and check again. GET /api/organization returns the registered name, ID and count of logged runs for the calling key, including denials. Any active key can read this profile.

Registration binds the entire database including existing records. It cannot be repeated. For another organization use a different database and port. Keep the same --db argument for every command targeting that organization. Operators must restrict filesystem access and separate service accounts for independent trust boundaries. Separate files alone do not isolate processes with shared OS permissions.
