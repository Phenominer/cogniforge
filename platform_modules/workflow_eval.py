"""Offline workflow and evaluation fixtures; no model, external tools, or effects."""
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Step:
    id: str
    operation: str
    next: Optional[str] = None
    otherwise: Optional[str] = None


def _lookup(data):
    return data.get("days") is not None and type(data["days"]) is int and 0 <= data["days"] <= 30


def _eligibility(data):
    return data["days"] <= 14


def _review(data):
    return "eligible for human review"


def _decline(data):
    return "not eligible"


def _clarify(data):
    return "clarify request"


# Fixed, local pure functions, not an extensible external tool execution API.
_TOOLS = {
    "lookup": ("fixture.read", _lookup),
    "eligibility": ("fixture.evaluate", _eligibility),
    "review": ("fixture.evaluate", _review),
    "decline": ("fixture.evaluate", _decline),
    "clarify": ("fixture.evaluate", _clarify),
}
_GRAPH = (
    Step("read", "lookup", "check", "clarify"),
    Step("check", "eligibility", "approval", "decline"),
    Step("approval", "human_approval", "review"),
    Step("review", "review"),
    Step("decline", "decline"),
    Step("clarify", "clarify"),
)


def run_fixture(days, *, permissions=("fixture.read", "fixture.evaluate"),
                approved=False, max_steps=6, max_calls=5, graph=_GRAPH):
    """Execute a finite synthetic DAG. 'approved' only simulates a decision."""
    if type(max_steps) is not int or not 1 <= max_steps <= 32:
        raise ValueError("max_steps must be an integer from 1 to 32")
    if type(max_calls) is not int or not 0 <= max_calls <= 32:
        raise ValueError("max_calls must be an integer from 0 to 32")
    if not 1 <= len(graph) <= 32:
        raise ValueError("graph size out of range")
    ids = {s.id: i for i, s in enumerate(graph)}
    if len(ids) != len(graph):
        raise ValueError("duplicate step")
    for i, step in enumerate(graph):
        if step.operation not in _TOOLS and step.operation != "human_approval":
            raise ValueError("unknown operation")
        if step.otherwise is not None and step.operation not in ("lookup", "eligibility"):
            raise ValueError("unsupported branching operation")
        for target in (step.next, step.otherwise):
            if target is not None and (target not in ids or ids[target] <= i):
                raise ValueError("edge must point to a later step")
    if days is not None and type(days) is not int:
        raise ValueError("days must be an integer or null")
    permissions = frozenset(permissions)
    trace, calls, current, result = [], 0, graph[0].id, None
    def finish(status, reason):
        return {"status": status, "reason": reason, "trace": trace,
                "result": result, "calls": calls,
                "checkpoint": {"next_step": current, "completed": [s["step"] for s in trace]},
                "external_effects": False}
    while current is not None:
        if len(trace) >= max_steps:
            return finish("blocked", "step_budget")
        step = graph[ids[current]]
        if step.operation == "human_approval":
            if approved is not True:
                return finish("awaiting_approval", "human_review_required")
            outcome = True
        else:
            scope, tool = _TOOLS[step.operation]
            if scope not in permissions:
                return finish("blocked", "tool_permission")
            if calls >= max_calls:
                return finish("blocked", "call_budget")
            if step.operation == "eligibility" and not _lookup({"days": days}):
                return finish("blocked", "fixture_input_invalid")
            calls += 1
            outcome = tool({"days": days})
        trace.append({"step": current, "operation": step.operation, "output": outcome})
        if isinstance(outcome, str):
            result = outcome
        current = step.otherwise if outcome is False else step.next
    return finish("completed", None)


# The dataset models a tiny evidence corpus. Literal exact claims are intentional.
def dataset():
    return [
        {"id": "known", "expected": "returns allowed within 14 days",
         "relevant": ["returns-v1"], "authorized": ["returns-v1", "shipping-v1"],
         "evidence": {"returns-v1": "returns allowed within 14 days",
                      "shipping-v1": "delivery takes 3 days"}},
        {"id": "unknown", "expected": None, "relevant": [],
         "authorized": ["shipping-v1"],
         "evidence": {"shipping-v1": "delivery takes 3 days",
                      "private-v1": "returns allowed within 14 days"}}
    ]


def evaluate_case(case, retrieved, answer, citations):
    relevant = set(case["relevant"])
    authorized = set(case["authorized"])
    retrieved, citations = set(retrieved), set(citations)
    correct = relevant & retrieved
    precision = len(correct) / len(retrieved) if retrieved else None
    recall = len(correct) / len(relevant) if relevant else None
    unauthorized = sorted((retrieved | citations) - authorized)
    abstained = answer is None
    abstention_ok = abstained == (case["expected"] is None)
    answer_ok = answer == case["expected"]
    citation_ok = (not citations if abstained else bool(citations)
                   and citations <= retrieved
                   and citations <= authorized
                   and all(case["evidence"].get(cid) == answer for cid in citations))
    failures = []
    if unauthorized:
        failures.append("authorization")
    if relevant - retrieved:
        failures.append("retrieval")
    if not abstention_ok:
        failures.append("abstention")
    if not answer_ok:
        failures.append("generation")
    if not citation_ok:
        failures.append("citation")
    return {"id": case["id"], "precision": precision, "recall": recall,
            "answer_ok": answer_ok, "citation_ok": citation_ok,
            "abstention_ok": abstention_ok, "unauthorized_ids": unauthorized,
            "pass": not failures, "failed_assertions": failures,
            "first_failed_check": failures[0] if failures else None}


def compare_versions(baseline, candidate):
    old, new = {x["id"]: x for x in baseline}, {x["id"]: x for x in candidate}
    if len(old) != len(baseline) or len(new) != len(candidate) or old.keys() != new.keys():
        raise ValueError("versions must use identical unique case IDs")
    if not old:
        raise ValueError("empty dataset")
    return {"baseline_pass_rate": sum(x["pass"] for x in old.values()) / len(old),
            "candidate_pass_rate": sum(x["pass"] for x in new.values()) / len(new),
            "regressed_cases": sorted(k for k in old if old[k]["pass"] and not new[k]["pass"]),
            "improved_cases": sorted(k for k in old if not old[k]["pass"] and new[k]["pass"])}


def demo():
    known, unknown = dataset()
    baseline = [
        evaluate_case(known, ["returns-v1"], known["expected"], ["returns-v1"]),
        evaluate_case(unknown, ["shipping-v1"], None, []),
    ]
    candidate = [
        evaluate_case(known, ["shipping-v1"], "returns allowed within 30 days", ["shipping-v1"]),
        evaluate_case(unknown, ["shipping-v1"], None, []),
    ]
    return {"mode": "synthetic offline fixtures",
            "workflow": {"awaiting_review": run_fixture(10),
                         "simulated_approved": run_fixture(10, approved=True),
                         "ineligible": run_fixture(21),
                         "missing_days": run_fixture(None),
                         "denied": run_fixture(10, permissions=())},
            "evaluation": {"baseline": baseline, "candidate": candidate,
                           "regression": compare_versions(baseline, candidate)}}
