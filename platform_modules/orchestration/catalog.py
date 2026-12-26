"""Private graph catalog. Call inside a transaction after resolving source access."""
import hashlib
import json


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS graph_publications(
        sequence INTEGER PRIMARY KEY, org TEXT, ref TEXT, build TEXT UNIQUE,
        version INTEGER, identities TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS graph_scope ON graph_publications(org,ref,sequence)")
    # Creation order cannot disambiguate multiple legacy publications.
    for item in db.execute("""SELECT b.*, (SELECT count(*) FROM entity_edits WHERE build=b.id) AS version
                              FROM entity_builds b WHERE status='published'
                              AND NOT EXISTS (SELECT 1 FROM graph_publications p WHERE p.ref=b.ref)
                              GROUP BY ref HAVING count(*)=1""").fetchall():
        source = db.execute("SELECT * FROM connections WHERE ref=?", (item["ref"],)).fetchone()
        if source:
            record(db, source, item, item["version"])


def latest(db, source):
    return db.execute("""SELECT * FROM graph_publications WHERE org=? AND ref=?
                         ORDER BY sequence DESC LIMIT 1""", (source["org"], source["ref"])).fetchone()


def record(db, source, item, version):
    previous = latest(db, source)
    old = json.loads(previous["identities"]) if previous else []
    owners = {key: entity["id"] for entity in old for key in entity["keys"]}
    selected = json.loads(item["selected"])
    identities = []
    children = {}
    for i, entity in enumerate(json.loads(item["result"])["entities"]):
        keys = [selected[j] for j in entity["fields"]]
        parents = sorted({owners[k] for k in keys if k in owners})
        for parent in parents:
            children[parent] = children.get(parent, 0) + 1
        identities.append(dict(keys=keys, parents=parents,
                               id=digest([source["org"], source["ref"], item["id"], i])))
    for entity in identities:
        parents = entity["parents"]
        if len(parents) == 1 and children[parents[0]] == 1:
            entity["id"] = parents[0]
    db.execute("""INSERT INTO graph_publications(org,ref,build,version,identities)
                  VALUES(?,?,?,?,?)""", (source["org"], source["ref"], item["id"],
                                         version, json.dumps(identities)))


def documents(db, org, ref, *, count_tokens, limit, reviewed=(), group_limit=None):
    """Only text is embeddable. reviewed contains curator-approved digest([build,text])."""
    source = db.execute("SELECT * FROM connections WHERE org=? AND ref=?", (org, ref)).fetchone()
    if not source or source["kind"] not in ("PostgreSQL", "MySQL"):
        return []
    publication = latest(db, source)
    if not publication:
        return []
    build = publication["build"]
    item = db.execute("SELECT * FROM entity_builds WHERE ref=? AND id=? AND status='published'",
                      (ref, build)).fetchone()
    state = json.loads(source["state"] or "{}")
    if not item or not state.get("seen") or state.get("revision") != item["revision"]:
        return []
    fields = json.loads(item["fields"])
    for key, snapshot in zip(json.loads(item["selected"]), fields, strict=True):
        current = state.get("fields", {}).get(key, {})
        if any(current.get(k) != snapshot[k] for k in ("group", "name", "meaning", "label")):
            return []
    entities = json.loads(item["result"])["entities"]
    identities = json.loads(publication["identities"])
    eligible = {i for i, f in enumerate(fields) if f["label"] in ("Public", "Internal")}
    complete = {e["name"]: identity["id"] for e, identity in zip(entities, identities, strict=True)
                if eligible.issuperset(e["fields"])}

    def approved(text):
        return text if text and digest([build, text]) in reviewed else ""

    output = []
    for entity, identity in zip(entities, identities, strict=True):
        name = entity["name"]
        members = [(key, fields[i]) for key, i in zip(identity["keys"], entity["fields"], strict=True)
                   if i in eligible]
        if not members:
            continue
        base = dict(org=org, source=ref, publication=build, version=publication["version"],
                    revision=item["revision"], entity=identity["id"], parents=identity["parents"])

        def emit(kind, text, refs=(), targets=()):
            if count_tokens(text) > limit:
                raise ValueError("Catalog entry exceeds model budget")
            output.append(dict(base, kind=kind, text=text, fields=list(refs), targets=list(targets),
                               digest=digest(text), id=digest([identity["id"], kind, refs, targets, text])))

        meaning = approved(entity["meaning"]) if name in complete else ""
        emit("entity", name + (" — " + meaning if meaning else ""))
        for link in entity.get("links", []):
            target = link["target"]
            relation = approved(link["relation"])
            if name in complete and target in complete and relation:
                emit("link", f"{name} {relation} {target}", targets=[complete[target]])
        text, refs = name, []
        for key, f in members:
            meaning = approved(f["meaning"])
            line = f"\n{f['group']}.{f['name']}" + (" — " + meaning if meaning else "")
            if refs and count_tokens(text + line) > (group_limit or limit):
                emit("fields", text, refs)
                text, refs = name, []
            text += line
            refs.append(dict(key=key, label=f["label"]))
        emit("fields", text, refs)
    return output
