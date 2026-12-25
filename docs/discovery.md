# Data workspace

Start with the [Windows setup](../README.md). Browse to / and select **Connect data**. Only approved references are shown. Discovery creates gateway metadata and audit history. There is no source write or append endpoint. Classification is advisory and does not authorize ingestion or inference.

## Windows credential storage

Install requirements.txt and requirements-db.txt in the project virtual environment. Restart the gateway after upgrading. Run the operator commands under the same Windows account that runs the gateway. Use a dedicated Windows account and restrict access to the project, database and backups. Use only synthetic data until production controls are verified.

```powershell
python gateway.py secure-connect Sales PostgreSQL
python gateway.py secure-connect Models AI
python gateway.py data-access Sales KEY_ID view discover
python gateway.py data-access Models KEY_ID view discover
```

Replace KEY_ID with the identifier of a new, unshared access key. Use separate keys for separate responsibilities. The same commands work with MySQL and OpenAPI. Registration does not contact a provider or grant access. Run discovery explicitly in the workspace.

Enter the hostname and port or fixed HTTPS metadata URL at the prompt. Never include credentials in URLs, paths, reference names or command arguments. Enter the API token or database name, username and password at the hidden prompts. Use a provider token limited to metadata or a database role limited to the necessary schemas. PostgreSQL requires verify-full with system roots by default. MySQL requires certificate and hostname verification. Existing environment configurations with unsupported options, local sockets or weaker TLS must be updated.

```powershell
python gateway.py rotate-credential Sales
python gateway.py disable-credential Models
```

Rotation replaces the locally stored credential for the existing destination. It can also restore a disabled reference. Rotate or revoke the original at the provider separately. Disable blocks new discoveries and discards results arriving from an older credential version. It does not cancel an already issued request or remove approved catalog entries. Remove view permission separately if necessary.

The connection_credentials table holds a Windows DPAPI blob bound to organization, reference, connector, destination and version. No decrypt or export route exists. Credential lifecycle events appear under Activity. Windows account protection does not isolate processes running as that account or encrypt the rest of the catalog. Hostnames, URLs, labels, event history and discovered metadata remain readable in the gateway database. Restoring the database alone may not restore access to Windows-protected credentials. Re-enter credentials after migration.

Existing environment references and private-agent secrets are separate from this vault. To migrate a direct environment connection, create a new protected reference, verify discovery, transfer the intended grants and remove the old grants and environment secrets. Existing keys are not rotated automatically.

## PostgreSQL CA certificate

For a direct Windows-protected PostgreSQL source, open Sources → Upload CA certificate. Users with view and discover can upload for approval. An operator grants `manage-ca` separately for approving, rejecting or replacing a CA. The following example replaces the entire permission set for this reference and key.

```powershell
python gateway.py data-access Sales KEY_ID view discover review manage-ca
```

Choose a single provider-issued PEM CA file (up to 16 KiB). Review the SHA-256 fingerprint against a trusted copy from the cluster control panel and confirm. Never upload private keys. The public CA is copied into the gateway database. Custom CA → Restore system trust removes it. Discovery remains manual with verify-full. A valid CA file alone does not demonstrate that the host matches or that the provider issued the server certificate.

Alternatively, an operator can import a local copy with `python gateway.py set-ca Sales "C:\path\ca-certificate.crt"`. Both methods log trust changes in Activity. Replacing a CA affects future discoveries for everyone using that source. Only grant this right to trusted administrators.

## File and environment-based direct sources

Use the project virtual environment. Run only the examples that apply. Replace example paths and URLs with trusted metadata endpoints. Supply secrets through the gateway process environment before starting it. For a non-default organization database, put `--db PATH` before every subcommand.

```powershell
python -m pip install -r requirements-db.txt
python gateway.py add-connection Sales SQLite C:\Lab\sales.db
python gateway.py add-connection Inventory CSV sample-catalog.csv
python gateway.py add-connection Warehouse PostgreSQL WAREHOUSE_DSN
python gateway.py add-connection Store MySQL STORE_CONFIG
python gateway.py add-connection Orders OpenAPI https://service.example/openapi.json --token-env ORDERS_TOKEN
python gateway.py add-connection Models AI https://provider.example/v1/models --token-env MODEL_LIST_TOKEN
```

- PostgreSQL reads a psycopg DSN from WAREHOUSE_DSN. MySQL reads PyMySQL connection options as JSON from STORE_CONFIG. Use TLS and read-only accounts restricted to approved metadata. Both adapters query information_schema in a read-only transaction.
- OpenAPI expects a JSON document with paths and optionally component schemas. It inventories GET routes without calling them. AI expects a model inventory with a data array containing id strings. It sends no prompts. A configured token is a bearer token. Use trusted fixed endpoints only. Redirects are disabled.
- CSV expects a single-line UTF-8 header up to 64 KiB. SQLite uses read-only mode. Keep source files separate from the gateway database. The operator controls the entire source boundary. For narrower permissions, expose a curated file or restrict the database account.
- The preview accepts up to 2,000 fields per snapshot. A source with no remaining fields is a breaking change if it previously had fields. Normalized name collisions fail discovery and preserve the previous revision.

## Permissions and review

```powershell
python gateway.py create-key Steward --deny-model
python gateway.py data-access Inventory KEY_ID view discover review
python gateway.py bind-plan Inventory DailyImport
```

Replace KEY_ID with the printed ID. Sign in with the separate bearer key. Each data-access call replaces all grants for that key and reference. Omit rights to remove those grants. New keys have no discovery rights. Local operators with file access manage registration and grants. The browser displays effective rights. Use separate keys for reviewers and operators when needed.

Select Discover, inspect the Catalog and open Reviews. A reviewer can approve a label and enter a business meaning. Removal or a change to an existing field pauses bound plan records. Resolving drift clears the hold after pending classifications are reviewed. This preview records plan state only. External schedulers do not consume these holds. Activity shows the last 20 events per source. The gateway database retains metadata snapshots, so protect it as organizational data.

## Private agent

Register on the gateway and grant the agent its own publish-only data permission. Grant a human key view and review separately.

```powershell
python gateway.py add-connection Branch SQLite "@agent"
python gateway.py create-key BranchAgent --deny-model
python gateway.py data-access Branch AGENT_KEY_ID publish
python gateway.py data-access Branch HUMAN_KEY_ID view review
```

Run the following from the project root on the source host with COGNIFORGE_AGENT_KEY injected into the process environment.

```powershell
python -m platform_modules.connections.agent http://127.0.0.1:8111 Branch SQLite C:\Lab\branch.db
```

The agent is a one-shot outbound metadata publisher. Its source path stays local. Use loopback for this preview. Remote operation requires independently secured HTTPS infrastructure. Agent snapshots are trusted input and have no device attestation or replay protection.

## Verification record

- `python -m unittest discover` passed 80 tests. The five discovery tests cover denied and revoked grants, CSV and SQLite file integrity, stale approvals, drift holds, agent publication and mocked API/model payloads.
- `python -m tests.browser_smoke` passed with Playwright and local Edge. It uses a temporary organization and synthetic CSV. The browser checks discovery, review, catalog search and phone-width overflow.
- Live PostgreSQL, MySQL, REST, provider and remote agent interoperability remain unverified. No capability status was promoted.
