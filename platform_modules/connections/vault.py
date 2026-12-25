"""Operator-only Windows credential lifecycle. No HTTP secret management."""
import getpass
import json
import re
import time
import warnings

from . import connectors, certificates

KINDS = ("PostgreSQL", "MySQL", "AI", "OpenAPI")
COMMANDS = ("secure-connect", "rotate-credential", "disable-credential")


def setup(subs):
    for name in COMMANDS:
        command = subs.add_parser(name)
        command.add_argument("ref")
        if name == "secure-connect":
            command.add_argument("kind", choices=KINDS)


def prompt(label):
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            value = getpass.getpass(label + ": ")
        except (EOFError, getpass.GetPassWarning):
            raise ValueError("Use an interactive terminal with hidden input.") from None
    if not value or len(value) > 8192 or any(c in value for c in "\r\n\0"):
        raise ValueError("Invalid credential.")
    return value


def binding(row, version):
    return json.dumps(["CogniForge/v1", row["org"], row["ref"], row["kind"],
                       row["location"], version]).encode()


def protect(row, version, secret):
    try:
        import win32crypt
        return win32crypt.CryptProtectData(secret.encode(), "CogniForge",
                                            binding(row, version), None, None, 1)
    except Exception:
        raise ValueError("Windows credential protection unavailable. Nothing saved.") from None


def unlock(row, credential):
    if credential["sealed"] is None:
        raise ValueError("Credential disabled.")
    try:
        import win32crypt
        return win32crypt.CryptUnprotectData(credential["sealed"], binding(row, credential["version"]),
                                             None, None, 1)[1].decode()
    except Exception:
        raise ValueError("Credential unavailable for this account or destination.") from None


def credential(db, ref):
    return db.execute("SELECT version,sealed FROM connection_credentials WHERE ref=?", (ref,)).fetchone()


def configure(db, args, org):
    ref = args.ref
    if not re.fullmatch(r"[\w .-]{1,64}", ref) or not ref.strip():
        raise ValueError("Invalid reference")
    new = args.cmd == "secure-connect"
    if new:
        if args.kind in ("AI", "OpenAPI"):
            location = connectors.target(args.kind, input("Fixed HTTPS metadata URL (no secrets): ").strip())
        else:
            host = input("Database DNS hostname: ").strip()
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", host):
                raise ValueError("Invalid database host.")
            port = input("Port (Enter for default): ").strip() or ("5432" if args.kind == "PostgreSQL" else "3306")
            if not port.isdigit() or not 1 <= int(port) <= 65535:
                raise ValueError("Invalid port.")
            location = f"{host}:{port}"
        row = dict(ref=ref, kind=args.kind, org=org, location=location)
        version = 1
    else:
        row = db.execute("SELECT * FROM connections WHERE ref=? AND org=?", (ref, org)).fetchone()
        saved = credential(db, ref)
        if not row or not saved:
            raise ValueError("Expected a Windows-protected reference.")
        version = saved["version"] + 1
    print(f"{ref} · {row['kind']} · {row['location']}")
    sealed = None
    if args.cmd != "disable-credential":
        if row["kind"] in ("AI", "OpenAPI"):
            secret = prompt("Provider bearer token")
        else:
            secret = json.dumps(dict(database=prompt("Database name"), user=prompt("Read-only username"),
                                     password=prompt("Password")))
        sealed = protect(row, version, secret)
    if new:
        db.execute("INSERT INTO connections VALUES(?,?,?,?,NULL,0,NULL)", (ref, org, args.kind, location))
        db.execute("INSERT INTO connection_credentials VALUES(?,?,?)", (ref, version, sealed))
    elif not db.execute("UPDATE connection_credentials SET version=?,sealed=? WHERE ref=? AND version=?",
                        (version, sealed, ref, version - 1)).rowcount:
        raise ValueError("Credential changed. Retry.")
    event = {"secure-connect":"Credential stored", "rotate-credential":"Credential replaced",
             "disable-credential":"Credential disabled"}[args.cmd]
    db.execute("INSERT INTO discovery_events VALUES(?,?,?,?,?)",
               (ref, "local operator", int(time.time()), event, "{}"))


def discover(row, saved, ca=None, *, test_only=False, local_details=False):
    if test_only and row["agent"]:
        raise ValueError("Test from the agent host.")
    if saved is None:
        return connectors.read(row["kind"], row["location"], row["token_env"], test_only=test_only)
    secret = unlock(row, saved)
    if row["kind"] in ("AI", "OpenAPI"):
        return connectors.read(row["kind"], row["location"], token=secret)
    host, port = row["location"].split(":")
    if row["kind"] == "PostgreSQL":
        with certificates.root_file(ca) as root:
            settings = dict(json.loads(secret), host=host, port=int(port), sslrootcert=root)
            if test_only:
                return connectors.relational("PostgreSQL", settings, test_only=True, local_details=local_details)
            return connectors.relational("PostgreSQL", settings)
    return connectors.relational(row["kind"], dict(json.loads(secret), host=host, port=int(port)), test_only=test_only)
