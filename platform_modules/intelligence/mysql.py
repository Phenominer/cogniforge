"""MySQL 8 adapter for the same constrained relational plan."""

import json
import os
from ..connections import vault, connectors
from . import postgres as pg

eligible = pg.eligible
execute = pg.execute


def transaction(snapshot, run):
    row, saved, _ = snapshot
    if row["agent"] or row["kind"] != "MySQL":
        raise pg.Clarify("A direct MySQL connection is required.")
    if saved:
        host, port = row["location"].split(":")
        settings = dict(json.loads(vault.unlock(row, saved)), host=host, port=int(port))
    else:
        settings = json.loads(os.environ[row["location"]])
    return connectors.relational("MySQL", settings, analytics=run)


def inspect(cursor, fields):
    cursor.execute("""SELECT c.table_schema,c.table_name,c.column_name,c.data_type,t.table_type
        FROM information_schema.columns c JOIN information_schema.tables t USING(table_schema,table_name)
        WHERE c.table_schema=DATABASE() LIMIT 2001""")
    live = {}
    for schema, t, c, dtype, kind in cursor.fetchmany(2001):
        key = f"{schema}.{t}.{c}"
        if kind == "BASE TABLE":
            live[key] = dtype
        else:
            fields.pop(key, None)
    if any(live.get(k) != v for k, v in fields.items()):
        raise pg.Clarify("Discovery changed. Refresh and republish.")
    cursor.execute("""SELECT table_schema,table_name,column_name,constraint_name,
        referenced_table_schema,referenced_table_name,referenced_column_name,
        count(*) OVER (PARTITION BY table_schema,table_name,constraint_name)
        FROM information_schema.key_column_usage WHERE table_schema=DATABASE() LIMIT 4001""")
    primary, links = [], []
    for s, t, c, name, u, v, w, n in cursor.fetchmany(4001):
        a, b = f"{s}.{t}.{c}", f"{u}.{v}.{w}"
        if n == 1 and a in fields:
            if name == "PRIMARY":
                primary.append(a)
            elif b in fields:
                links.append((a, b))
    return sorted(primary), sorted(links)


class Dialect:
    @staticmethod
    def render(sql):
        return sql.replace('"', "`").replace(" NULLS LAST", "")

    @staticmethod
    def bucket(col, unit):
        return {
            "day": f"DATE({col})",
            "week": f"DATE_SUB(DATE({col}), INTERVAL WEEKDAY({col}) DAY)",
            "month": f"DATE_SUB(DATE({col}), INTERVAL (DAYOFMONTH({col})-1) DAY)",
            "year": f"MAKEDATE(YEAR({col}),1)",
            "quarter": f"DATE_ADD(MAKEDATE(YEAR({col}),1), INTERVAL (QUARTER({col})-1) QUARTER)",
        }[unit]


def compile_plan(plan, fields, links):
    return pg.compile_plan(plan, fields, links, Dialect)


def unique_column(cursor, field):
    cursor.execute(
        """SELECT EXISTS (
        SELECT 1 FROM information_schema.statistics
        WHERE table_schema=%s AND table_name=%s AND non_unique=0
        GROUP BY index_name HAVING count(*)=1 AND max(column_name)=%s)""",
        tuple(field.split(".")),
    )
    return bool(cursor.fetchone()[0])
