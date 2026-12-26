"""Aggregate evidence for an ownership edge and a two-ended sharing bridge."""

from . import planner
from .postgres import Clarify, quote, table


def infer(question, fields, links):
    named = {table(k) for k in fields if planner.mentions(question, table(k).split(".")[-1])}
    paths = []
    for owner, person in links:
        resource = table(owner)
        for bridge in named - {resource, table(person)}:
            if resource not in named or table(person) not in named:
                continue
            ends = sorted((a, b) for a, b in links if table(a) == bridge and table(b) == resource)
            if len(ends) != 2 or ends[0][1] != ends[1][1]:
                continue
            actor = bridge + "." + owner.split(".")[-1]
            if actor in fields and actor not in {a for a, b in ends}:
                paths.append((owner, person, ends[0][1], actor, ends[0][0], ends[1][0]))
    if len(paths) != 1:
        raise Clarify(
            "I need one unambiguous ownership link and two verified references from the sharing table to the resource. Name all three tables."
        )
    return paths[0]


def column(alias, key):
    return alias + "." + quote(key.split(".")[-1])


def lifecycle(bridge, fields):
    # Use a conventional lifecycle only when all three markers are present.
    columns = {k.split(".")[-1].casefold(): k for k in fields if table(k) == bridge}
    if not {"status", "accepted_at", "revoked_at"} <= columns.keys():
        raise Clarify("I cannot verify which shares are currently accepted and unrevoked from this schema.")
    status, accepted, revoked = [column("s", columns[k]) for k in ("status", "accepted_at", "revoked_at")]
    return f"lower({status}) = 'accepted' AND {accepted} IS NOT NULL AND {revoked} IS NULL"


def check(question, driver, snapshot, fields, links, authorize):
    path = infer(question, fields, links)
    owner, person, key, actor, end1, end2 = path
    resource, people, bridge = map(quote, (table(owner), table(person), table(actor)))
    parent = column("p", person)
    member = column("s", actor)
    owns = column("a", owner)
    active = lifecycle(table(actor), fields)
    multi = f"""SELECT count(*) FROM (
 SELECT {owns} FROM {resource} a JOIN {people} p ON {parent} = {owns}
 GROUP BY {owns} HAVING count(*) > 1
) multiple_owners"""

    def counts(shared, recipient):
        other = column("b", owner)
        return f"""SELECT count(*),
 count(CASE WHEN {member} = {other} AND {parent} IS NOT NULL
 AND {column("r",person)} IS NOT NULL THEN 1 END),
 count(DISTINCT {owns}), count(DISTINCT CASE WHEN {other} <> {owns} THEN {other} END),
 count(DISTINCT {column("a",key)})
 FROM {bridge} s
 LEFT JOIN {resource} a ON {column("a",key)} = {column("s",shared)}
 LEFT JOIN {resource} b ON {column("b",key)} = {column("s",recipient)}
 LEFT JOIN {people} p ON {parent} = {owns}
 LEFT JOIN {people} r ON {column("r",person)} = {other}
 WHERE {active}"""

    authorize()

    def read(cursor):
        _, fresh = driver.inspect(cursor, fields)
        if infer(question, fields, fresh) != path or lifecycle(table(actor), fields) != active:
            raise Clarify("Relationships changed during planning. Ask again.")

        def query(sql, size):
            if hasattr(driver, "Dialect"):
                sql = driver.Dialect.render(sql)
            rows = driver.execute(cursor, (sql, []))
            if len(rows) != 1 or len(rows[0]) != size or any(type(n) != int or n < 0 for n in rows[0]):
                raise Clarify("Unexpected relationship counts.")
            return rows[0], sql

        (multiple,), base_sql = query(multi, 1)
        candidates = []
        for shared, recipient in [(end1, end2), (end2, end1)]:
            values, sql = query(counts(shared, recipient), 5)
            total, verified, owners, others, distinct = values
            if total and verified == total and max(owners, others, distinct) <= total:
                candidates.append((shared, recipient, total, owners, others, distinct, sql))
        if len(candidates) != 1:
            raise Clarify(
                f"{multiple} parent keys have multiple linked rows. I could not uniquely verify both sharing roles across all accepted, unrevoked records."
            )
        shared, recipient, total, owners, others, distinct, sql = candidates[0]
        answer = (
            f"{multiple} distinct owners have multiple resources. {owners} owners shared {distinct} resources "
            f"through {total} accepted, unrevoked shares. {others} distinct recipients have shares for resources they do not own. "
            f"Ownership uses {owner} → {person}. I inferred {shared} as the shared side because the owner of "
            f"{recipient} matched {actor} on every included row. These groups can overlap. "
            "Share records indicate access, but application permissions were not checked."
        )
        return dict(
            answer=answer,
            sql=base_sql + ";\n\n" + sql,
            chart=True,
            columns=["Measure", "Distinct people"],
            rows=[
                ["Own multiple", str(multiple)],
                ["Shared as owner", str(owners)],
                ["Non-owner recipients", str(others)],
            ],
        )

    return driver.transaction(snapshot, read)
