"""Schema-driven local planning. Unresolved concepts require clarification."""

import re
from .postgres import Plan, Clarify, table, TIME, NUMBER


def words(value):
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def mentions(question, name):
    return " " + words(name) + " " in " " + words(question) + " "


def matches(question, choices):
    hits = []
    for key in choices:
        label = key.split(".")[-1]
        if mentions(question, key):
            hits.append((1000 + len(key), key))
        elif mentions(question, label):
            hits.append((len(label), key))
        elif label.endswith("s") and len(label) > 3 and mentions(question, label[:-1]):
            hits.append((len(label) - 1, key))
    return [k for score, k in hits if score == max(v for v, _ in hits)]


def resolve(options, prompt):
    if len(options) != 1:
        raise Clarify(prompt + (" Options include " + ", ".join(sorted(options)[:6]) if options else ""))
    return options[0]


def intent(question):
    q = words(question)
    if (
        re.search(r"\b(?:shared|shares|sharing)\b", q)
        and re.search(r"\b(?:own|owners|ownership)\b", q)
        and re.search(r"\b(?:multiple|more than one|more than 1|several)\b", q)
    ):
        return "sharing"
    if re.search(r"\b(?:multiple|more than one|more than 1|several)\b", q):
        return "cardinality"
    if re.search(r"\b(differences?|differs?|versus|vs|compare)\b", q) and not re.search(
        r"\b(count|sum|total|growth|average|monthly|last|previous)\b", q
    ):
        return "comparison"
    if re.fullmatch(r"\s*[\w]+\.[\w]+\s*(?:and|,|&)\s*[\w]+\.[\w]+\s*[?.]?\s*", question, re.I):
        return "comparison"
    if re.search(r"\b(define|definition|meaning|mean by|purpose of)\b", q) or re.match(
        r"what does .+ mean\b", q
    ):
        return "definition"
    if re.search(r"\b(relationships?|foreign keys?|primary keys?|connected|links?|joins?|related)\b", q):
        return "keys"
    if re.search(r"\b(tables?|columns?|schema|fields|describe|structure)\b", q) and not re.search(
        r"\b(rows|records|sum|average|count|total|distinct|unique)\b", q
    ):
        if "how many" in q and "table" in q and "columns" not in q:
            return "aggregate"
        return "schema"
    return "aggregate"


