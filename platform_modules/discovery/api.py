import json
import time
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..connections import vault, diagnostics, certificates, models

from .schema import compare, LABELS


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: str
    kind: str = ""
    revision: int = 0
    field: str = ""
    label: str = ""
    meaning: str = Field(default="", max_length=120)
    rows: list[tuple[str, str, str]] | None = None


def install(app, path, connect, actor, allowed):
    @app.post("/api/data/{action}")
    def execute(action: str, body: Action, request: Request):
        user = actor(request)
        right = {"discover":"discover", "publish":"publish", "approve":"review", "resolve":"review"}.get(action)
        if not right:
            raise HTTPException(404)
        ref = body.ref
        failure = False
        if action == "discover":
            with connect(path) as db:
                row = allowed(db, user, ref, right)
                if row["agent"]:
                    raise HTTPException(409, "Run discovery on the private agent.")
                saved = vault.credential(db, ref)
                ca = certificates.current(db, ref)
                if saved and saved["sealed"] is None:
                    raise HTTPException(403, "Credential disabled by operator.")
                if json.loads(row["state"] or "{}").get("revision", 0) != body.revision:
                    raise HTTPException(409, "Refresh before running discovery.")
            try:
                rows = vault.discover(row, saved, ca)
            except Exception as exc:
                failure = diagnostics.report(row, "read", exc)
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            current = allowed(db, user, ref, right)
            provider = current["kind"] == "AI"
            if provider and action in ("approve","resolve"):
                raise HTTPException(400,"Use Models to manage provider inventories.")
            if action == "discover" and (vault.credential(db, ref) != saved or certificates.current(db, ref) != ca):
                raise HTTPException(409, "Credential changed. Results discarded.")
            state = json.loads(current["state"] or "{}")
            if state.get("revision", 0) != body.revision and action != "publish":
                raise HTTPException(409, "Catalog changed. Refresh and retry.")
            if action in ("discover", "publish"):
                if action == "publish":
                    if not current["agent"] or body.kind != current["kind"] or body.rows is None:
                        raise HTTPException(403)
                    rows = body.rows or []
                try:
                    if not failure:
                        state = models.snapshot(rows,state) if provider else compare(rows,state)
                except ValueError as exc:
                    failure = diagnostics.report(current, "schema", exc)
                if not failure and (state.get("breaking") or state.get("removed")):
                    db.execute("UPDATE dependent_plans SET paused=1 WHERE ref=?", (ref,))
                if failure:
                    db.execute("INSERT OR REPLACE INTO discovery_issues VALUES(?,?)", (ref,json.dumps(failure)))
                    event = f"Discovery failed [{failure['incident']}] · {failure['reason']}"
                else:
                    db.execute("DELETE FROM discovery_issues WHERE ref=?", (ref,))
                    event = f"Discovered revision {state['revision']}"
                    if provider:
                        event = f"Inventory refreshed · {len(state['models'])} models"
            elif action == "approve":
                field = state.get("fields", {}).get(body.field)
                if not field or body.label not in LABELS:
                    raise HTTPException(400, "Choose a field and classification.")
                field.update(label=body.label, meaning=body.meaning.strip())
                event = f"Approved {field['group']}.{field['name']} · {body.label}"
            else:
                if not state.get("seen"):
                    raise HTTPException(409, "Discover the new endpoint before resolving drift.")
                if not state.get("drift") or any(not f["label"] for f in state["fields"].values()):
                    raise HTTPException(409, "Review classifications before resolving drift.")
                state.update(drift=[], breaking=False)
                db.execute("UPDATE dependent_plans SET paused=0 WHERE ref=?", (ref,))
                event = "Resolved drift and cleared plan holds"
            snapshot = json.dumps(state)
            if not failure:
                db.execute("UPDATE connections SET state=? WHERE ref=?", (snapshot, ref))
            db.execute("INSERT INTO discovery_events VALUES(?,?,?,?,?)",
                       (ref, user, int(time.time()), event, snapshot))
        if failure:
            raise HTTPException(422, f"Discovery failed [{failure['incident']}]. {failure['hint']}")
        return {"event": event}
