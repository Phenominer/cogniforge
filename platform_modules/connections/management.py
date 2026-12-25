"""Permission-gated connection forms and explicit reachability tests."""
import json
import re
import time
from typing import Literal

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from . import certificates, connectors, diagnostics, vault
from . import policy
from ..identity import store as identities


class Reference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: str = Field(min_length=1, max_length=64)


class Settings(Reference):
    kind: Literal["PostgreSQL", "MySQL", "AI", "OpenAPI"]
    host: str = Field(default="", max_length=253)
    port: int = Field(default=5432, ge=1, le=65535)
    url: str = Field(default="", max_length=2048)
    database: str = Field(default="", max_length=256)
    username: str = Field(default="", max_length=256)
    secret: SecretStr = Field(max_length=8192)
    version: int = 0
    confirm_destination: str = ""


def creator(db, user):
    if "create" in policy.global_rights(db,user):
        return db.execute("SELECT org_id FROM organization").fetchone()
    return db.execute("""SELECT o.org_id FROM connection_creators c
        JOIN organization o ON c.org=o.org_id JOIN app_keys k ON k.key_id=c.actor
        WHERE k.active=1 AND c.actor=?""", (user,)).fetchone()


def validate(body):
    if not re.fullmatch(r"[\w .-]+", body.ref) or not body.ref.strip():
        raise HTTPException(400, "Use letters, digits, spaces, periods, underscores or hyphens.")
    secret = body.secret.get_secret_value()
    if not secret or any(c in secret for c in "\r\n\0"):
        raise HTTPException(400, "Enter a valid credential.")
    if body.kind in ("AI", "OpenAPI"):
        try:
            return connectors.target(body.kind, body.url), secret
        except Exception:
            raise HTTPException(400, "Use a fixed HTTPS URL without credentials, query or fragment.") from None
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", body.host):
        raise HTTPException(400, "Enter the host without a port or URL prefix.")
    if not body.database.strip() or not body.username.strip():
        raise HTTPException(400, "Enter a database and read-only username.")
    return f"{body.host}:{body.port}", json.dumps(dict(
        database=body.database.strip(), user=body.username.strip(), password=secret))


def last_test(db, ref):
    result = db.execute("SELECT * FROM connection_tests WHERE ref=?", (ref,)).fetchone()
    if result:
        return dict(checked=result["checked"], elapsed=result["elapsed"],
                    failure=json.loads(result["failure"]) if result["failure"] else None)


def audit(db, ref, user, event):
    db.execute("INSERT INTO discovery_events VALUES(?,?,?,?,?)",
               (ref, user, int(time.time()), event, "{}"))


def record(db, ref, user, start, failure=None):
    elapsed = round((time.monotonic() - start) * 1000)
    db.execute("INSERT OR REPLACE INTO connection_tests VALUES(?,?,?,?)",
               (ref, int(time.time()), elapsed, json.dumps(failure) if failure else None))
    event = "Connection test passed" if not failure else (
        f"Connection test failed [{failure['incident']}] · {failure['reason']}")
    audit(db, ref, user, event)
    return last_test(db, ref)


def change_destination(db, row, user, destination):
    old = json.loads(row["state"] or "{}")
    reset = dict(revision=old.get("revision",0)+1, fields={}, breaking=True,
                 drift=["Database endpoint changed. Rediscover and review before resuming plans."])
    db.execute("UPDATE connections SET location=?,state=? WHERE ref=?",
               (destination,json.dumps(reset),row["ref"]))
    db.execute("UPDATE dependent_plans SET paused=1 WHERE ref=?", (row["ref"],))
    db.execute("DELETE FROM pending_ca WHERE ref=?", (row["ref"],))
    db.execute("DELETE FROM postgres_ca WHERE ref=?", (row["ref"],))
    db.execute("DELETE FROM discovery_issues WHERE ref=?", (row["ref"],))
    audit(db,row["ref"],user,f"Endpoint changed from {row['location']} to {destination}")


