"""Export a local, aggregate-only HTML comparison for two stored eval runs."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from contextlib import closing
import sqlite3

from platform_modules import regression_store

ROOT = Path(__file__).resolve().parent

CSS = """
:root{color-scheme:dark;background:#0b1020;color:#e8eef9;font-family:system-ui,sans-serif}
*{box-sizing:border-box}body{margin:0}main{max-width:1080px;margin:auto;padding:24px}
h1{font-size:clamp(1.75rem,5vw,3rem);letter-spacing:-.04em;margin:.4em 0}
h2{font-size:1.2rem}p,small{color:#b0bfda;line-height:1.6}section{background:#121b2f;border:1px solid #283956;border-radius:16px;padding:20px;margin:20px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
.card{background:#18243a;padding:18px;border-radius:10px}strong.number{display:block;font-size:2rem}
.good{color:#a6f4b9}.bad{color:#ffb5b3}code{overflow-wrap:anywhere;color:#c6dcff}
.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;text-align:left}th,td{padding:12px;border-bottom:1px solid #33435c}th{color:#a9c0e6}li{margin:.5em 0}
"""

def _time(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds")

def _list(values):
    if not values:
        return "<p>None</p>"
    return "<ul>" + "".join(f"<li>{escape(value)}</li>" for value in values) + "</ul>"

def render_report(db_path, baseline, candidate):
    """Read the selected runs from SQLite without creating or changing the DB."""
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        comparison = regression_store.compare(db, baseline, candidate)
        rows = regression_store.history(db, comparison["dataset"])
    b = comparison["baseline_pass_rate"]
    c = comparison["candidate_pass_rate"]
    decision = "ELIGIBLE" if comparison["eligible"] else "BLOCKED"
    decision_class = "good" if comparison["eligible"] else "bad"
    # Show only metadata for the chosen dataset. Never include candidate answers,
    # expected answer strings, evidence, retrieval IDs, API keys or request logs.
    history = []
    for row in rows:
        role = "Baseline" if row["run_id"] == baseline else ""
        if row["run_id"] == candidate:
            role = (role + " / Candidate").lstrip(" /")
        history.append("<tr>" + "".join(
            f"<td>{escape(str(v))}</td>" for v in (
                row["label"], row["dataset_version"], row["run_id"], _time(row["created_at"]), role or "—"
            )
        ) + "</tr>")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CogniForge · Evaluation Evidence</title><style>{CSS}</style></head>
<body><main><small>COGNIFORGE / OFFLINE EVALUATION</small><h1>Regression review</h1>
<p>Dataset <code>{escape(comparison['dataset'])}</code> · immutable version {comparison['version']}</p>
<p>This is a local snapshot of deterministic checks on submitted synthetic candidate outputs, not live model quality or a deployment approval.</p>
<section aria-label="Comparison"><h2>Candidate gate</h2><div class="grid">
<div class="card">Baseline pass rate<strong class="number">{b:.0%}</strong></div>
<div class="card">Candidate pass rate<strong class="number">{c:.0%}</strong></div>
<div class="card">Pass rate change<strong class="number">{(c-b)*100:+.0f} pp</strong></div>
<div class="card">Eligibility<strong class="number {decision_class}">{decision}</strong></div>
</div><p>Eligibility requires 100% candidate passes and no regressed cases against the same immutable dataset version.</p></section>
<section><h2>Case changes</h2><div class="grid"><div><h3 class="bad">Regressed</h3>{_list(comparison['regressed_cases'])}</div>
<div><h3 class="good">Improved</h3>{_list(comparison['improved_cases'])}</div></div></section>
<section><h2>Recorded run history</h2><p>Runs from this dataset, including other versions for context only. Use identical versions when comparing.</p>
<div class="table-wrap"><table><thead><tr><th>Label</th><th>Version</th><th>Run ID</th><th>Created (UTC)</th><th>Selected as</th></tr></thead>
<tbody>{''.join(history)}</tbody></table></div></section>
<p>Local operator export · no external assets, network requests, scripts, or raw evidence.</p></main></body></html>"""

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "data" / "gateway.sqlite"))
    parser.add_argument("baseline")
    parser.add_argument("candidate")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        html = render_report(args.db, args.baseline, args.candidate)
        # Fail rather than overwrite an existing file.
        with args.output.open("x", encoding="utf-8") as output:
            output.write(html)
    except (ValueError, sqlite3.Error, OSError) as exc:
        parser.exit(2, f"Cannot export report: {exc}\n")
    print(f"Report created: {args.output}")

if __name__ == "__main__":
    main()
