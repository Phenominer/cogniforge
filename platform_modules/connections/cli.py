import sqlite3
import time
from fastapi import HTTPException
from pydantic import ValidationError
from . import management
from . import registry, vault, certificates, diagnostics


def setup(subs):
    registry.setup(subs)
    subs.add_parser("edit-connection").add_argument("ref")
    probe = subs.add_parser("test-connection")
    probe.add_argument("ref")
    probe.add_argument("--details", action="store_true", help="Show a filtered driver message locally. May contain server details.")


def edit(db, ref, digest):
    token = digest(vault.prompt("CogniForge bearer key").strip())
    def lookup():
        row = db.execute("""SELECT c.*, k.key_id, v.version FROM connections c
            JOIN organization o ON c.org=o.org_id JOIN connection_credentials v USING(ref)
            JOIN permissions p USING(ref) JOIN app_keys k ON k.key_id=p.actor
            WHERE c.ref=? AND k.active=1 AND k.digest=? AND p.action='manage'
            AND c.kind IN ('PostgreSQL','MySQL') AND c.agent=0""",(ref,token)).fetchone()
        if not row:
            raise ValueError("Use a protected database and a key with manage permission.")
        return row
    row = lookup()
    host, port = row["location"].rsplit(":", 1)
    host = input(f"Host [{host}]: ").strip() or host
    port = input(f"Port [{port}]: ").strip() or port
    try:
        form = management.Settings(ref=ref,kind=row["kind"],host=host,port=port,
            database=input("Database name: "),username=input("Read-only username: "),
            secret=vault.prompt("Database password"))
        destination, secret = management.validate(form)
    except (ValidationError, HTTPException):
        raise ValueError("Invalid database settings. Check host, port and credentials.") from None
    changed = destination != row["location"]
    print(f"{ref}: {row['location']} -> {destination}")
    if changed:
        print("Existing grants remain. Current catalog, CA and tests reset. Dependent plans pause.")
    if input("Type SAVE to confirm: ") != "SAVE":
        raise ValueError("Cancelled. Nothing saved.")
    db.execute("BEGIN IMMEDIATE")
    current = lookup()
    if current["version"] != row["version"] or current["location"] != row["location"] or current["state"] != row["state"]:
        raise ValueError("Connection changed. Retry.")
    if changed:
        if not db.execute("SELECT 1 FROM permissions WHERE ref=? AND actor=? AND action='manage-host'",
                          (ref,row["key_id"])).fetchone():
            raise ValueError("Changing the host or port requires manage-host permission.")
        management.change_destination(db,current,row["key_id"],destination)
    version = current["version"] + 1
    sealed = vault.protect(lookup(),version,secret)
    db.execute("UPDATE connection_credentials SET version=?,sealed=? WHERE ref=?", (version,sealed,ref))
    management.audit(db,ref,row["key_id"],"Credentials updated")


def handle(args, parser, init_db, connect, digest):
    if args.cmd == "edit-connection":
        init_db(args.db)
        try:
            with connect(args.db) as db:
                edit(db,args.ref,digest)
        except (ValueError, EOFError) as exc:
            parser.error(str(exc))
        print("Saved locally. No external connection was made.")
        return True
    if args.cmd == "test-connection":
        init_db(args.db)
        token_hash = digest(vault.prompt("CogniForge bearer key").strip())
        with connect(args.db) as db:
            row = db.execute("""SELECT c.*, k.key_id FROM connections c
                JOIN organization o ON c.org=o.org_id JOIN permissions p ON p.ref=c.ref
                JOIN app_keys k ON k.key_id=p.actor WHERE c.ref=? AND k.active=1
                AND k.digest=? AND p.action='discover'""", (args.ref, token_hash)).fetchone()
            if not row:
                parser.error("A valid key with discover permission is required.")
            saved = vault.credential(db, args.ref)
            if row["kind"] != "PostgreSQL" or row["agent"] or not saved:
                parser.error("Select a protected direct PostgreSQL source.")
            ca = certificates.current(db, args.ref)
        print("Testing PostgreSQL login with verify-full and", "custom CA" if ca else "system roots")
        start = time.monotonic()
        failure = None
        try:
            vault.discover(row, saved, ca, test_only=True, local_details=args.details)
        except Exception as exc:
            failure = diagnostics.report(row, "test", exc)
            reason, hint = failure["reason"], failure["hint"]
            event = "Connection test failed: " + reason
            print(event, hint)
            driver = getattr(exc, "pgconn", None)
            if driver is not None:
                print("TLS active at failure:", getattr(driver, "ssl_in_use", "unknown"),
                      "Driver used password:", getattr(driver, "used_password", "unknown"))
        else:
            event = "PostgreSQL login succeeded. No metadata query executed."
            print(event)
        with connect(args.db) as db:
            db.execute("BEGIN IMMEDIATE")
            if saved == vault.credential(db, args.ref) and ca == certificates.current(db, args.ref):
                management.record(db, args.ref, row["key_id"], start, failure)
        if event.startswith("Connection test failed"):
            raise SystemExit(1)
    elif args.cmd in {"add-connection","set-ca","data-access","bind-plan",*vault.COMMANDS}:
        init_db(args.db)
        try:
            with connect(args.db) as db:
                registry.configure(db, args)
            if args.cmd in vault.COMMANDS:
                print("Saved locally. No external connection was made.")
        except (ValueError, OSError, sqlite3.IntegrityError) as exc:
            parser.error(str(exc))
    else:
        return False
    return True
