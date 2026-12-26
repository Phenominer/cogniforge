"""Resolve active role grants together with explicit legacy key grants."""
from ..identity import store

GLOBAL = ("create",)


def actions(kind, agent):
    rights = ["view"] if kind == "AI" else ["view","review"]
    if kind in ("PostgreSQL","MySQL") and not agent:
        rights.append("query-data")
    if not agent:
        rights.append("discover")
        if kind in ("PostgreSQL","MySQL","AI","OpenAPI"):
            rights.append("manage")
        if kind in ("PostgreSQL","MySQL"):
            rights.append("manage-host")
        if kind == "PostgreSQL":
            rights.append("manage-ca")
    if kind == "AI":
        rights.extend(("inference","configure-model"))
    else:
        rights.extend(("curate","publish-knowledge","authorize-export","export-metadata"))
    return rights


def global_rights(db,user):
    return store.grants(db,user,"",GLOBAL)


def rights(db,user,row):
    ref = row["ref"]
    direct = {r[0] for r in db.execute("""SELECT p.action FROM permissions p JOIN app_keys k ON p.actor=k.key_id
        WHERE k.active AND p.actor=? AND p.ref=?""",(user,ref))}
    return direct | store.grants(db,user,ref,actions(row["kind"],row["agent"]))
