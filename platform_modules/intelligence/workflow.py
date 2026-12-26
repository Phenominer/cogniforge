"""A fresh graph per turn. Credentials and database handles stay outside graph state."""

from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langsmith import tracing_context
from . import cardinality, planner, postgres as pg, sharing


class Turn(TypedDict, total=False):
    question: str
    kind: str
    hints: list
    definitions: list
    primary: list
    links: list
    plan: pg.Plan
    statement: tuple
    raw: list
    rows: list
    result: dict


def summarize(plan, rows, sql):
    metric = {
        "avg": "Average",
        "distinct": "Distinct count",
        "count": "Row count",
        "sum": "Sum",
        "min": "Minimum",
        "max": "Maximum",
    }[plan.metric]
    title = f"{metric} for {plan.measure or plan.table}"
    if plan.period:
        title += f" during {plan.period} (UTC)"
    if plan.filter_field:
        title += f" where {plan.filter_field} = {plan.equals}"
    columns = (
        ([plan.grain + " UTC"] if plan.grain else [])
        + ([plan.dimension] if plan.dimension else [])
        + [metric]
    )
    if len(columns) == 1:
        answer = (
            title + " is " + rows[0][0] + "."
            if rows and rows[0][0] is not None
            else title + " has no value."
        )
    elif not rows:
        answer = title + " returned no matching groups."
    else:
        answer = title + " grouped by " + ", ".join(columns[:-1]) + f" returned {len(rows)} groups."
        values = [r for r in rows if r[-1] is not None]
        if values:
            high = max(values, key=lambda r: pg.Decimal(r[-1]))
            answer += (
                " Highest value: "
                + high[-1]
                + " ("
                + ", ".join(v or "unassigned" for v in high[:-1])
                + ")."
            )
    return dict(
        answer=answer,
        columns=columns,
        rows=rows,
        sql=sql,
        plan=plan.model_dump(),
        chart=len(columns) > 1 and bool(rows),
    )


def run(question, driver, snapshot, fields, previous, authorize, retrieve, remote=None):
    def inspect(state):
        keys, links = driver.transaction(snapshot, lambda c: driver.inspect(c, fields))
        if not fields:
            raise pg.Clarify("No eligible base-table columns. Review discovery and publication.")
        hints, definitions = retrieve(fields)
        return dict(primary=keys, links=links, hints=hints, definitions=definitions)

    def plan(state):
        if state["kind"] == "sharing":
            return dict(result=sharing.check(question, driver, snapshot, fields, state["links"], authorize))
        if state["kind"] == "cardinality":
            return dict(
                result=cardinality.check(question, driver, snapshot, fields, state["links"], authorize)
            )
        if state["kind"] == "definition":
            definitions = state["definitions"]
            if not definitions:
                raise pg.Clarify(
                    "I found no matching reviewed definition. Check the publication and definition review."
                )
            return dict(
                result=dict(
                    answer="Matching reviewed definitions from the published graph.",
                    columns=["Reference", "Definition"],
                    rows=definitions,
                )
            )
        if state["kind"] != "aggregate":
            return dict(
                result=planner.describe(
                    question, fields, state["primary"], state["links"], state["kind"], previous
                )
            )
        if remote:
            proposed = remote(fields, state["links"], state["hints"])
            if isinstance(proposed, dict):
                return dict(result=proposed)
        else:
            proposed = planner.local(question, fields, previous, state["hints"])
        return dict(plan=proposed)

    def execute(state):
        authorize()

        def read(cursor):
            _, fresh = driver.inspect(cursor, fields)
            verified = driver.compile_plan(state["plan"], fields, fresh)
            if verified != state["statement"]:
                raise pg.Clarify("Schema changed during planning. Try again.")
            return driver.execute(cursor, verified)

        return dict(raw=driver.transaction(snapshot, read))

    g = StateGraph(Turn)
    g.add_node("permissions", lambda s: authorize() or {})
    g.add_node("intent", lambda s: dict(kind=planner.intent(question)))
    g.add_node("retrieve", inspect)
    g.add_node("planning", plan)
    g.add_node(
        "compile_and_validate", lambda s: dict(statement=driver.compile_plan(s["plan"], fields, s["links"]))
    )
    g.add_node("read_only", execute)
    g.add_node("check_results", lambda s: dict(rows=pg.validate(s["raw"], s["plan"])))
    g.add_node("answer", lambda s: dict(result=summarize(s["plan"], s["rows"], s["statement"][0])))
    g.add_node("recheck", lambda s: authorize() or {})
    for chain in (
        (START, "permissions", "intent", "retrieve", "planning"),
        ("compile_and_validate", "read_only", "check_results", "answer", "recheck", END),
    ):
        for a, b in zip(chain, chain[1:]):
            g.add_edge(a, b)
    g.add_conditional_edges("planning", lambda s: "recheck" if "result" in s else "compile_and_validate")
    with tracing_context(enabled=False):
        return g.compile().invoke(dict(question=question))["result"]
