"""A fixed, explicitly approved inference request with no catalog or business context."""
import json
import time
import httpx
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, StrictBool
from ..connections import vault, management


class Check(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: str
    model: str
    version: int
    credential: int
    revision: int
    confirm: StrictBool


def install(app,path,connect,actor,allowed,adapters,model_names):
    def verify(db,user,check):
        row = allowed(db,user,check.ref,"view")
        allowed(db,user,check.ref,"inference")
        profile = db.execute("SELECT * FROM model_profiles WHERE ref=?",(check.ref,)).fetchone()
        saved = vault.credential(db,check.ref)
        if (not profile or not saved or not saved["sealed"] or profile["model"]!=check.model
                or check.model not in model_names(row) or check.version!=profile["version"]
                or check.credential!=saved["version"] or check.revision!=json.loads(row["state"]).get("revision",0)):
            raise HTTPException(409,"Model or credential changed. Refresh and review the active profile.")
        return row,saved,profile

    @app.post("/api/knowledge/check")
    def run(check: Check, request: Request):
        user = actor(request)
        if not check.confirm:
            raise HTTPException(400,"Confirm the provider request first.")
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            row,saved,profile = verify(db,user,check)
            adapter = adapters[profile["adapter"]]
            management.audit(db,check.ref,user,"Started inference test · "+check.model)
        start = time.monotonic()
        result = {"ok":False}
        try:
            text,usage = adapter.generate(adapter.endpoint(row["location"]),vault.unlock(row,saved),
                {"model":check.model,"messages":[{"role":"user","content":"Reply with OK."}],
                 "max_completion_tokens":32})
            if isinstance(text,str) and text.strip():
                result["ok"] = True
                if isinstance(usage,dict) and type(usage.get("total_tokens")) is int:
                    result["tokens"] = usage["total_tokens"]
            else:
                result["hint"] = "No text returned. Choose a chat model that supports a short response."
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            result["hint"] = {401:"Check the provider token.",403:"Check provider permissions.",
                              429:"Provider limit reached. Check usage or retry later.",
                              400:"Check model compatibility with chat completions.",
                              404:"Refresh the inventory and check the chat endpoint."}.get(code,"Provider returned HTTP %d."%code)
        except Exception:
            result["hint"] = "Check the connection, credential and chat response format."
        result.update(at=int(time.time()),elapsed=round((time.monotonic()-start)*1000))
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            verify(db,user,check)
            db.execute("INSERT OR REPLACE INTO inference_checks VALUES(?,?,?,?,?)",
                       (check.ref,check.version,check.credential,check.revision,json.dumps(result)))
            management.audit(db,check.ref,user,"Inference test "+("passed" if result["ok"] else "failed")+" · "+check.model)
        return result
