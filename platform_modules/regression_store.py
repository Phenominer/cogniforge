"""Durable deterministic local evaluation datasets and candidate results.

No model calls or user code execution. Operator-run, synthetic fixtures only.
"""
import hashlib
import json
import re
import time
import uuid
from platform_modules.workflow_eval import evaluate_case, compare_versions

MAX_CASES=100
MAX_TEXT=8192
ID=re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
def canonical(value):return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)
def checked_id(value):
    if type(value) is not str or not ID.fullmatch(value):raise ValueError("invalid identifier")
    return value
def text(value,nullable=False):
    if value is None and nullable:return
    if type(value) is not str or not 1 <= len(value)<=MAX_TEXT:raise ValueError("invalid text value")
def ids(values):
    if type(values) is not list or len(values)>100:raise ValueError("invalid identifier list")
    for v in values:checked_id(v)
    if len(set(values))!=len(values):raise ValueError("duplicate identifier")
def check_cases(cases):
    if type(cases) is not list or not 1<=len(cases)<=MAX_CASES:raise ValueError("dataset size out of range")
    seen=set()
    for case in cases:
        if type(case) is not dict or set(case)!={"id","expected","relevant","authorized","evidence"}:raise ValueError("invalid case fields")
        cid=checked_id(case["id"])
        if cid in seen:raise ValueError("duplicate case")
        seen.add(cid);text(case["expected"],nullable=True);ids(case["relevant"]);ids(case["authorized"])
        evidence=case["evidence"]
        if type(evidence) is not dict or len(evidence)>100:raise ValueError("invalid evidence")
        for key,value in evidence.items():checked_id(key);text(value)
        if not set(case["relevant"])<=set(case["authorized"])<=set(evidence):raise ValueError("inconsistent evidence scope")
        if case["expected"] is not None and not any(evidence[k]==case["expected"] for k in case["relevant"]):
            raise ValueError("expected text not present in relevant evidence")
    return cases
def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS eval_datasets(
      name TEXT NOT NULL, version INTEGER NOT NULL, digest TEXT NOT NULL,
      cases_json TEXT NOT NULL, created_at INTEGER NOT NULL,
      PRIMARY KEY(name,version), UNIQUE(name,digest));
    CREATE TABLE IF NOT EXISTS eval_runs(
      run_id TEXT PRIMARY KEY, dataset_name TEXT NOT NULL, dataset_version INTEGER NOT NULL,
      label TEXT NOT NULL, created_at INTEGER NOT NULL, results_json TEXT NOT NULL,
      FOREIGN KEY(dataset_name,dataset_version) REFERENCES eval_datasets(name,version));
    """)
def register(db,name,cases):
    checked_id(name);check_cases(cases)
    encoded=canonical(cases);digest=hashlib.sha256(encoded.encode()).hexdigest()
    existing=db.execute("SELECT version,digest FROM eval_datasets WHERE name=? AND digest=?",(name,digest)).fetchone()
    if existing:return {"name":name,"version":existing["version"],"digest":digest,"changed":False}
    version=db.execute("SELECT coalesce(max(version),0)+1 FROM eval_datasets WHERE name=?",(name,)).fetchone()[0]
    db.execute("INSERT INTO eval_datasets VALUES(?,?,?,?,?)",(name,version,digest,encoded,int(time.time())))
    return {"name":name,"version":version,"digest":digest,"changed":True}
def record(db,name,version,label,outputs):
    checked_id(name);checked_id(label)
    if type(version) is not int or version<1:raise ValueError("invalid dataset version")
    row=db.execute("SELECT cases_json FROM eval_datasets WHERE name=? AND version=?",(name,version)).fetchone()
    if row is None:raise ValueError("dataset version not found")
    cases=json.loads(row["cases_json"])
    if type(outputs) is not list or len(outputs)!=len(cases):raise ValueError("candidate must cover every case")
    mapped={}
    for item in outputs:
        if type(item) is not dict or set(item)!={"id","retrieved","answer","citations"}:raise ValueError("invalid candidate fields")
        cid=checked_id(item["id"])
        if cid in mapped:raise ValueError("duplicate candidate")
        ids(item["retrieved"]);ids(item["citations"]);text(item["answer"],nullable=True)
        mapped[cid]=item
    if mapped.keys()!={c["id"] for c in cases}:raise ValueError("candidate must cover identical case IDs")
    evaluated=[evaluate_case(c,mapped[c["id"]]["retrieved"],mapped[c["id"]]["answer"],mapped[c["id"]]["citations"]) for c in cases]
    # Only aggregate/per-case assertions and counts are saved, not candidate text or source IDs.
    results=[{k:v for k,v in row.items() if k!="unauthorized_ids"}|{"unauthorized_count":len(row["unauthorized_ids"])} for row in evaluated]
    run_id=uuid.uuid4().hex
    db.execute("INSERT INTO eval_runs VALUES(?,?,?,?,?,?)",(run_id,name,version,label,int(time.time()),canonical(results)))
    return {"run_id":run_id,"dataset":name,"version":version,"label":label,"result":results,"passed":all(r["pass"] for r in results)}
def compare(db,baseline,candidate):
    checked_id(baseline);checked_id(candidate)
    rows=[db.execute("SELECT * FROM eval_runs WHERE run_id=?",(x,)).fetchone() for x in (baseline,candidate)]
    if any(row is None for row in rows):raise ValueError("run not found")
    a,b=rows
    if (a["dataset_name"],a["dataset_version"])!=(b["dataset_name"],b["dataset_version"]):raise ValueError("compare only identical immutable dataset versions")
    out=compare_versions(json.loads(a["results_json"]),json.loads(b["results_json"]))
    return out|{"baseline_run":baseline,"candidate_run":candidate,"dataset":a["dataset_name"],"version":a["dataset_version"],
                "eligible":not out["regressed_cases"] and out["candidate_pass_rate"]==1.0}
def history(db,name):
    checked_id(name)
    return [dict(row) for row in db.execute("SELECT run_id,dataset_name,dataset_version,label,created_at FROM eval_runs WHERE dataset_name=? ORDER BY created_at,run_id",(name,))]
