"""PostgreSQL tools for verified schema and aggregate-only queries."""

import json
import os
import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..connections import certificates, connectors, vault


class Clarify(ValueError):
    pass


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    table: str
    metric: Literal["count", "sum", "avg", "min", "max", "distinct"] = "count"
    measure: str = ""
    dimension: str = ""
    timestamp: str = ""
    grain: Literal["", "day", "week", "month", "quarter", "year"] = ""
    period: Literal["", "today", "this month", "last month", "this year", "last year", "last week"] = ""
    filter_field: str = ""
    equals: str = Field(default="", max_length=80)
    top: int = Field(default=0, ge=0, le=50)


def transaction(snapshot, run):
    source, saved, ca = snapshot
    if source["kind"] != "PostgreSQL" or source["agent"]:
        raise Clarify("Live questions require a direct PostgreSQL source.")
    if saved is None:
        from psycopg.conninfo import conninfo_to_dict

        options = conninfo_to_dict(os.environ[source["location"]])
        if options.pop("sslmode", "verify-full") != "verify-full":
            raise ValueError()
        return connectors.relational("PostgreSQL", options, analytics=run)
    host, port = source["location"].split(":")
    with certificates.root_file(ca) as root:
        settings = dict(
            json.loads(vault.unlock(source, saved)), host=host, port=int(port), sslrootcert=root
        )
        return connectors.relational("PostgreSQL", settings, analytics=run)


IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
BLOCK = re.compile(
    r"password|token|secret|credential|hash|private_key|api_key|ssn|phone|email|address|birth|salary", re.I
)
NUMBER = {
    "numeric",
    "integer",
    "bigint",
    "smallint",
    "double precision",
    "real",
    "decimal",
    "int",
    "tinyint",
    "mediumint",
    "double",
    "float",
}
TIME = {"date", "timestamp with time zone", "timestamp without time zone", "timestamp", "datetime"}


def eligible(state, keys):
    result = {}
    for key in keys:
        f = state["fields"][key]
        name = f["group"] + "." + f["name"]
        parts = name.split(".")
        if (
            f["label"] in ("Public", "Internal")
            and f.get("suggested") not in ("Confidential", "Restricted")
            and len(parts) == 3
            and all(IDENT.fullmatch(p) for p in parts)
            and not BLOCK.search(name)
            and not parts[0].startswith("pg_")
            and parts[0] != "information_schema"
        ):
            result[name] = f["type"].rstrip("?")
    return result


def inspect(cursor, fields):
    cursor.execute("""SELECT c.table_schema,c.table_name,c.column_name,c.data_type,t.table_type
        FROM information_schema.columns c JOIN information_schema.tables t
        USING(table_schema,table_name,table_catalog)
        WHERE c.table_schema NOT IN ('pg_catalog','information_schema')
        LIMIT 2001""")
    live = {}
    for s, t, c, dtype, kind in cursor.fetchmany(2001):
        key = f"{s}.{t}.{c}"
        if kind == "BASE TABLE":
            live[key] = dtype
        else:
            fields.pop(key, None)
    if any(live.get(k) != dtype for k, dtype in fields.items()):
        raise Clarify("The live schema differs from the publication. Refresh discovery and republish.")
    cursor.execute("""SELECT k.contype,n.nspname,r.relname,a.attname,m.nspname,t.relname,b.attname
        FROM pg_constraint k JOIN pg_class r ON r.oid=k.conrelid
        JOIN pg_namespace n ON n.oid=r.relnamespace
        JOIN pg_attribute a ON a.attrelid=r.oid AND a.attnum=k.conkey[1]
        LEFT JOIN pg_class t ON t.oid=k.confrelid
        LEFT JOIN pg_namespace m ON m.oid=t.relnamespace
        LEFT JOIN pg_attribute b ON b.attrelid=t.oid AND b.attnum=k.confkey[1]
        WHERE k.contype IN ('p','f') AND k.convalidated AND cardinality(k.conkey)=1
        AND n.nspname NOT IN ('pg_catalog','information_schema') LIMIT 4001""")
    links, primary = set(), set()
    for kind, s, t, c, u, v, w in cursor.fetchmany(4001):
        left, right = f"{s}.{t}.{c}", f"{u}.{v}.{w}"
        if left in fields:
            if kind == "p":
                primary.add(left)
            elif right in fields:
                links.add((left, right))
    return sorted(primary), sorted(links)


def table(field):
    return field.rsplit(".", 1)[0]


def quote(name):
    if not all(IDENT.fullmatch(p) for p in name.split(".")):
        raise Clarify("Unsupported identifier.")
    return ".".join('"' + p + '"' for p in name.split("."))


