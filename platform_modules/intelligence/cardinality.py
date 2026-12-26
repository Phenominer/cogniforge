"""Check multiplicity without returning any parent identifiers."""

import re
from . import planner, postgres as pg


def check(question, driver, snapshot, fields, links, authorize):
    parts = re.split(
        r"\b(?:multiple|more than one|more than 1|several)\b", question, maxsplit=1, flags=re.I
    )
    tables = {pg.table(k) for k in fields}
    parent = planner.resolve(planner.matches(parts[0], tables), "Which parent table?")
    child = planner.resolve(planner.matches(re.split(r"[?!]", parts[1])[0], tables), "Which related table?")
    choices = [(a, b) for a, b in links if pg.table(a) == child and pg.table(b) == parent]
    if len(choices) > 1:
        choices = [(a, b) for a, b in choices if planner.mentions(question, a.split(".")[-1])]
    if len(choices) != 1:
        raise pg.Clarify(
            "I need a single verified foreign key from the related table to the parent. Specify the linking column if there are several."
        )
    fk, key = choices[0]
    authorize()

    def read(cursor):
        _, fresh = driver.inspect(cursor, fields)
        if (fk, key) not in fresh or fk not in fields or key not in fields:
            raise pg.Clarify("The relationship changed. Ask again.")
        unique = driver.unique_column(cursor, fk)
        left, right = pg.quote(fk.split(".")[-1]), pg.quote(key.split(".")[-1])
        sql = f"""SELECT count(*), coalesce(max(n),0)
FROM (SELECT count(*) AS n FROM {pg.quote(child)} c
WHERE c.{left} IS NOT NULL AND EXISTS
(SELECT 1 FROM {pg.quote(parent)} p WHERE p.{right}=c.{left})
GROUP BY c.{left} HAVING count(*) > 1) repeated"""
        if hasattr(driver, "Dialect"):
            sql = driver.Dialect.render(sql)
        rows = driver.execute(cursor, (sql, []))
        if len(rows) != 1 or len(rows[0]) != 2 or any(type(v) != int or v < 0 for v in rows[0]):
            raise pg.Clarify("Unexpected relationship counts.")
        count, peak = rows[0]
        if (count and (unique or peak < 2)) or (not count and peak):
            raise pg.Clarify("The constraints and observed counts disagree.")
        return unique, count, peak, sql

    unique, count, peak, sql = driver.transaction(snapshot, read)
    if unique:
        answer = f"No. A unique index on {fk} limits each referenced key to one related row."
    elif count:
        answer = (
            f"Yes. {count:,} distinct {parent} keys each have multiple rows in {child}. "
            f"The largest observed group has {peak:,} rows."
        )
    else:
        answer = (
            "No matching parent has multiple related rows in the visible data. "
            "No unconditional single-column unique index was found on the foreign key. "
            "Other constraints or application rules may still apply."
        )
    return dict(
        answer=answer + f" {fk} references {key}. Null and unmatched keys are excluded.",
        columns=["Foreign key", "References", "Keys with multiple rows"],
        rows=[[fk, key, str(count)]],
        sql=sql,
        chart=False,
    )