def install(app, path, connect, actor, allowed):
    @app.get("/api/data/account")
    def account(request: Request):
        user = actor(request)
        with connect(path) as db:
            label = db.execute("SELECT label FROM app_keys WHERE key_id=?", (user,)).fetchone()[0]
            member = db.execute("SELECT owner FROM members WHERE id=?",(user,)).fetchone()
            return JSONResponse({"label":label, "create":bool(creator(db,user)), "owner":bool(member and member[0]),
                                 "administrator":identities.administrator(db,user)},
                                headers={"Cache-Control":"no-store"})

    @app.post("/api/data/connections/save")
    def save(body: Settings, request: Request):
        user = actor(request)
        destination, secret = validate(body)
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            if body.version:
                row = allowed(db, user, body.ref, "manage")
                saved = vault.credential(db, body.ref)
                if not saved or saved["version"] != body.version or row["kind"] != body.kind:
                    raise HTTPException(409, "Settings changed. Refresh and try again.")
                if destination != row["location"]:
                    if body.kind not in ("PostgreSQL","MySQL") or body.confirm_destination != destination:
                        raise HTTPException(400, "Review and confirm the new database destination.")
                    allowed(db, user, body.ref, "manage-host")
                    change_destination(db, row, user, destination)
                    row = allowed(db, user, body.ref, "manage")
            else:
                org = creator(db, user)
                if not org:
                    raise HTTPException(403, "Connection creation permission required.")
                if db.execute("SELECT 1 FROM connections WHERE ref=?", (body.ref,)).fetchone():
                    raise HTTPException(409, "Choose another connection name.")
                db.execute("INSERT INTO connections VALUES(?,?,?,?,NULL,0,NULL)",
                           (body.ref, org[0], body.kind, destination))
                rights = ["view","discover","manage"]
                if body.kind == "PostgreSQL":
                    rights.append("manage-ca")
                if db.execute("SELECT 1 FROM members WHERE id=?", (user,)).fetchone():
                    if not identities.administrator(db,user):
                        import uuid
                        role = uuid.uuid4().hex
                        db.execute("INSERT INTO team_roles VALUES(?,?)",(role,f"Creator · {body.ref} · {role[:8]}"))
                        db.execute("INSERT INTO assignments VALUES(?,?)",(user,role))
                        db.executemany("INSERT INTO team_grants VALUES(?,?,?)",
                                       [(role,body.ref,right) for right in rights])
                else:
                    db.executemany("INSERT INTO permissions VALUES(?,?,?)",
                                   [(body.ref,user,right) for right in rights])
                row = allowed(db, user, body.ref, "manage")
            try:
                sealed = vault.protect(row, body.version + 1, secret)
            except ValueError as exc:
                raise HTTPException(503, str(exc)) from None
            db.execute("""INSERT INTO connection_credentials VALUES(?,?,?)
                ON CONFLICT(ref) DO UPDATE SET version=excluded.version,sealed=excluded.sealed""",
                       (body.ref, body.version+1, sealed))
            audit(db, body.ref, user, "Credentials updated" if body.version else "Connection created")
        return {"ref":body.ref}

    @app.post("/api/data/connections/test")
    def test(body: Reference, request: Request):
        user = actor(request)
        with connect(path) as db:
            row = allowed(db, user, body.ref, "discover")
            allowed(db, user, body.ref, "view")
            saved = vault.credential(db, body.ref)
            ca = certificates.current(db, body.ref)
            if row["agent"] or (saved and not saved["sealed"]):
                raise HTTPException(409, "This connection cannot be tested from the gateway.")
        start = time.monotonic()
        failure = None
        try:
            vault.discover(row, saved, ca, test_only=True)
        except Exception as exc:
            failure = diagnostics.report(row, "test", exc)
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            allowed(db, user, body.ref, "view")
            allowed(db, user, body.ref, "discover")
            if saved != vault.credential(db, body.ref) or ca != certificates.current(db, body.ref):
                raise HTTPException(409, "Settings changed during testing. Test again.")
            return record(db, body.ref, user, start, failure)