def compile_plan(plan, fields, links, dialect=None):
    p = plan
    tables = {table(k) for k in fields}
    refs = {p.measure, p.dimension, p.timestamp, p.filter_field} - {""}
    if p.table not in tables or not refs <= fields.keys():
        raise Clarify("Choose a table and fields from the approved catalog.")
    if bool(p.measure) != (p.metric != "count") or (p.measure and table(p.measure) != p.table):
        raise Clarify("Specify the measure on the table being counted.")
    if bool(p.timestamp) != bool(p.grain or p.period) or bool(p.filter_field) != bool(p.equals):
        raise Clarify("Specify the date field or complete the filter.")
    if p.timestamp and fields[p.timestamp] not in TIME:
        raise Clarify("Choose a date or timestamp field.")
    if p.metric in ("sum", "avg", "min", "max") and fields[p.measure] not in NUMBER:
        raise Clarify("Choose a numeric measure.")
    if p.top and not (p.dimension or p.grain):
        raise Clarify("Choose a grouping for the ranking.")
    if p.dimension and (
        fields[p.dimension]
        not in NUMBER | {"boolean", "text", "character varying", "character", "varchar", "char", "enum"}
        or re.search(
            r"(^|[_.])(id|name|url|description|details|body|message|notes?|content|data|text)$",
            p.dimension,
            re.I,
        )
    ):
        raise Clarify("Choose a non-identifying category such as status or currency.")
    if p.filter_field and fields[p.filter_field] not in NUMBER | {
        "text",
        "character varying",
        "character",
        "boolean",
        "varchar",
        "char",
        "enum",
    }:
        raise Clarify("That filter type is unsupported.")
    joins = []
    for target in sorted({table(k) for k in refs} - {p.table}):
        edges = [(a, b) for a, b in links if table(a) == p.table and table(b) == target]
        if len(edges) != 1:
            raise Clarify("I need one verified, unambiguous foreign key to that table.")
        a, b = edges[0]
        joins.append(f" LEFT JOIN {quote(target)} ON {quote(a)} = {quote(b)}")
    groups, predicates, params = [], [], []
    if p.grain:
        groups.append(
            dialect.bucket(quote(p.timestamp), p.grain)
            if dialect
            else f"date_trunc('{p.grain}', {quote(p.timestamp)}::timestamp)::date"
        )
    if p.dimension:
        groups.append(quote(p.dimension))
    if p.period:
        unit = p.period.split()[-1] if p.period != "today" else "day"
        start = f"date_trunc('{unit}', CURRENT_TIMESTAMP)"
        delta = f"interval '1 {unit}'"
        if dialect:
            start, delta = dialect.bucket("CURRENT_DATE", unit), f"INTERVAL 1 {unit.upper()}"
        if p.period.startswith("last"):
            start = f"({start} - {delta})"
        predicates.extend([f"{quote(p.timestamp)} >= {start}", f"{quote(p.timestamp)} < {start} + {delta}"])
    if p.filter_field:
        predicates.append(f"{quote(p.filter_field)} = %s")
        params.append(p.equals)
    if p.metric == "count":
        value = "count(*)"
    elif p.metric == "distinct":
        value = f"count(DISTINCT {quote(p.measure)})"
    else:
        value = f"{p.metric}({quote(p.measure)})"
    sql = "SELECT " + ", ".join(groups + [value]) + " FROM " + quote(p.table) + "".join(joins)
    if predicates:
        sql += " WHERE " + " AND ".join(predicates)
    if groups:
        order = ", ".join(str(i + 1) for i in range(len(groups)))
        sql += (
            " GROUP BY "
            + order
            + " ORDER BY "
            + (f"{len(groups)+1} DESC NULLS LAST, " if p.top else "")
            + order
        )
    if dialect:
        sql = dialect.render(sql)
    return sql + f" LIMIT {p.top or 101}", params


def execute(cursor, statement):
    sql, params = statement
    cursor.execute(sql, tuple(params))
    return cursor.fetchmany(101)


def validate(rows, plan):
    size = 1 + bool(plan.grain) + bool(plan.dimension)
    if (size == 1 and len(rows) != 1) or (plan.top and len(rows) > plan.top):
        raise Clarify("Unexpected aggregate cardinality.")
    if len(rows) > 100:
        raise Clarify("More than 100 groups. Ask for a top ranking or a narrower grouping.")
    output = []
    for row in rows:
        if len(row) != size or any(len(str(v)) > 128 for v in row):
            raise Clarify("Unexpected result shape. Choose a different grouping.")
        value = row[-1]
        if plan.metric in ("count", "distinct") and (type(value) is not int or value < 0):
            raise Clarify("Unexpected count result.")
        if value is not None and (
            not isinstance(value, (int, float, Decimal)) or not Decimal(str(value)).is_finite()
        ):
            raise Clarify("The result is not a finite number.")
        output.append([str(v) if v is not None else None for v in row])
    return output


def unique_column(cursor, field):
    cursor.execute(
        """SELECT EXISTS (
        SELECT 1 FROM pg_index i JOIN pg_class r ON r.oid=i.indrelid
        JOIN pg_namespace n ON n.oid=r.relnamespace
        JOIN pg_attribute a ON a.attrelid=r.oid AND a.attnum=i.indkey[0]
        WHERE i.indisunique AND i.indisvalid AND i.indnkeyatts=1 AND i.indpred IS NULL
        AND n.nspname=%s AND r.relname=%s AND a.attname=%s)""",
        tuple(field.split(".")),
    )
    return bool(cursor.fetchone()[0])
