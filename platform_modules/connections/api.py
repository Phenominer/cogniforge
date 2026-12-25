import json
import time
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from urllib.parse import urlsplit
from . import vault, diagnostics, certificates

from . import management, policy, models


def protection(row, saved):
    if row["agent"]:
        return "Private agent", ""
    if row["kind"] in ("CSV", "SQLite"):
        return "Local file", ""
    api = row["kind"] in ("AI", "OpenAPI")
    destination = urlsplit(row["location"]).hostname if api else ""
    if saved:
        status = "Windows DPAPI" if saved["sealed"] is not None else "Disabled"
        return status, destination if api else row["location"]
    return ("No token" if api and not row["token_env"] else "Environment"), destination

class CertificateRequest(BaseModel):
    replace_pending: str = ""
    model_config = ConfigDict(extra="forbid")
    ref: str
    pem: str = Field(default="", max_length=certificates.LIMIT)
    previous: str = ""
    fingerprint: str = ""


def install(app, path, connect, identify):
    def actor(request):
        key = identify(request)
        if not key:
            raise HTTPException(401, "Enter a valid organization key.")
        return key["key_id"]

    def allowed(db, user, ref, right):
        row = db.execute("SELECT c.* FROM connections c JOIN organization o ON o.org_id=c.org WHERE c.ref=?", (ref,)).fetchone()
        if not row or right not in policy.rights(db,user,row):
            raise HTTPException(403, "Access denied.")
        return row

    @app.get("/api/data")
    def inventory(request: Request):
        user = actor(request)
        with connect(path) as db:
            sources = []
            for row in db.execute("SELECT c.* FROM connections c JOIN organization o ON c.org=o.org_id ORDER BY ref"):
                ref = row["ref"]
                rights = sorted(policy.rights(db,user,row))
                if "view" not in rights:
                    continue
                credential = vault.credential(db, ref)
                security, destination = protection(row, credential)
                ca = certificates.current(db, ref)
                trust = None
                if credential and row["kind"] == "PostgreSQL":
                    trust = {k:ca[k] for k in ("subject","expires","fingerprint")} if ca else {}
                    pending = db.execute("SELECT fingerprint,actor FROM pending_ca WHERE ref=?", (ref,)).fetchone()
                    if pending:
                        trust["pending"] = pending["fingerprint"]
                        trust["own_upload"] = pending["actor"] == user
                events = [dict(r) for r in db.execute(
                    "SELECT at,event FROM discovery_events WHERE ref=? ORDER BY rowid DESC LIMIT 20", (ref,))]
                plans = [dict(r) for r in db.execute("SELECT plan,paused FROM dependent_plans WHERE ref=?", (ref,))]
                issue = db.execute("SELECT diagnosis FROM discovery_issues WHERE ref=?", (ref,)).fetchone()
                state = json.loads(row["state"] or "{}")
                if row["kind"]=="AI":
                    state = models.summary(db,row,state,credential)
                sources.append(dict(ref=ref, kind=row["kind"], agent=bool(row["agent"]), rights=rights,
                                    test=management.last_test(db, ref),
                                    version=credential["version"] if credential else None,
                                    endpoint=row["location"] if credential and "manage" in rights else None,
                                    issue=json.loads(issue[0]) if issue else None,
                                    protection=security, destination=destination, trust=trust,
                                    events=events, plans=plans, **state))
        return JSONResponse(sources, headers={"Cache-Control":"no-store"})

    @app.post("/api/data/ca/{operation}")
    def certificate(operation: str, body: CertificateRequest, request: Request):
        user = actor(request)
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = allowed(db, user, body.ref, "view" if operation in ("preview","submit") else "manage-ca")
            try:
                certificates.check_target(db, row)
                if operation == "preview":
                    return certificates.parse(body.pem)[1]
                if operation == "submit":
                    allowed(db, user, body.ref, "discover")
                    pem, info = certificates.parse(body.pem)
                    current = certificates.current(db, body.ref)
                    if body.previous != (current["fingerprint"] if current else "") or info["fingerprint"] != body.fingerprint:
                        raise ValueError("Refresh and review the certificate again.")
                    if body.replace_pending:
                        changed = db.execute("DELETE FROM pending_ca WHERE ref=? AND actor=? AND fingerprint=?",
                                             (body.ref,user,body.replace_pending))
                        if not changed.rowcount:
                            raise ValueError("Upload unavailable or changed. Refresh and review again.")
                    elif db.execute("SELECT 1 FROM pending_ca WHERE ref=?", (body.ref,)).fetchone():
                        raise ValueError("A certificate is already awaiting review.")
                    db.execute("INSERT INTO pending_ca VALUES(?,?,?,?,?)",
                               (body.ref, pem, user, body.fingerprint, body.previous))
                    action = "Pending certificate replaced" if body.replace_pending else "Certificate uploaded for approval"
                    event = action + " · SHA-256 " + body.fingerprint
                    db.execute("INSERT INTO discovery_events VALUES(?,?,?,?,?)",
                               (body.ref,user,int(time.time()),event,"{}"))
                    return {"event":event}
                if operation in ("inspect","approve","reject"):
                    pending = db.execute("SELECT * FROM pending_ca WHERE ref=?", (body.ref,)).fetchone()
                    if not pending or pending["fingerprint"] != body.fingerprint:
                        raise ValueError("Upload changed. Refresh and review again.")
                    if operation == "reject":
                        db.execute("DELETE FROM pending_ca WHERE ref=?", (body.ref,))
                        event = "Certificate rejected · SHA-256 " + body.fingerprint
                        db.execute("INSERT INTO discovery_events VALUES(?,?,?,?,?)",
                                   (body.ref,user,int(time.time()),event,"{}"))
                        return {"event":event}
                    if operation == "inspect":
                        return certificates.parse(pending["pem"])[1]
                    return {"event":certificates.save(db,row,user,pending["pem"],pending["previous"])}
                if operation == "save":
                    if certificates.parse(body.pem)[1]["fingerprint"] != body.fingerprint:
                        raise ValueError("Review the selected certificate before saving.")
                elif operation != "reset":
                    raise HTTPException(404)
                event = certificates.save(db, row, user, body.pem if operation == "save" else None, body.previous)
                return {"event":event}
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None

    management.install(app, path, connect, actor, allowed)
    return actor, allowed
