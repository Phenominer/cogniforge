# Durable deterministic evaluation continuation (M11)
The original workflow demo stays independent and ephemeral. The operator CLI uses regression_store.py to persist validated named JSON datasets (version, canonical content digest, cases and creation timestamp) and run results in the gateway's local SQLite database. It performs exact deterministic evaluation of submitted candidate outputs; no model or network. Identical dataset content reuses its earlier version; compare allows only runs evaluated against the same dataset revision. Invalid, duplicate or incomplete candidate case IDs reject the run. The eligibility gate requires all candidate cases to pass and no baseline regression. The CLI records this decision in its output only, not a real deployment release. Both dataset evidence and expected answers are stored locally; use synthetic fixture-only data. Candidate answers and source identifiers are excluded from run result records, although case IDs, assertion names and aggregate counts remain. The local operator has full database access; this is not a team-facing authenticated evaluation service. Run `python -m unittest -v test_regression_store` for reopen/version/gate tests.

## Operator-friendly evidence report
After recording two runs, open their comparison as a static local dashboard:

```bash
python eval_report.py BASELINE_RUN_ID CANDIDATE_RUN_ID --output report.html
```

Open the generated `report.html` in any browser. It shows both pass rates, percentage-point change, eligibility, changed cases, and the named dataset's run history. The script opens the existing DB read-only and uses the exact same immutable-version comparison and gate as the CLI. It does not expose an HTTP endpoint, include raw evidence or candidate answers, overwrite an existing report, or run JavaScript. Run names, IDs and case IDs may remain in the file, so only use synthetic non-sensitive labels. Use `--db` for a non-default database.
