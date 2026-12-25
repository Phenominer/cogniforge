"""Translate driver failures into fixed operator messages without logging driver text."""
import logging
import re
import uuid

import httpx

log = logging.getLogger("uvicorn.error")


def local_driver_detail(exc, settings):
    """Only for an explicitly requested local console diagnostic, never logs or HTTP."""
    from urllib.parse import quote, quote_plus

    text = str(exc)
    for name in ("password", "user", "database", "host", "sslrootcert"):
        value = str(settings.get(name) or "")
        if value:
            variants = {value, quote(value, safe=""), quote_plus(value),
                        value.replace("\\", "\\\\").replace("'", "\\'")}
            for variant in sorted(variants, key=len, reverse=True):
                text = text.replace(variant, "[hidden]")
    text = re.sub(r"(?i)(?:password|passfile|token|secret)\s*[:=].*", "[hidden]", text)
    text = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "[address]", text)
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:700]

STATES = {
    "28P01": "authentication", "28000": "authorization", "3D000": "database",
    "42501": "permissions", "53300": "capacity", "57P03": "unavailable",
    "08006": "disconnected", "57014": "cancelled",
}

RULES = (
    (("certificate contains ip address with invalid length 16",), "tls_driver", "The client could not process an IPv6 certificate entry. Check the Windows PostgreSQL driver version."),
    (("could not receive data", "could not send data", "broken pipe", "connection closed unexpectedly"), "disconnected", "Socket interrupted. Check provider logs and trusted sources."),
    (("could not open certificate", "could not read certificate", "could not load root", "could not open file"), "tls_trust", "Check local access to the certificate file."),
    (("channel binding", "authentication method", "authentication type"), "auth_protocol", "Check provider authentication requirements and driver compatibility."),
    (("invalid connection option", "invalid value for parameter", "invalid port number"), "configuration", "Check PostgreSQL driver options and port."),
    (("invalid response", "expected authentication request", "protocol violation"), "protocol", "Check that the endpoint and port serve PostgreSQL."),
    (("too many connections", "too many clients", "remaining connection slots", "connection limit exceeded"), "capacity", "Check the PostgreSQL connection limit and available slots."),
    (("cannot connect now", "shutting down", "starting up", "in recovery mode"), "unavailable", "Check cluster status and retry after recovery."),
    (("server closed the connection", "connection reset", "unexpected eof", "forcibly closed", "connection aborted", "connection was closed"), "disconnected", "The connection closed unexpectedly. Check provider logs, network rules and endpoint port."),
    (("network is unreachable", "no route to host", "host is unreachable"), "network_policy", "Check the network route and provider trusted sources."),
    (("no password supplied", "authentication failed", "password verification failed", "sasl authentication", "scram authentication"), "authentication", "Verify the PostgreSQL username and password for this cluster."),
    (("not permitted to log in", "login denied", "invalid authorization"), "authorization", "Check that the PostgreSQL role can log in to this database."),
    (("canceling statement",), "cancelled", "The server cancelled the metadata query. Check statement timeouts."),
    (("certificate has expired","certificate is expired","certificate is not yet valid","ca certificate fingerprint mismatch"), "tls_trust", "Check the CA validity dates and system clock, then confirm the provider CA."),
    (("credential unavailable for this account",), "vault", "Run the gateway under the Windows account that saved this credential."),
    (("wronghost", "hostname mismatch", "does not match host", "certificate name mismatch"), "tls_hostname", "Use the DNS hostname listed on the server certificate."),
    (("certificate verify failed", "certificate_verify_failed", "root certificate", "unable to get local issuer", "self-signed certificate"), "tls_trust", "Check the server certificate chain, expiry and trusted root CA."),
    (("no pg_hba.conf entry", "not allowed to connect"), "network_policy", "Check database access rules and trusted sources."),
    (("password authentication failed", "access denied for user", "no password supplied"), "authentication", "Check the saved database user and password."),
    (("could not translate host", "failed to resolve host", "getaddrinfo", "name resolution"), "dns", "Check the hostname and DNS resolution."),
    (("timeout", "timed out"), "timeout", "Check network reachability, port and provider trusted sources."),
    (("connection refused", "actively refused"), "refused", "Check the database service and port."),
    (("permission denied", "insufficient privilege"), "permissions", "Check metadata permissions for the database role."),
    (("invalid size", "metadata limit exceeded"), "field_limit", "The snapshot exceeds 2,000 fields. Narrow the source scope."),
    (("ambiguous normalized names",), "duplicate_fields", "Two field names match after normalization."),
)


def classify(exc):
    if isinstance(exc, ImportError):
        return "driver", "Check driver installation in the gateway virtual environment."
    if isinstance(exc, httpx.HTTPStatusError):
        return "http", "Metadata endpoint returned HTTP %d." % exc.response.status_code
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return "timeout", "Check network reachability and provider trusted sources."
    if isinstance(exc, KeyError):
        return "configuration", "Check environment variables and required response fields."
    message = str(exc).lower()
    pgconn = getattr(exc, "pgconn", None)
    if pgconn is not None:
        raw = getattr(pgconn, "error_message", b"")
        if isinstance(raw, bytes):
            message += " " + raw.decode("utf-8", errors="replace").lower()
    message = " ".join(message.split())
    pg_error = exc.args[0] if exc.args and isinstance(exc.args[0], dict) else {}
    state = STATES.get(getattr(exc, "sqlstate", None) or pg_error.get("C"))
    if "role " in message and "does not exist" in message:
        return "authentication", "The PostgreSQL role was not found. Verify the username."
    if state == "database" or ("database" in message and "does not exist" in message):
        return "database", "Check the configured database name."
    if state:
        for _, code, hint in RULES:
            if code == state:
                return code, hint
    for markers, code, hint in RULES:
        if any(marker in message for marker in markers):
            return code, hint
    if "ssl" in message or "tls" in message:
        return "tls", "Check server TLS support and client certificate settings."
    if getattr(exc, "discovery_stage", None) == "postgres_connect":
        if "fatal:" in message:
            return "server_rejected", "PostgreSQL rejected the connection. Check the cluster logs at the time of this attempt."
        return "postgres_connect", "Connection failed before metadata retrieval. Check provider logs and database endpoint settings."
    return "unclassified", "Check connector settings and metadata format."


def report(row, stage, exc):
    operation = "Connection test" if stage == "test" else "Discovery"
    incident = uuid.uuid4().hex[:10]
    code, hint = classify(exc)
    state = getattr(exc, "sqlstate", None) or ""
    if getattr(exc, "discovery_stage", None) == "postgres_connect":
        stage = "postgres_connect"
    log.warning("%s failed [%s] source=%s connector=%s stage=%s error=%s sqlstate=%s reason=%s. %s",
                operation, incident, row["ref"], row["kind"], stage, type(exc).__name__,
                state if re.fullmatch("[0-9A-Z]{5}", state) else "unavailable", code, hint)
    return dict(incident=incident, reason=code, hint=hint)
