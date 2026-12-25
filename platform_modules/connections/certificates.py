"""Connection-local PostgreSQL CA trust. Only the operator CLI accepts file paths."""
import re
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

LIMIT = 16384


def parse(pem):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization

    if len(pem) > LIMIT or not re.fullmatch(
            r"\s*-----BEGIN CERTIFICATE-----\s+[a-zA-Z0-9+/=\s]+-----END CERTIFICATE-----\s*", pem):
        raise ValueError("Select one public PEM CA certificate up to 16 KiB. Never upload a private key.")
    try:
        cert = x509.load_pem_x509_certificate(pem.strip().encode("ascii"))
        ca = cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
        try:
            ca = ca and cert.extensions.get_extension_for_class(x509.KeyUsage).value.key_cert_sign
        except x509.ExtensionNotFound:
            pass
    except (ValueError, x509.ExtensionNotFound, x509.DuplicateExtension, x509.UnsupportedGeneralNameType):
        raise ValueError("Invalid CA certificate or missing CA constraints.") from None
    if not ca:
        raise ValueError("This certificate cannot sign certificates. Choose a CA certificate.")
    if not cert.not_valid_before_utc <= datetime.now(timezone.utc) < cert.not_valid_after_utc:
        raise ValueError("The CA certificate is expired or not yet valid.")
    info = dict(subject=cert.subject.rfc4514_string(), expires=cert.not_valid_after_utc.isoformat(),
                fingerprint=cert.fingerprint(hashes.SHA256()).hex())
    return cert.public_bytes(serialization.Encoding.PEM).decode("ascii"), info


def current(db, ref):
    return db.execute("SELECT * FROM postgres_ca WHERE ref=?", (ref,)).fetchone()


def check_target(db, row):
    if not row or row["kind"] != "PostgreSQL" or row["agent"] or not db.execute(
            "SELECT 1 FROM connection_credentials WHERE ref=?", (row["ref"],)).fetchone():
        raise ValueError("Select a Windows-protected direct PostgreSQL connection.")


def save(db, row, actor, pem, expected):
    check_target(db, row)
    ref = row["ref"]
    previous = current(db, ref)
    if (previous["fingerprint"] if previous else "") != expected:
        raise ValueError("Certificate changed. Refresh and review again.")
    if pem is None:
        db.execute("DELETE FROM postgres_ca WHERE ref=?", (ref,))
        event = "Restored system CA trust"
    else:
        canonical, info = parse(pem)
        db.execute("INSERT OR REPLACE INTO postgres_ca VALUES(?,?,?,?,?)",
                   (ref, canonical, info["subject"], info["expires"], info["fingerprint"]))
        event = "Configured PostgreSQL CA · SHA-256 " + info["fingerprint"]
    db.execute("DELETE FROM pending_ca WHERE ref=?", (ref,))
    db.execute("INSERT INTO discovery_events VALUES(?,?,?,?,?)",
               (ref, actor, int(time.time()), event, "{}"))
    return event


def configure(db, args):
    row = db.execute("SELECT c.* FROM connections c JOIN organization o ON c.org=o.org_id WHERE ref=?",
                     (args.ref,)).fetchone()
    check_target(db, row)
    with Path(args.file).open("rb") as handle:
        pem, info = parse(handle.read(LIMIT + 1).decode("ascii"))
    print(row["ref"], row["location"], ascii(info))
    if input("Confirm this is your provider's CA by typing TRUST: ") != "TRUST":
        raise ValueError("No change made.")
    db.execute("BEGIN IMMEDIATE")
    previous = current(db, args.ref)
    print(save(db, row, "local operator", pem, previous["fingerprint"] if previous else ""))


@contextmanager
def root_file(saved):
    if saved is None:
        yield "system"
        return
    pem, info = parse(saved["pem"])
    if info["fingerprint"] != saved["fingerprint"]:
        raise ValueError("CA certificate fingerprint mismatch.")
    with TemporaryDirectory(prefix="cogniforge-ca-") as folder:
        path = Path(folder) / "root.crt"
        path.write_bytes(pem.encode("ascii"))
        yield str(path)
