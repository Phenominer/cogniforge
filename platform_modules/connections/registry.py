import json
import re
from . import connectors, vault, certificates

RIGHTS = ("view", "discover", "review", "publish", "manage-ca", "manage", "manage-host",
          "curate", "publish-knowledge", "query-data")


def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS connections(
      ref TEXT PRIMARY KEY, org TEXT REFERENCES organization(org_id), kind TEXT,
      location TEXT, token_env TEXT, agent INTEGER, state TEXT);
    CREATE TABLE IF NOT EXISTS connection_credentials(
      ref TEXT PRIMARY KEY REFERENCES connections, version INTEGER NOT NULL, sealed BLOB);
    CREATE TABLE IF NOT EXISTS postgres_ca(
      ref TEXT PRIMARY KEY REFERENCES connections, pem TEXT NOT NULL, subject TEXT NOT NULL,
      expires TEXT NOT NULL, fingerprint TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS discovery_issues(
      ref TEXT PRIMARY KEY REFERENCES connections, diagnosis TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS pending_ca(
      ref TEXT PRIMARY KEY REFERENCES connections, pem TEXT NOT NULL, actor TEXT NOT NULL,
      fingerprint TEXT NOT NULL, previous TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS permissions(
      ref TEXT REFERENCES connections, actor TEXT REFERENCES app_keys, action TEXT,
      PRIMARY KEY(ref,actor,action));
    CREATE TABLE IF NOT EXISTS discovery_events(
      ref TEXT REFERENCES connections, actor TEXT, at INTEGER, event TEXT, snapshot TEXT);
    CREATE TABLE IF NOT EXISTS dependent_plans(
      ref TEXT REFERENCES connections, plan TEXT, paused INTEGER DEFAULT 0, PRIMARY KEY(ref,plan));
    CREATE TABLE IF NOT EXISTS connection_creators(
      actor TEXT PRIMARY KEY REFERENCES app_keys, org TEXT REFERENCES organization(org_id));
    CREATE TABLE IF NOT EXISTS connection_tests(
      ref TEXT PRIMARY KEY REFERENCES connections, checked INTEGER NOT NULL,
      elapsed INTEGER NOT NULL, failure TEXT);
    CREATE TRIGGER IF NOT EXISTS invalidate_login AFTER UPDATE ON connection_credentials
      BEGIN DELETE FROM connection_tests WHERE ref=NEW.ref; END;
    CREATE TRIGGER IF NOT EXISTS invalidate_ca AFTER INSERT ON postgres_ca
      BEGIN DELETE FROM connection_tests WHERE ref=NEW.ref; END;
    CREATE TRIGGER IF NOT EXISTS invalidate_ca_reset AFTER DELETE ON postgres_ca
      BEGIN DELETE FROM connection_tests WHERE ref=OLD.ref; END;
    """)


def setup(subs):
    ca = subs.add_parser("set-ca")
    ca.add_argument("ref")
    ca.add_argument("file")
    vault.setup(subs)
    source = subs.add_parser("add-connection")
    source.add_argument("ref")
    source.add_argument("kind", choices=connectors.KINDS)
    source.add_argument("location", help="File, HTTPS endpoint, DB config variable, or @agent")
    source.add_argument("--token-env")
    access = subs.add_parser("data-access")
    access.add_argument("ref")
    access.add_argument("key_id")
    access.add_argument("rights", nargs="*", help="Replace grants with view, discover, review, manage-ca, manage or publish")
    plan = subs.add_parser("bind-plan")
    plan.add_argument("ref")
    plan.add_argument("plan")


def configure(db, args):
    org = db.execute("SELECT org_id FROM organization").fetchone()
    if not org:
        raise ValueError("Register an organization first")
    if args.cmd == "set-ca":
        return certificates.configure(db, args)
    if args.cmd in vault.COMMANDS:
        return vault.configure(db, args, org[0])
    if args.cmd == "add-connection":
        if not re.fullmatch(r"[\w .-]{1,64}", args.ref) or not args.ref.strip():
            raise ValueError("Invalid reference")
        agent = args.location == "@agent"
        if args.token_env and (agent or args.kind not in ("AI", "OpenAPI") or not args.token_env.isidentifier()):
            raise ValueError("Expected a token variable name for a direct HTTPS connection.")
        location = None if agent else connectors.target(args.kind, args.location)
        db.execute("INSERT INTO connections VALUES(?,?,?,?,?,?,NULL)",
                   (args.ref, org[0], args.kind, location, args.token_env, agent))
        return
    row = db.execute("SELECT * FROM connections WHERE ref=? AND org=?", (args.ref, org[0])).fetchone()
    if not row:
        raise ValueError("Unknown reference")
    if args.cmd == "bind-plan":
        state = json.loads(row["state"] or "{}")
        db.execute("INSERT INTO dependent_plans VALUES(?,?,?)",
                   (args.ref, args.plan, bool(state.get("breaking"))))
        return
    if not set(args.rights) <= set(RIGHTS) or ("publish" in args.rights and not row["agent"]):
        raise ValueError("Invalid permissions")
    db.execute("DELETE FROM permissions WHERE ref=? AND actor=?", (args.ref, args.key_id))
    db.executemany("INSERT INTO permissions VALUES(?,?,?)",
                   [(args.ref, args.key_id, right) for right in set(args.rights)])