def compare_keys(question, fields, primary, links):
    tables = sorted({table(k) for k in fields})
    explicit = [t for t in tables if re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", question, re.I)]
    tokens = set(re.findall(r"\w+", question.casefold()))
    compact = {token.replace("_", "") for token in tokens}
    chosen = list(explicit)
    if not chosen:
        for t in tables:
            label = t.split(".")[-1].casefold()
            stem = label[:-3] + "y" if label.endswith("ies") else label.removesuffix("s")
            aliases = {stem.replace("_", "") + suffix for suffix in ("id", "uid")}
            if label in tokens or stem in tokens or aliases & compact:
                chosen.append(t)
    if len(chosen) != 2:
        raise Clarify("Specify two qualified table names separated by ‘and’ to compare their keys.")
    rows, statements = [], []
    for t in chosen:
        keys = [k for k in primary if table(k) == t]
        if not keys:
            statements.append(f"No eligible single-column primary key was verified for {t}.")
        for k in keys:
            rows.append([k, fields[k], "Primary key"])
            statements.append(f"{k} ({fields[k]}) identifies a row in {t}.")
    direct = [(a, b) for a, b in links if {table(a), table(b)} == set(chosen)]
    for a, b in direct:
        rows.append([a, fields[a], b])
        statements.append(f"{a} references {b}.")
    if not direct:
        statements.append("No direct single-column foreign key was verified between these tables.")
    return dict(answer=" ".join(statements), columns=["Column", "Type", "Key or reference"], rows=rows)


def describe(question, fields, primary, links, kind, previous):
    if kind == "comparison":
        return compare_keys(question, fields, primary, links)
    tables = sorted({table(f) for f in fields})
    selected = [t for t in tables if mentions(question, t.split(".")[-1])]
    if not selected and previous and re.search(r"\b(it|that|its|this)\b", question, re.I):
        selected = [previous.table]
    if kind == "keys":
        rows = [[a, b] for a, b in links if not selected or set(selected) <= {table(a), table(b)}]
        if len(selected) < 2:
            rows += [[a, "Primary key"] for a in primary if not selected or table(a) in selected]
        return dict(
            answer=f"Found {len(rows)} verified single-column key entries in scope.",
            columns=["Column", "References"],
            rows=rows,
        )
    if selected:
        rows = [[k, v] for k, v in fields.items() if table(k) in selected]
        return dict(
            answer=f"{len(rows)} available columns across {len(selected)} matching tables.",
            columns=["Column", "Type"],
            rows=rows,
        )
    return dict(
        answer=f"{len(tables)} available tables with {len(fields)} approved columns.",
        columns=["Table"],
        rows=[[t] for t in tables],
    )


def local(question, fields, previous=None, hints=()):
    q = words(question)
    tables = sorted({table(f) for f in fields})
    follow = previous and re.search(
        r"^(and |now |what about |how about |break |group |by |same |instead |only |for |show that |show it |last |this |top )",
        q,
    )
    data = previous.model_dump() if follow else {}
    subject = re.split(r"\b(?:by|per|where|with)\b", question, flags=re.I)[0]
    if len([t for t in tables if mentions(subject, t.split(".")[-1])]) > 1:
        qualified = [t for t in tables if mentions(subject, t)]
        if len(qualified) != 1:
            raise Clarify("Name one base table, including its schema, and specify the grouping separately.")
    options = matches(subject, tables)
    if not options and follow:
        options = [previous.table]
    if not options:
        options = sorted({table(f) for f in matches(subject, fields)})
    if not options:
        raise Clarify("Which table should I use? " + ", ".join(list(hints)[:4] or tables[:5]))
    base = resolve(options, "Which table should I use?")
    if data.get("table") != base:
        data = {}
    data["table"] = base
    cols = [f for f in fields if table(f) == base]
    metric = re.search(
        r"\b(how many|number of|count|total|sum|average|mean|avg|minimum|min|maximum|max|distinct|unique)\b",
        q,
    )
    if not metric and "metric" not in data:
        raise Clarify("Ask for a row count, distinct count, sum, average, minimum or maximum.")
    if re.search(
        r"\b(yesterday|past|since|before|after|between|versus|compare|excluding|except|without|greater|less|median|percent|growth|change|not|or)\b",
        q,
    ):
        raise Clarify(
            "I cannot safely represent that condition locally. Try the model planner or simplify the question."
        )
    if metric:
        op = metric.group()
        if re.search(r"\b(distinct|unique)\b", q):
            op = "distinct"
        elif op in ("how many", "number of", "count"):
            op = "count"
        elif op in ("mean", "average"):
            op = "avg"
        elif op == "total":
            op = "sum" if matches(question, [k for k in cols if fields[k] in NUMBER]) else "count"
        else:
            op = op[:3]
        data.update(metric=op, measure="")
        if op != "count":
            candidates = [k for k in cols if op == "distinct" or fields[k] in NUMBER]
            data["measure"] = resolve(
                matches(re.split(r"\bby\b", question, flags=re.I)[0], candidates) or candidates,
                "Which measure should I use?",
            )
    grain = re.search(
        r"\b(day|week|month|quarter|year)(?:ly)?\b", re.sub(r"\b(last|this) (month|week|year)\b", "", q)
    )
    period = re.search(r"\b(today|last month|last year|last week|this year|this month)\b", q)
    if re.search(r"\b(last|this|\d+) (?:\d+ )?(days?|weeks?|months?|years?|quarters?)\b", q) and not period:
        raise Clarify("Choose today, last week, this or last month, or this or last year.")
    if grain:
        data["grain"] = grain.group(1)
    if period:
        data["period"] = period.group()
    if grain or period:
        dates = [k for k in cols if fields[k] in TIME]
        data["timestamp"] = resolve(
            matches(question, dates) or ([data["timestamp"]] if data.get("timestamp") else dates),
            "Which date column should I use?",
        )
    group = re.search(r"\b(?:by|per|grouped by)\s+(.+)", question, re.I)
    if group:
        clause = re.split(r"\b(?:where|with)\b", group.group(1), flags=re.I)[0]
        dims = matches(clause, [k for k in fields if k != data.get("timestamp")])
        if dims or not grain:
            data["dimension"] = resolve(
                [k for k in dims if k in cols] or dims, "Which category should I group by?"
            )
    top = re.search(r"\btop (\d+)\b", q)
    if top:
        data["top"] = int(top.group(1))
    condition = re.search(
        r"\b(?:where|with)\s+([\w.]+)\s*(?:=|is\s+)\s*(['\"]?)([\w .-]+)\2\s*$", question, re.I
    )
    if condition:
        data["filter_field"] = resolve(matches(condition.group(1), cols), "Which filter column?")
        data["equals"] = condition.group(3).strip()
    elif re.search(r"\b(where|with)\b|[=<>]", question, re.I):
        raise Clarify("Use one equality filter at the end, for example ‘where category = value’.")
    plan = Plan(**data)
    # Reject unconsumed modifiers instead of presenting an unfiltered aggregate.
    remaining = words(question[: condition.start()] if condition else question)
    for name in [base, plan.measure, plan.dimension, plan.timestamp]:
        if not name:
            continue
        for label in [words(name), words(name.split(".")[-1])]:
            remaining = re.sub(r"\b" + re.escape(label) + r"\b", " ", remaining)
            if label.endswith("s") and len(label) > 3:
                remaining = re.sub(r"\b" + re.escape(label[:-1]) + r"\b", " ", remaining)
    remaining = re.sub(r"\btop \d+\b", " ", remaining)
    accepted = set(
        (
            "how many number of count total sum average mean avg minimum min maximum max distinct unique "
            "the a an all row rows records entries record table for from in are is there what give me "
            "please show get find calculate by per grouped group break that it down same and now about "
            "instead only last this today day week month quarter year weekly monthly quarterly yearly "
            "on using based date"
        ).split()
    )
    if set(remaining.split()) - accepted:
        raise Clarify(
            "I couldn't map every condition. Name the exact columns and use ‘where column = value’, or choose a model planner."
        )
    return plan
