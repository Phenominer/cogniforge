"""Live database chat, independent of the optional single-source vector pilot."""

import hashlib
import json
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..connections import vault, certificates
from ..identity.store import audit
from ..orchestration import catalog, graph_index, retrieval
from ..orchestration.api import fields_for
from . import postgres as pg, mysql, provider, workflow
from .context import Contexts

DRIVERS = {"PostgreSQL": pg, "MySQL": mysql}


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    ref: str
    question: str = Field(min_length=1, max_length=400)
    context: str = Field(default="", max_length=80)
    provider: str = Field(default="", max_length=128)
    approval: str = Field(default="", max_length=80)


def install(app, worker, actor, allowed):
    contexts = Contexts()

    @app.post("/api/intelligence/ask")
    def ask(body: Question, request: Request):
        user = actor(request)
        session = hashlib.sha256(request.headers.get("authorization", "").encode()).digest()

        def access(db):
            row = allowed(db, user, body.ref, "view")
            allowed(db, user, body.ref, "query-data")
            if row["agent"] or row["kind"] not in DRIVERS:
                raise HTTPException(400, "Unsupported live analytics connection.")
            saved = vault.credential(db, body.ref)
            if saved and saved["sealed"] is None:
                raise HTTPException(403, "Connection disabled.")
            pub = catalog.latest(db, row)
            if not pub:
                raise HTTPException(409, "Publish a current graph before asking live questions.")
            build = db.execute(
                "SELECT * FROM entity_builds WHERE id=? AND ref=? AND status='published'",
                (pub["build"], body.ref),
            ).fetchone()
            if not build:
                raise HTTPException(409, "Publication is no longer available.")
            keys = json.loads(build["selected"])
            current, revision = fields_for(row, keys)
            if revision != build["revision"] or current != json.loads(build["fields"]):
                raise HTTPException(409, "Discovery changed. Publish an updated graph.")
            ca = certificates.current(db, body.ref)
            snapshot = (row, saved, ca)
            stamp = (
                row["org"],
                body.ref,
                user,
                session,
                pub["build"],
                catalog.digest(dict(row)),
                saved["version"] if saved else 0,
                ca["fingerprint"] if ca else "",
            )
            return snapshot, stamp, keys

        with worker.connect(worker.path) as db:
            db.execute("BEGIN")
            snapshot, scope, keys = access(db)
        source = snapshot[0]
        driver = DRIVERS[source["kind"]]
        fields = driver.eligible(json.loads(source["state"]), keys)
        previous = contexts.get(body.context, scope) if body.context else None
        remote_check = []
        index_generation = []

        def authorize():
            if actor(request) != user:
                raise HTTPException(403, "Session changed.")
            with worker.connect(worker.path) as db:
                db.execute("BEGIN")
                if access(db)[1] != scope:
                    raise HTTPException(409, "Source changed. Start a new chat.")
                if index_generation:
                    current = graph_index.job(db)
                    if not current or current["epoch"] != index_generation[0]:
                        raise HTTPException(409, "Knowledge changed. Ask again.")
                if remote_check:
                    inputs, expected = remote_check
                    if provider.prepare(db, user, body, source, *inputs, allowed, previous)[0] != expected:
                        raise HTTPException(409, "External permissions or configuration changed.")

        def retrieve(current):
            hints, definitions = [], []
            source_fields = json.loads(source["state"])["fields"]
            terms = retrieval.terms(body.question) - {"define", "definition", "meaning", "mean", "purpose"}
            with worker.lock, worker.connect(worker.path) as db:
                db.execute("BEGIN")
                idx = graph_index.job(db)
                if (
                    idx
                    and idx["enabled"]
                    and idx["epoch"] == idx["ready"]
                    and idx["org"] == scope[0]
                    and idx["ref"] == body.ref
                    and idx["model"] == worker.factory.version
                ):
                    index_generation.append(idx["epoch"])
                    mode = "hybrid" if worker.client and worker.model else "keyword"
                    try:
                        docs, _ = retrieval.retrieve(db, worker, idx, body.question, mode)
                    except ValueError:
                        docs, _ = retrieval.retrieve(db, worker, idx, body.question, "keyword")
                    for doc in docs:
                        if doc["publication"] != scope[4]:
                            continue
                        lines = doc["content"].splitlines()
                        if doc["kind"] == "entity" and " — " in lines[0]:
                            label, meaning = lines[0].split(" — ", 1)
                            if terms & retrieval.terms(label) and any(
                                pg.table(k) == label for k in current
                            ):
                                definitions.append([label, meaning])
                        for ref in doc["fields"]:
                            item = source_fields[ref["key"]]
                            name = item["group"] + "." + item["name"]
                            if name in current:
                                hints.append(item["group"])
                                if (
                                    item["meaning"]
                                    and terms & retrieval.terms(name)
                                    and name + " — " + item["meaning"] in lines
                                ):
                                    definitions.append([name, item["meaning"]])
            return list(dict.fromkeys(hints)), definitions[:10]

        def remote(current, links, hints):
            inputs = (dict(current), links, hints)
            with worker.connect(worker.path) as db:
                db.execute("BEGIN IMMEDIATE")
                if access(db)[1] != scope:
                    raise HTTPException(409, "Source changed.")
                stamp, preview, adapter, visible = provider.prepare(
                    db, user, body, source, *inputs, allowed, previous
                )
                bound = ("preview", scope, body.context, stamp)
                if not body.approval:
                    return dict(preview=preview, approval=contexts.put(bound, True, 600))
                contexts.get(body.approval, bound, consume=True)
                audit(db, user, "Authorized external query planning", body.ref)
            remote_check.extend((inputs, stamp))
            proposed = provider.generate(preview, adapter)
            driver.compile_plan(
                proposed, visible, [(a, b) for a, b in links if a in visible and b in visible]
            )
            return proposed

        try:
            result = workflow.run(
                body.question,
                driver,
                snapshot,
                fields,
                previous,
                authorize,
                retrieve,
                remote if body.provider else None,
            )
            if "plan" in result:
                result["context"] = contexts.put(scope, pg.Plan(**result["plan"]))
            else:
                result["context"] = body.context
            result.update(
                source=body.ref, publication=scope[4], revision=json.loads(source["state"])["revision"]
            )
            if "preview" not in result:
                with worker.connect(worker.path) as db:
                    audit(
                        db,
                        user,
                        "Read-only analytics" if "sql" in result else "Inspected live schema",
                        body.ref,
                    )
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        except HTTPException:
            raise
        except pg.Clarify as exc:
            authorize()
            raise HTTPException(422, str(exc)) from None
        except ValidationError:
            raise HTTPException(
                422, "Unsupported plan. Try a smaller ranking or simpler grouping."
            ) from None
        except Exception:
            raise HTTPException(
                503, "Live query unavailable. Check connectivity, schema and read permissions."
            ) from None
