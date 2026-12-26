"""Local CogniForge gateway with simulated inference and opt-in metadata discovery."""
import argparse
import hashlib
import hmac
import os
import secrets
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager, asynccontextmanager
from threading import Thread
from platform_modules.orchestration import graph_index, graph_api
from platform_modules.intelligence import api as intelligence
from pathlib import Path
from typing import Literal
import knowledge
from platform_modules.identity import api as team_api, store as identities
from platform_modules.connections import policy
from platform_modules.orchestration import api as knowledge_api
from platform_modules import discovery, connections
from platform_modules.connections import api as connection_api, cli as connection_cli
from fastapi.staticfiles import StaticFiles
import json
from platform_modules import regression_store
from platform_modules.catalog import manifest
from platform_modules import (knowledge_demo, identity_policy, prompt_models_cache, workflow_eval, defense_infra_finops, observability_lifecycle)

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

MODEL = "cogniforge-demo"
MAX_BODY = 32_768
ROOT = Path(__file__).resolve().parent

@contextmanager
def connect(path):
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        yield db

def init_db(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS organization (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1),
            org_id TEXT UNIQUE NOT NULL, name TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS app_keys (
            key_id TEXT PRIMARY KEY, label TEXT NOT NULL, digest TEXT UNIQUE NOT NULL,
            model_allowed INTEGER NOT NULL CHECK(model_allowed IN (0,1)),
            active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))
        );
        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY, key_id TEXT NOT NULL REFERENCES app_keys(key_id),
            model TEXT NOT NULL, outcome TEXT NOT NULL,
            input_estimate INTEGER NOT NULL, output_estimate INTEGER NOT NULL, timestamp INTEGER NOT NULL
        );
        """)
        knowledge.init(db)
        connections.init(db)
        identities.init(db)
        knowledge_api.init(db)
        graph_index.init(db)
        regression_store.init(db)
    if os.name != "nt":
        os.chmod(path, 0o600)

def register_org(path, name):
    name = name.strip()
    if not 1 <= len(name) <= 100 or not name.isprintable():
        raise ValueError("Use 1–100 printable characters for the organization name.")
    init_db(path)
    org_id = uuid.uuid4().hex
    with connect(path) as db:
        inserted = db.execute(
            "INSERT INTO organization VALUES (1, ?, ?) ON CONFLICT(singleton) DO NOTHING",
            (org_id, name),
        )
        if not inserted.rowcount:
            raise ValueError("Organization already registered. Use a separate --db for another organization.")
    return org_id

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def create_key(path, label, allowed=True):
    init_db(path)
    key_id = uuid.uuid4().hex
    plain = "cf-demo-" + secrets.token_urlsafe(32)
    with connect(path) as db:
        db.execute("INSERT INTO app_keys(key_id,label,digest,model_allowed) VALUES (?,?,?,?)",
                   (key_id,label,digest(plain),int(allowed)))
    return key_id, plain

def revoke_key(path, key_id):
    with connect(path) as db:
        return db.execute("UPDATE app_keys SET active=0 WHERE key_id=?", (key_id,)).rowcount == 1

def estimate(text):
    # Deliberately not a tokenizer or billable token count.
    return max(1, (len(text)+3)//4)

class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["system","user","assistant"]
    content: str = Field(min_length=1, max_length=8192)

class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(min_length=1, max_length=80)
    messages: list[Message] = Field(min_length=1, max_length=16)
    max_tokens: int = Field(default=120, ge=1, le=1024)
    stream: Literal[False] = False
    use_knowledge: bool = False

class BodyLimit:
    """Bound JSON input even when Content-Length is absent."""
    def __init__(self, app):
        self.app = app
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or (scope.get("path") != "/v1/chat/completions" and not scope.get("path","").startswith(("/api/data/","/api/team/","/api/knowledge/"))):
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            body.extend(event.get("body", b""))
            limit = 4_000_000 if scope["path"] == "/api/data/publish" else (
                250_000 if scope["path"] == "/api/graph/review" else MAX_BODY)
            if scope["path"] in ("/api/knowledge/preview","/api/knowledge/build","/api/knowledge/edit","/api/data/approve-batch"):
                limit = 1_000_000
            if len(body) > limit:
                return await error(413,"request_too_large")(scope, receive, send)
            if not event.get("more_body", False):
                break
        sent = False
        async def replay():
            nonlocal sent
            if not sent:
                sent=True
                return {"type":"http.request","body":bytes(body),"more_body":False}
            return await receive()
        return await self.app(scope,replay,send)

def error(status, code):
    return JSONResponse({"error":{"message":code.replace("_"," "), "type":"invalid_request_error","code":code}},status_code=status)

def create_app(path):
    init_db(path)
    @asynccontextmanager
    async def lifespan(app):
        worker.stop.clear()
        thread = Thread(target=worker.run, daemon=True)
        thread.start()
        try:
            yield
        finally:
            worker.stop.set()
            thread.join()
            worker.close()

    worker = graph_index.Worker(path, connect)
    app=FastAPI(title="CogniForge Gateway Preview",docs_url=None,redoc_url=None,openapi_url=None,
                lifespan=lifespan)
    app.state.graph_worker = worker
    app.add_middleware(BodyLimit)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Do not echo invalid user input back anywhere.
        return error(400,"unsupported_or_invalid_request")

    def identify(request):
        header = request.headers.get("Authorization","")
        if not header.startswith("Bearer ") or len(header) > 128:
            return None
        hashed=digest(header[7:])
        with connect(path) as db:
            if header.startswith("Bearer session-"):
                return identities.session(db,header[7:])
            key=db.execute("SELECT key_id,digest,model_allowed,active FROM app_keys WHERE digest=?", (hashed,)).fetchone()
        if key is None or not key["active"] or not hmac.compare_digest(key["digest"], hashed):
            return None
        return key

    def audit(key_id, outcome, inputs=0, outputs=0):
        run_id="chatcmpl-"+uuid.uuid4().hex
        with connect(path) as db:
            db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?)",
                       (run_id,key_id,MODEL,outcome,inputs,outputs,int(time.time())))
        return run_id

    access = connection_api.install(app, path, connect, identify)
    team_api.install(app,path,connect,identify,policy.actions,policy.GLOBAL)
    discovery.install(app, path, connect, *access)
    knowledge_api.install(app,path,connect,*access)
    graph_api.install(app, worker, *access, knowledge_api.ADAPTERS)
    intelligence.install(app, worker, *access)
    app.mount("/connection-assets", StaticFiles(directory=ROOT/"platform_modules"/"connections"/"web"))
    app.mount("/assets", StaticFiles(directory=ROOT/"web"))

    @app.get("/connections",response_class=HTMLResponse)
    @app.get("/knowledge",response_class=HTMLResponse)
    @app.get("/models",response_class=HTMLResponse)
    @app.get("/engineering",response_class=HTMLResponse)
    @app.get("/",response_class=HTMLResponse)
    def ui(request: Request):
        if request.url.path in ("/","/connections","/knowledge","/models"):
            return HTMLResponse((ROOT/"web"/"workspace.html").read_text(encoding="utf-8"),
                headers={"Cache-Control":"no-store","Content-Security-Policy":"default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"})
        page = "index.html"
        return HTMLResponse((ROOT/page).read_text(encoding="utf-8"),
            headers={"Cache-Control":"no-store","Content-Security-Policy":"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"})

    @app.get("/health")
    def health():
        return {"status":"ok","mode":"deterministic-simulation","outbound_model_calls":False}

    @app.get("/api/organization")
    def organization(request: Request):
        key = identify(request)
        if key is None:
            return error(401, "invalid_api_key")
        with connect(path) as db:
            org = db.execute("SELECT org_id, name FROM organization").fetchone()
            if org is None:
                return error(404, "organization_not_registered")
            count = db.execute("SELECT COUNT(*) FROM runs WHERE key_id=?", (key["key_id"],)).fetchone()[0]
        return JSONResponse({**dict(org), "key_runs": count}, headers={"Cache-Control": "no-store"})

    @app.get("/api/blueprint")
    def blueprint():
        return {"modules":manifest(),"source":"Original 128-feature blueprint",
                "note":"Statuses describe only this standalone prototype; planned items are not implemented."}

    @app.post("/api/demo/{group}")
    def demo_group(group: str, request: Request):
        key=identify(request)
        if key is None: return error(401,"invalid_api_key")
        if not key["model_allowed"]: return error(403,"model_not_allowed")
        # Fixed allowlist only. No arbitrary commands, code, paths or network targets.
        runners={"identity":identity_policy.demo,"knowledge":knowledge_demo.demo,
                 "prompts":prompt_models_cache.demo,"workflow":workflow_eval.demo,
                 "defense":defense_infra_finops.demo,"lifecycle":observability_lifecycle.demo}
        runner=runners.get(group)
        if runner is None: return error(404,"demo_not_available")
        return {"group":group,"fixture":"synthetic","result":runner()}

    @app.get("/v1/models")
    def models(request: Request):
        key=identify(request)
        if key is None: return error(401,"invalid_api_key")
        return {"object":"list","data":[{"id":MODEL,"object":"model","owned_by":"local-demo"}] if key["model_allowed"] else []}

    @app.post("/v1/chat/completions")
    def complete(request: Request, payload: ChatRequest):
        key=identify(request)
        if key is None: return error(401,"invalid_api_key")
        if not key["model_allowed"] or payload.model != MODEL:
            audit(key["key_id"],"denied")
            return error(403,"model_not_allowed")
        in_est=sum(estimate(msg.content) for msg in payload.messages)
        with connect(path) as db:
            limit_row=db.execute("SELECT context_limit FROM app_limits WHERE key_id=?",(key["key_id"],)).fetchone()
        limit=limit_row["context_limit"] if limit_row else 4096
        if in_est+payload.max_tokens > limit:
            audit(key["key_id"],"budget_rejected",in_est)
            return error(400,"estimated_context_budget_exceeded")
        if not any(msg.role=="user" for msg in payload.messages):
            return error(400,"user_message_required")
        retrieved=[]
        if payload.use_knowledge:
            query=next(msg.content for msg in reversed(payload.messages) if msg.role=="user")
            with connect(path) as db:
                retrieved=knowledge.retrieve(db,key["key_id"],query)
        context=knowledge.budget(in_est,payload.max_tokens,retrieved,estimate,limit=limit)
        if context is None:
            return error(400,"estimated_context_budget_exceeded")
        in_est+=context["retrieval_tokens_estimate"]
        full_response="CogniForge local simulator: request accepted. No external model was contacted."
        if payload.use_knowledge:
            full_response += " Authorized knowledge chunks selected: "+str(len(context["selected"]))+"."
        response=full_response[:payload.max_tokens*4]
        out_est=estimate(response)
        run_id=audit(key["key_id"],"completed",in_est,out_est)
        return {"id":run_id,"object":"chat.completion","created":int(time.time()),"model":MODEL,
                "choices":[{"index":0,"message":{"role":"assistant","content":response},"finish_reason":"length" if len(response)<len(full_response) else "stop"}],
                "usage":{"prompt_tokens":in_est,"completion_tokens":out_est,"total_tokens":in_est+out_est},
                "cogniforge":{"mode":"simulation","usage_is_character_estimate":True,"provider_cost":0,"knowledge_sources":[{k:v for k,v in item.items() if k!="content"} for item in context["selected"]],"context":{k:v for k,v in context.items() if k!="selected"},"stages":[{"name":"authorization","status":"passed"},{"name":"retrieval","status":"completed" if payload.use_knowledge else "skipped","candidates":len(retrieved)},{"name":"context","status":"passed","selected":len(context["selected"])},{"name":"model","status":"simulated"},{"name":"audit","status":"recorded"}]}}
    return app

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",default=str(ROOT/"data"/"gateway.sqlite"))
    subs=parser.add_subparsers(dest="cmd",required=True)
    subs.add_parser("register-org").add_argument("name")
    new=subs.add_parser("create-key"); new.add_argument("label"); new.add_argument("--deny-model",action="store_true")
    rev=subs.add_parser("revoke-key"); rev.add_argument("key_id")
    cat=subs.add_parser("catalog"); cat.add_argument("name"); cat.add_argument("sqlite_path")
    filecat=subs.add_parser("discover-file"); filecat.add_argument("name"); filecat.add_argument("file")
    hist=subs.add_parser("history"); hist.add_argument("source_id")
    lim=subs.add_parser("set-context-limit"); lim.add_argument("key_id"); lim.add_argument("limit",type=int)
    ing=subs.add_parser("ingest"); ing.add_argument("name"); ing.add_argument("file")
    gs=subs.add_parser("grant-source"); gs.add_argument("key_id"); gs.add_argument("source_id")
    rs=subs.add_parser("revoke-source"); rs.add_argument("key_id"); rs.add_argument("source_id")
    subs.add_parser("sources")
    er=subs.add_parser("eval-register"); er.add_argument("name"); er.add_argument("file")
    ev=subs.add_parser("eval-run"); ev.add_argument("name"); ev.add_argument("version",type=int); ev.add_argument("label"); ev.add_argument("file")
    ec=subs.add_parser("eval-compare"); ec.add_argument("baseline"); ec.add_argument("candidate")
    eh=subs.add_parser("eval-history"); eh.add_argument("name")
    subs.add_parser("runs")
    serve=subs.add_parser("serve"); serve.add_argument("--port",type=int,default=8111)
    connection_cli.setup(subs)
    args=parser.parse_args()
    if connection_cli.handle(args, parser, init_db, connect, digest):
        return
    elif args.cmd=="register-org":
        try:
            print(register_org(args.db, args.name))
        except ValueError as exc:
            parser.error(str(exc))
    elif args.cmd=="create-key":
        key_id,key=create_key(args.db,args.label,not args.deny_model)
        print(f"Key ID: {key_id}\nBearer key (shown once): {key}")
    elif args.cmd=="revoke-key":
        init_db(args.db)
        print("Revoked" if revoke_key(args.db,args.key_id) else "Key not found")
    elif args.cmd in {"catalog","ingest","grant-source","revoke-source","sources","discover-file","history","set-context-limit"}:
        init_db(args.db)
        with connect(args.db) as db:
            if args.cmd=="catalog":print(knowledge.catalog_snapshot(db,args.name,args.sqlite_path))
            elif args.cmd=="discover-file":print(knowledge.discover_file(db,args.name,args.file))
            elif args.cmd=="history":
                for row in db.execute("SELECT * FROM ingestion_history WHERE source_id=? ORDER BY version",(args.source_id,)):print(dict(row))
            elif args.cmd=="set-context-limit":
                if not 256<=args.limit<=4096:raise ValueError("Context limit must be 256–4096")
                db.execute("INSERT INTO app_limits VALUES(?,?) ON CONFLICT(key_id) DO UPDATE SET context_limit=excluded.context_limit",(args.key_id,args.limit));print("Context limit updated")
            elif args.cmd=="ingest":
                source=Path(args.file)
                if source.stat().st_size>knowledge.MAX_DOC*4:raise ValueError("File exceeds local lab limit")
                if source.suffix.lower() not in {".txt",".md"}:raise ValueError("Ingestion supports UTF-8 TXT and MD only; use discover-file for CSV")
                print(knowledge.ingest(db,args.name,source.read_text(encoding="utf-8-sig"),source.suffix.lower()[1:]))
            elif args.cmd=="grant-source":
                knowledge.grant(db,args.key_id,args.source_id);print("Source granted")
            elif args.cmd=="revoke-source":print("Source revoked" if knowledge.revoke(db,args.key_id,args.source_id) else "No grant")
            else:
                for row in db.execute("SELECT source_id,name,version,updated_at FROM sources ORDER BY name"):print(dict(row))
    elif args.cmd in {"eval-register","eval-run","eval-compare","eval-history"}:
        init_db(args.db)
        with connect(args.db) as db:
            # Serialize dataset version creation and run writing.
            db.execute("BEGIN IMMEDIATE")
            if args.cmd in {"eval-register","eval-run"}:
                with Path(args.file).open("rb") as f:raw=f.read(262145)
                if len(raw)>262144:raise ValueError("evaluation JSON exceeds 256 KiB")
                value=json.loads(raw)
                if args.cmd=="eval-register":result=regression_store.register(db,args.name,value)
                else:result=regression_store.record(db,args.name,args.version,args.label,value)
            elif args.cmd=="eval-compare":result=regression_store.compare(db,args.baseline,args.candidate)
            else:result=regression_store.history(db,args.name)
            print(json.dumps(result,indent=2,ensure_ascii=False))
    elif args.cmd=="runs":
        init_db(args.db)
        with connect(args.db) as db:
            for row in db.execute("SELECT r.run_id,k.label,r.model,r.outcome,r.input_estimate,r.output_estimate,r.timestamp FROM runs r JOIN app_keys k USING(key_id) ORDER BY timestamp DESC LIMIT 100"):
                print(dict(row))
    else:
        import uvicorn
        uvicorn.run(create_app(args.db),host="127.0.0.1",port=args.port,access_log=False)
if __name__=="__main__":
    main()
