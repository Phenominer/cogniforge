"""Operator-configured metadata readers. No arbitrary queries or inference."""
import csv
import json
import os
import re
import sqlite3
import ssl
import sys
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from . import models

KINDS = ("SQLite", "CSV", "OpenAPI", "AI", "PostgreSQL", "MySQL")


def target(kind, value):
    if kind in ("CSV", "SQLite"):
        path = Path(value).resolve(strict=True)
        if not path.is_file():
            raise ValueError("Expected file")
        return str(path)
    if kind in ("AI", "OpenAPI"):
        url = urlsplit(value)
        if (url.scheme != "https" or not url.hostname or url.username is not None or url.query or url.fragment
                or "\\" in value or any(c.isspace() for c in value) or httpx.URL(value).host != url.hostname):
            raise ValueError("Use a fixed HTTPS metadata URL without credentials or query")
    elif not value.isidentifier():
        raise ValueError("Expected a configuration environment variable name")
    return value


def remote(url, token):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    with httpx.stream("GET", url, headers=headers, trust_env=False, follow_redirects=False, timeout=8) as response:
        response.raise_for_status()
        body = bytearray()
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body) > 2_000_000:
                raise ValueError("Metadata response too large")
        result = json.loads(body)
        if token and token in json.dumps(result, ensure_ascii=False):
            raise ValueError("Unexpected credential in response")
        return result


def relational(kind, settings, *, test_only=False, local_details=False, analytics=None):
    if not set(settings) <= {"host","port","user","password","database","dbname","sslrootcert","ssl_ca"}:
        raise ValueError("Unsupported database configuration option")
    if not all(settings.get(k) for k in ("host","user","password")):
        raise ValueError("Missing database credentials")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", settings["host"]):
        raise ValueError("Expected a single TCP hostname")
    if kind == "PostgreSQL":
        dbname = settings.pop("database", None) or settings.pop("dbname", None)
        root = settings.pop("sslrootcert", "system")
        try:
            # Some Windows libpq builds reject 16-byte IP SANs during certificate validation.
            if sys.platform == "win32" and root != "system":
                from pg8000 import dbapi
                context = ssl.create_default_context(cafile=root)
                if "port" in settings:
                    settings["port"] = int(settings["port"])
                connection = dbapi.connect(**settings, database=dbname, ssl_context=context, timeout=6)
                # The explicit read-only START below must be the first transaction statement.
                connection.autocommit = True
            else:
                import psycopg
                connection = psycopg.connect(**settings, dbname=dbname, sslmode="verify-full", sslrootcert=root,
                                              gssencmode="disable", connect_timeout=6)
        except Exception as exc:
            exc.discovery_stage = "postgres_connect"
            if test_only and local_details:
                from .diagnostics import local_driver_detail
                print("Local driver detail (keep private):", local_driver_detail(
                    exc, dict(settings, database=dbname, sslrootcert=root)))
            raise
        scope = "table_schema NOT IN ('pg_catalog','information_schema')"
    else:
        import pymysql
        connection = pymysql.connect(**settings, ssl_verify_cert=True, ssl_verify_identity=True,
                                     connect_timeout=6, read_timeout=10)
        scope = "table_schema = DATABASE()"
    with closing(connection), closing(connection.cursor()) as cursor:
        if test_only:
            return
        if analytics is not None:
            if kind == "MySQL":
                cursor.execute("SET SESSION max_execution_time=5000")
                cursor.execute("SET SESSION lock_wait_timeout=1")
                cursor.execute("SET SESSION time_zone='+00:00'")
                cursor.execute("START TRANSACTION READ ONLY")
                try:
                    return analytics(cursor)
                finally:
                    connection.rollback()
            connection.autocommit = True
            cursor.execute("START TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            try:
                cursor.execute("SET LOCAL statement_timeout = '5s'")
                cursor.execute("SET LOCAL lock_timeout = '1s'")
                cursor.execute("SET LOCAL idle_in_transaction_session_timeout = '10s'")
                cursor.execute("SET LOCAL search_path = pg_catalog")
                cursor.execute("SET LOCAL TIME ZONE 'UTC'")
                return analytics(cursor)
            finally:
                cursor.execute("ROLLBACK")
        cursor.execute("START TRANSACTION READ ONLY")
        cursor.execute("SELECT table_schema, table_name, column_name, data_type, is_nullable "
                       "FROM information_schema.columns WHERE " + scope +
                       " ORDER BY table_schema, table_name, ordinal_position LIMIT 2001")
        return [[f"{schema}.{table}", col, dtype + ("?" if nullable == "YES" else "")]
                for schema, table, col, dtype, nullable in cursor.fetchmany(2001)]


def read(kind, location, token_env=None, *, token=None, test_only=False):
    location = target(kind, location)
    if kind == "SQLite":
        uri = Path(location).as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            if test_only:
                db.execute("PRAGMA schema_version").fetchone()
                return
            db.execute("BEGIN")
            rows = []
            for table, in db.execute("SELECT name FROM sqlite_schema WHERE type='table' "
                                     "AND name NOT GLOB 'sqlite_*' ORDER BY name"):
                links = {}
                for col, parent, target_col in db.execute(
                        'SELECT "from","table","to" FROM pragma_foreign_key_list(?) ORDER BY id,seq', (table,)):
                    links.setdefault(col, []).append(f" → {parent}.{target_col or '(primary key)'}")
                for name, dtype, required, pk in db.execute(
                        'SELECT name,type,"notnull",pk FROM pragma_table_info(?)', (table,)):
                    rows.append([table, name, (dtype or "ANY") + (" NOT NULL" if required else "")
                                 + (f" PK{pk}" if pk else "") + "".join(links.get(name, []))])
                    if len(rows) > 2000:
                        raise ValueError("Metadata limit exceeded")
            return rows
    if kind == "CSV":
        with open(location, "rb") as f:
            line = f.readline(65537)
        if len(line) > 65536:
            raise ValueError("Header too large")
        header = next(csv.reader([line.decode("utf-8-sig")], strict=True))
        if not header:
            raise ValueError("Empty CSV")
        return [["CSV", name, "text"] for name in header]
    if kind in ("MySQL", "PostgreSQL"):
        if kind == "PostgreSQL":
            from psycopg.conninfo import conninfo_to_dict
            settings = conninfo_to_dict(os.environ[location])
            if settings.pop("sslmode", "verify-full") != "verify-full":
                raise ValueError("PostgreSQL requires verify-full")
        else:
            settings = json.loads(os.environ[location])
        return relational(kind, settings, test_only=test_only)
    data = remote(location, os.environ[token_env] if token_env else token)
    if kind == "AI":
        return models.rows(data)
    if kind == "OpenAPI" and "openapi" in data:
        return [["Endpoints", path, "GET"] for path, methods in data["paths"].items() if "get" in methods] + [
            [schema, name, str(prop.get("type", "reference"))]
            for schema, obj in data.get("components", {}).get("schemas", {}).items()
            for name, prop in obj.get("properties", {}).items()]
    raise ValueError("Unsupported metadata")
