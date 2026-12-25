# Connections

Restart the local gateway after upgrading. Open [Connections](http://127.0.0.1:8111/connections) or use the header link from Data. The page shows the signed-in key label and organization. Reloading the browser clears the session.

## Start with a saved connection

1. Select **Test connection** on a source with view and discover permission. For PostgreSQL and MySQL this verifies login over TLS and closes the connection without querying the catalog. For API sources the test sends a GET to the saved inventory endpoint. CSV checks the header and SQLite checks that the schema version can be read. A private agent must run on its host.
2. Check the last test time, duration and result. **Passed** describes a past check. Credentials and applied CA changes clear the current test status. Previous events remain under Activity. Older CLI tests may appear in Activity without a current status.
3. Select **View error** to review the reason and recovery options. Where authorized, upload a provider CA or edit credentials and retry. Check the application database name separately from the display name.
4. Open **Data** to run discovery explicitly. Connection tests never publish catalog metadata.

## Graphical setup on Windows

The local operator starts [Connection Access.cmd](../../Connection%20Access.cmd) by double-clicking it in the project folder. Select the correct account and key ID prefix, choose a permission, and confirm Allow or Revoke. Refresh Connections after changing grants. The launcher targets the default gateway file. For other databases use `python -m platform_modules.connections.access --db PATH` from the project root.

- **Create new connections** permits registering direct PostgreSQL, MySQL, OpenAPI and AI inventory endpoints. Only grant this to trusted operators who may configure outbound destinations. Creators can view, discover and edit their own new references, including PostgreSQL CA management. Revoking creation access leaves existing grants intact.
- **Edit credentials** permits replacing credentials on a single visible protected source. Original secrets are never returned to the browser. Use a separate reference for another database or destination to avoid mixing unrelated catalog history.
- **Manage CA certificates** permits applying, approving and removing PostgreSQL trust certificates. Users with discovery access can submit a CA for review.
- **Change host and port** together with **Edit credentials** allows changing a database endpoint after confirmation. This retains grants and historical events, clears current metadata, trust overrides and test status, and pauses bound plans until discovery and review. Use a new reference to keep the old connection available.

Use the local loopback gateway only. Enter credentials on the gateway computer. The form sends them to the local gateway for Windows DPAPI protection. Do not expose this HTTP preview to a network. Keep gateway files, backups and operator access protected.

Choose **New connection**, fill in your details and save. Saving does not contact the endpoint. For existing agent, environment and file registration, see [operator commands](../../docs/discovery.md). Existing CLI commands and the earlier agent entry point remain supported.

## Code layout

The web controls live in web/. api.py handles inventory and certificates, management.py handles forms and test results, connectors.py contains adapters, and diagnostics.py maps errors to safe messages. access.py and registry.py manage local permissions. vault.py protects credentials. cli.py retains terminal operations. agent.py publishes from a private host. Catalog comparison and stewardship remain under platform_modules/discovery.

Run `python -m unittest discover` from the project root. The optional `python -m tests.browser_smoke` check requires Windows, Edge and Playwright and uses synthetic sources.
