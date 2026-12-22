"""Offline controls and simulations. No provider or infrastructure calls."""
from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
from math import ceil
import re


def threat_signals(failed_access: int, dlp_events: int) -> list[str]:
    return [label for count, limit, label in (
        (failed_access, 3, "repeated_denial"), (dlp_events, 2, "dlp_spike"),
    ) if count >= limit]


def redact(record: dict[str, str], protected: set[str]) -> dict[str, str]:
    return {k: "[REDACTED]" if k in protected else v for k, v in record.items()}


def credential_metadata(handle: str, purpose: str) -> dict[str, str]:
    if not re.fullmatch(r"ref-[a-z0-9-]{1,32}", handle):
        raise ValueError("expected an opaque demo reference")
    if purpose not in {"model", "database"}:
        raise ValueError("unknown reference purpose")
    return {"handle": handle, "purpose": purpose, "value": "[REDACTED]"}


_ALLOWED = {"owner": frozenset({"inspect_sample", "review_incident"}),
            "viewer": frozenset({"inspect_sample"})}


def allowed(role: str, operation: str) -> bool:
    return operation in _ALLOWED.get(role, ())


def incident(signal: str, number: int) -> dict[str, object]:
    if signal not in {"repeated_denial", "dlp_spike"} or number < 1:
        raise ValueError("invalid incident record")
    return {"id": number, "signal": signal, "status": "open"}


def registry(nodes: dict[str, int]) -> dict[str, object]:
    if not nodes or any(type(n) is not int or n <= 0 for n in nodes.values()):
        raise ValueError("worker counts must be positive integers")
    return {"nodes": dict(nodes), "slots": sum(nodes.values())}


def queue_simulation(arrivals: list[int], slots: int) -> list[dict[str, object]]:
    if type(slots) is not int or slots < 1 or any(type(n) is not int or n < 0 for n in arrivals):
        raise ValueError("invalid discrete queue")
    output, waiting = [], 0
    for arriving in arrivals:
        incoming = waiting + arriving
        served = min(incoming, slots)
        waiting = incoming - served
        output.append({"arrivals": arriving, "served": served, "waiting": waiting,
                       "utilization": served / slots,
                       "health": "backlogged" if waiting else "clear"})
    return output


DEMO_RATES = {"sample-v1": (2, 5), "sample-v2": (1, 4)}  # imaginary units per token


def estimate_tokens(text: str) -> int:
    return ceil(len(text.encode("utf-8")) / 4)


def estimate_cost(input_tokens: int, output_tokens: int, version: str) -> int:
    if any(type(n) is not int or n < 0 for n in (input_tokens, output_tokens)):
        raise ValueError("token counts must be nonnegative integers")
    rates = DEMO_RATES[version]
    return input_tokens * rates[0] + output_tokens * rates[1]


@dataclass
class Budget:
    limit: int
    pending: dict[str, tuple[str, int]] = field(default_factory=dict, init=False)
    spent: Counter = field(default_factory=Counter, init=False)
    settled: set[str] = field(default_factory=set, init=False)

    def __post_init__(self):
        if type(self.limit) is not int or self.limit < 0:
            raise ValueError("invalid budget limit")

    @property
    def free(self) -> int:
        return self.limit - sum(self.spent.values()) - sum(n for _, n in self.pending.values())

    def reserve(self, run: str, project: str, amount: int) -> bool:
        if not run or not project or type(amount) is not int or amount < 0:
            raise ValueError("invalid reservation")
        if run in self.pending or run in self.settled or amount > self.free:
            return False
        self.pending[run] = (project, amount)
        return True

    def reconcile(self, run: str, actual: int) -> bool:
        project, reserved = self.pending[run]
        if type(actual) is not int or actual < 0:
            raise ValueError("invalid actual amount")
        if actual > reserved + self.free:
            return False
        self.spent[project] += actual
        del self.pending[run]
        self.settled.add(run)
        return True


def forecast(samples: list[int], horizon: int) -> float:
    if not samples or horizon < 0 or any(n < 0 for n in samples):
        raise ValueError("invalid forecast inputs")
    return sum(samples) / len(samples) * horizon


def anomaly(samples: list[int], latest: int) -> bool:
    return latest > 2 * forecast(samples, 1)


def economics(options: dict[str, tuple[int, float, int]]) -> dict[str, dict[str, float]]:
    results = {}
    for name, (inference, quality, operating) in options.items():
        if inference < 0 or operating < 0 or not 0 < quality <= 1:
            raise ValueError("invalid option inputs")
        results[name] = {"cost_per_quality_point": inference / quality,
                         "total_cost": inference + operating}
    return results


def demo() -> dict[str, object]:
    signals = threat_signals(4, 2)
    sample_registry = registry({"sample-cpu": 2, "sample-accelerator": 1})
    samples = queue_simulation([1, 6, 0], sample_registry["slots"])
    budget = Budget(100)
    tokens = estimate_tokens("Synthetic document to summarize")
    quote = estimate_cost(tokens, 6, "sample-v1")
    assert budget.reserve("run-fixture", "sample-org", quote)
    assert budget.reconcile("run-fixture", quote - 5)
    budget_report = {"charged_by_project": dict(budget.spent), "remaining": budget.free}
    options = economics({"sample-a": (20, .8, 15), "sample-b": (25, .9, 8)})
    return {
        "089": signals,
        "090": redact({"name": "Synthetic Person", "label": "demo"}, {"name"}),
        "091": credential_metadata("ref-fixture-01", "model"),
        "092": [{"component": "demo-parser", "version": "0.1-demo", "mock": True}],
        "093": allowed("owner", "inspect_sample"),
        "094": sha256(b"synthetic artifact").hexdigest(),
        "095": {"viewer_review_denied": not allowed("viewer", "review_incident"),
                "unknown_denied": not allowed("missing", "inspect_sample")},
        "096": [incident(signal, i) for i, signal in enumerate(signals, 1)],
        "097": sample_registry, "098": samples, "099": sample_registry["slots"],
        "100": [s["waiting"] for s in samples],
        "101": [s["health"] for s in samples],
        "102": max(s["utilization"] for s in samples),
        "103": max(s["waiting"] for s in samples),
        "104": {"slots_for_peak_without_backlog": max(s["arrivals"] for s in samples)},
        "105": tokens, "106": {"version": "sample-v1", "quote": quote},
        "107": budget_report["charged_by_project"], "108": budget_report,
        "109": forecast([20, 24, 22], 7), "110": anomaly([20, 24, 22], 56),
        "111": {k: v["cost_per_quality_point"] for k, v in options.items()},
        "112": {k: v["total_cost"] for k, v in options.items()},
        "synthetic_only": True, "real_provider_spend": 0,
    }
