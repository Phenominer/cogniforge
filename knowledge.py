"""Local, synthetic-data vertical slices for CogniForge modules 2–6."""
import csv
import hashlib
import json
import math
import re
from contextlib import closing
import sqlite3
import time
import unicodedata
import uuid
from pathlib import Path

VECTOR_VERSION = "hash64-v1"
MAX_DOC = 64000
TOKEN_RE = re.compile(r"[\w]+", re.UNICODE)

def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS catalogs(name TEXT PRIMARY KEY, schema_json TEXT NOT NULL,
      schema_digest TEXT NOT NULL, revision INTEGER NOT NULL, seen_at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS sources(source_id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL,
      digest TEXT NOT NULL, version INTEGER NOT NULL, updated_at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS chunks(source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
      ordinal INTEGER NOT NULL, content TEXT NOT NULL, digest TEXT NOT NULL,
      vector_json TEXT NOT NULL, vector_version TEXT NOT NULL, PRIMARY KEY(source_id,ordinal));
    CREATE TABLE IF NOT EXISTS ingestion_history(
      source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
      version INTEGER NOT NULL, digest TEXT NOT NULL, chunks INTEGER NOT NULL,
      format TEXT NOT NULL, completed_at INTEGER NOT NULL, PRIMARY KEY(source_id,version));
    CREATE TABLE IF NOT EXISTS app_limits(
      key_id TEXT PRIMARY KEY REFERENCES app_keys(key_id) ON DELETE CASCADE,
      context_limit INTEGER NOT NULL CHECK(context_limit BETWEEN 256 AND 4096));
    CREATE TABLE IF NOT EXISTS source_grants(key_id TEXT NOT NULL REFERENCES app_keys(key_id) ON DELETE CASCADE,
      source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE, PRIMARY KEY(key_id,source_id));
    """)

def encode_json(obj): return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"))
def hash_text(s): return hashlib.sha256(s.encode()).hexdigest()

def catalog_snapshot(db, name, path):
    # Operator-supplied local SQLite database opened read-only; no table rows queried.
    path=Path(path).resolve(strict=True)
    uri=path.as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri,uri=True)) as src, src:
        tables=src.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
        schema={}
        for (table,) in tables:
            rows=src.execute("SELECT name,type,pk FROM pragma_table_info(?) ORDER BY cid",(table,)).fetchall()
            schema[table]=[{"name":r[0],"type":r[1],"primary_key":bool(r[2])} for r in rows]
    encoded=encode_json(schema); hashed=hash_text(encoded)
    previous=db.execute("SELECT schema_json,schema_digest,revision FROM catalogs WHERE name=?",(name,)).fetchone()
    revision=1 if previous is None else previous["revision"]+int(previous["schema_digest"]!=hashed)
    diff={"added_tables":[],"removed_tables":[],"changed_tables":[]}
    if previous:
        old=json.loads(previous["schema_json"]); diff={"added_tables":sorted(set(schema)-set(old)),
          "removed_tables":sorted(set(old)-set(schema)),
          "changed_tables":sorted(table for table in set(old)&set(schema) if schema[table]!=old[table])}
    db.execute("INSERT INTO catalogs VALUES(?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET schema_json=excluded.schema_json,schema_digest=excluded.schema_digest,revision=excluded.revision,seen_at=excluded.seen_at",(name,encoded,hashed,revision,int(time.time())))
    return {"name":name,"revision":revision,"schema":schema,"drift":diff,"metadata_only":True}

def normalize(text):
    text=unicodedata.normalize("NFKC",text)
    return " ".join(text.split())

def tokenize(text): return TOKEN_RE.findall(text.lower())

def vector(text):
    # Offline feature hashing; not a trained embedding model or semantic understanding.
    out=[0]*64
    for t in tokenize(text):
        h=hashlib.sha256(t.encode()).digest()
        out[h[0]%len(out)]+=1 if h[1]%2==0 else -1
    norm=math.sqrt(sum(v*v for v in out))
    return [v/norm for v in out] if norm else [0.0]*len(out)

def discover_file(db,name,path):
    """Explicit operator-selected local file; persist metadata, never CSV cells."""
    path=Path(path)
    suffix=path.suffix.lower()
    if suffix not in {".csv",".txt",".md"}: raise ValueError("Supported formats: CSV, TXT, MD")
    with path.open("rb") as f:
        raw=f.read(MAX_DOC*4+1)
    if len(raw)>MAX_DOC*4: raise ValueError("File exceeds local lab limit")
    text=raw.decode("utf-8-sig")
    if suffix==".csv":
        import io
        reader=csv.reader(io.StringIO(text),strict=True)
        header=next(reader,[])
        if not header or any(not x.strip() for x in header) or len(header)!=len(set(header)):
            raise ValueError("CSV requires unique nonempty column headers")
        rows=0
        for row in reader:
            if len(row)!=len(header): raise ValueError("CSV row width differs from header")
            rows+=1
        metadata={"format":"csv","columns":header,"row_count":rows}
        schema={"format":"csv","columns":header}
    else:
        metadata={"format":suffix[1:],"bytes":len(raw),"characters":len(text)}
        schema={"format":suffix[1:]}
    hashed=hash_text(encode_json(schema))
    name="file:"+name
    old=db.execute("SELECT schema_digest,revision FROM catalogs WHERE name=?",(name,)).fetchone()
    rev=1 if old is None else old["revision"]+int(old["schema_digest"]!=hashed)
    db.execute("INSERT INTO catalogs VALUES(?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET schema_json=excluded.schema_json,schema_digest=excluded.schema_digest,revision=excluded.revision,seen_at=excluded.seen_at",(name,encode_json(metadata),hashed,rev,int(time.time())))
    return {"name":name,"revision":rev,"metadata":metadata,"schema_changed":bool(old and old["schema_digest"]!=hashed),"metadata_only":True}

def ingest(db,name,text,format="txt"):
    if len(text)>MAX_DOC:raise ValueError("Document exceeds local lab limit")
    normalized=normalize(text)
    if not normalized:raise ValueError("Empty document")
    hashed=hash_text(normalized)
    old=db.execute("SELECT source_id,digest,version FROM sources WHERE name=?",(name,)).fetchone()
    if old and old["digest"]==hashed:
        return {"source_id":old["source_id"],"version":old["version"],"changed":False}
    source_id=old["source_id"] if old else uuid.uuid4().hex
    version=old["version"]+1 if old else 1
    # Refresh content loses previous grants: explicit reapproval for replacement content.
    if old:
        db.execute("DELETE FROM source_grants WHERE source_id=?",(source_id,))
        db.execute("DELETE FROM chunks WHERE source_id=?",(source_id,))
        db.execute("UPDATE sources SET digest=?,version=?,updated_at=? WHERE source_id=?",(hashed,version,int(time.time()),source_id))
    else:db.execute("INSERT INTO sources VALUES(?,?,?,?,?)",(source_id,name,hashed,version,int(time.time())))
    words=normalized.split()
    seen=set()
    for start in range(0,len(words),80):
        content=" ".join(words[start:start+100]); fingerprint=hash_text(content)
        if fingerprint in seen:continue
        seen.add(fingerprint)
        db.execute("INSERT INTO chunks VALUES(?,?,?,?,?,?)",(source_id,start//80,content,fingerprint,encode_json(vector(content)),VECTOR_VERSION))
        if start+100>=len(words):break
    db.execute("INSERT INTO ingestion_history VALUES(?,?,?,?,?,?)",(source_id,version,hashed,len(seen),format,int(time.time())))
    return {"source_id":source_id,"version":version,"changed":True,"chunks":len(seen)}

def grant(db,key_id,source_id):
    # Operator policy; explicit source use grant. Model permission independently enforced.
    db.execute("INSERT OR IGNORE INTO source_grants VALUES(?,?)",(key_id,source_id))

def revoke(db,key_id,source_id):
    return db.execute("DELETE FROM source_grants WHERE key_id=? AND source_id=?",(key_id,source_id)).rowcount>0

def retrieve(db,key_id,query,limit=3):
    if not query.strip():return []
    q=vector(query); terms=set(tokenize(query)); scored=[]
    # Filter by grants before loading or scoring chunk content.
    rows=db.execute("""SELECT c.*,s.name,s.version FROM chunks c JOIN sources s USING(source_id)
      JOIN source_grants g USING(source_id) JOIN app_keys k ON k.key_id=g.key_id
      WHERE g.key_id=? AND k.active=1 AND k.model_allowed=1 AND c.vector_version=?""",(key_id,VECTOR_VERSION))
    for row in rows:
        lexical=len(terms&set(tokenize(row["content"])))/max(1,len(terms))
        dot=sum(a*b for a,b in zip(q,json.loads(row["vector_json"])))
        score=.7*lexical+.3*max(0,dot)
        if lexical>0: scored.append({"source":row["name"],"source_id":row["source_id"],"version":row["version"],
             "chunk":row["ordinal"],"content":row["content"],"score":round(score,4),"ranking":{"lexical_overlap":round(lexical,4),"vector_cosine":round(dot,4),"weights":{"lexical":0.7,"vector":0.3}}})
    return sorted(scored,key=lambda x:(-x["score"],x["source_id"],x["chunk"]))[:limit]

def budget(prompt_estimate,max_output,retrieved,estimate,limit=4096):
    if prompt_estimate+max_output>limit:return None
    remaining=limit-prompt_estimate-max_output
    selected=[]
    skipped=0
    for item in retrieved:
        cost=estimate(item["content"])
        if cost<=remaining:
            selected.append(item);remaining-=cost
        else: skipped+=1
    return {"selected":selected,"retrieval_tokens_estimate":limit-prompt_estimate-max_output-remaining,
            "remaining_estimate":remaining,"context_limit":limit,"prompt_estimate":prompt_estimate,"reserved_output":max_output,"skipped_for_budget":skipped}
