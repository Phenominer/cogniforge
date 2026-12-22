"""Local synthetic trace analysis and dry-run lifecycle; never deploys or calls providers."""
from __future__ import annotations

from dataclasses import dataclass
from copy import deepcopy
import json
import math
from statistics import median

_COMPONENTS = {"gateway", "retriever", "model", "policy", "catalog"}
_STATES = {"ok", "error", "skipped"}
_CODES = {"none", "timeout", "missing_schema", "policy_denied", "upstream_failure", "unknown"}
_EXTENSIONS = {"retriever.fixture", "model.fixture", "policy.rules", "evaluator.assertions"}


@dataclass(frozen=True)
class Span:
    id: str
    parent: str | None
    component: str
    start_ms: float
    end_ms: float
    state: str = "ok"
    code: str = "none"
    estimated_tokens: int = 0


def _number(v):
    return type(v) in (int, float) and math.isfinite(v)


def _validate_spans(spans):
    spans = list(spans)
    index = {s.id: s for s in spans}
    if not spans or len(index) != len(spans) or sum(s.parent is None for s in spans) != 1:
        raise ValueError("one root and distinct span IDs required")
    for s in spans:
        if not isinstance(s.id, str) or not s.id or s.component not in _COMPONENTS or s.state not in _STATES or s.code not in _CODES:
            raise ValueError("invalid span metadata")
        if not _number(s.start_ms) or not _number(s.end_ms) or not 0 <= s.start_ms <= s.end_ms:
            raise ValueError("invalid span timing")
        if type(s.estimated_tokens) is not int or s.estimated_tokens < 0:
            raise ValueError("invalid token estimate")
        if s.state == "ok" and s.code != "none":
            raise ValueError("successful spans cannot have errors")
        seen = {s.id}
        child = s
        while child.parent is not None:
            if child.parent not in index or child.parent in seen:
                raise ValueError("unknown parent or cyclic trace")
            parent = index[child.parent]
            if not parent.start_ms <= child.start_ms <= child.end_ms <= parent.end_ms:
                raise ValueError("child duration outside parent")
            seen.add(parent.id)
            child = parent
    return spans, index


def summarize_trace(spans):
    spans, index = _validate_spans(spans)
    root = next(s for s in spans if s.parent is None)
    parents = {s.parent for s in spans}
    origin = [s for s in spans if s.state == "error" and s.code not in {"upstream_failure", "unknown", "none"}]
    origin = sorted(origin, key=lambda s: (s.start_ms, s.id))
    return {"latency_ms": root.end_ms - root.start_ms,
            "estimated_tokens": sum(s.estimated_tokens for s in spans if s.id not in parents),
            "failed": any(s.state == "error" for s in spans),
            "topology": sorted({(index[s.parent].component, s.component) for s in spans if s.parent}),
            "span_timings": [{"id": s.id, "component": s.component, "duration_ms": s.end_ms-s.start_ms,
                              "state": s.state} for s in spans],
            "possible_causes": [{"span": s.id, "component": s.component, "code": s.code} for s in origin],
            "cause_status": "candidate" if origin else ("unknown" if any(s.state == "error" for s in spans) else "no_failure")}


def structured_event(span, **untrusted_payload):
    """Allowlisted metadata only. Payload is deliberately dropped, not regex-scrubbed."""
    if span.component not in _COMPONENTS or span.state not in _STATES or span.code not in _CODES:
        raise ValueError("invalid event fields")
    # Correlate events in fixtures by a short numeric span ID; no user-provided strings.
    if not span.id.isascii() or not span.id.isdecimal() or len(span.id) > 8:
        raise ValueError("invalid event ID")
    return {"span_id": span.id, "component": span.component, "state": span.state, "code": span.code,
            "payload": "[OMITTED]"}


def detect_anomaly(history, current, relative_limit=2.0):
    if len(history) < 5 or any(not _number(v) or v < 0 for v in history) or not _number(current) or current < 0:
        raise ValueError("five valid baseline samples required")
    if not _number(relative_limit) or relative_limit <= 1:
        raise ValueError("threshold must exceed one")
    base = median(history)
    return {"baseline_median": base, "value": current, "alert": current > base * relative_limit,
            "threshold": relative_limit, "method": "median-ratio"}


def slo_alert(summaries, latency_slo_ms, error_rate_slo):
    if not summaries or not _number(latency_slo_ms) or latency_slo_ms <= 0 or not _number(error_rate_slo) or not 0 <= error_rate_slo <= 1:
        raise ValueError("invalid SLO")
    values = sorted(s["latency_ms"] for s in summaries)
    if any(not _number(v) or v < 0 for v in values) or any(type(s["failed"]) is not bool for s in summaries):
        raise ValueError("invalid metrics")
    p95 = values[math.ceil(0.95 * len(values)) - 1]
    rate = sum(s["failed"] for s in summaries) / len(summaries)
    return {"p95_ms": p95, "error_rate": rate, "latency_breach": p95 > latency_slo_ms, "error_breach": rate > error_rate_slo}


def compare_replay(before, after):
    a, b = summarize_trace(before), summarize_trace(after)
    return {"before": a, "after": b, "latency_delta_ms": b["latency_ms"] - a["latency_ms"],
            "failure_resolved": a["failed"] and not b["failed"], "automatic_remediation": False}


def validate_spec(spec):
    """Strict metadata-only service/editor JSON contract, with known schema and extensions."""
    fields = {"name", "revision", "environment", "extensions", "max_tokens"}
    if type(spec) is not dict or set(spec) != fields:
        raise ValueError("unexpected or missing service configuration fields")
    name = spec["name"]
    if type(name) is not str or not 1 <= len(name) <= 64 or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for c in name):
        raise ValueError("invalid service name")
    if type(spec["revision"]) is not int or spec["revision"] < 1 or spec["environment"] not in {"dev", "staging"}:
        raise ValueError("invalid revision or environment")
    ext = spec["extensions"]
    if type(ext) is not list or any(type(e) is not str or e not in _EXTENSIONS for e in ext) or len(set(ext)) != len(ext):
        raise ValueError("unrecognized or duplicate extension")
    if type(spec["max_tokens"]) is not int or not 1 <= spec["max_tokens"] <= 4096:
        raise ValueError("invalid token limit")
    return deepcopy(spec)


def spec_from_json(raw):
    def reject_duplicates(pairs):
        result = {}
        for key, val in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = val
        return result
    return validate_spec(json.loads(raw, object_pairs_hook=reject_duplicates))


class LocalLifecycle:
    """In-memory immutable config snapshots and simulated release/rollback, not CI/CD."""
    def __init__(self):
        self._versions = {}
        self._active = {}
        self._audit = []

    def register(self, spec):
        spec = validate_spec(spec)
        key = (spec["environment"], spec["name"], spec["revision"])
        if key in self._versions:
            raise ValueError("version already registered")
        self._versions[key] = spec
        self._audit.append({"event": "registered", "key": key})
        return deepcopy(spec)

    def release(self, env, name, revision, *, tests_passed, reviewed):
        key = (env, name, revision)
        if key not in self._versions:
            raise ValueError("unknown revision")
        if tests_passed is not True or reviewed is not True:
            self._audit.append({"event": "blocked", "key": key})
            return {"released": False, "mode": "simulation"}
        self._active[(env, name)] = revision
        self._audit.append({"event": "release_simulation", "key": key})
        return {"released": True, "mode": "simulation"}

    def rollback(self, env, name, revision):
        key = (env, name, revision)
        if not any(e["event"] == "release_simulation" and e["key"] == key for e in self._audit):
            raise ValueError("revision was never released in this environment")
        self._active[(env, name)] = revision
        self._audit.append({"event": "rollback_simulation", "key": key})
        return deepcopy(self._versions[key])

    def active(self, env, name):
        revision = self._active.get((env, name))
        return deepcopy(self._versions[(env, name, revision)]) if revision else None

    def audit(self):
        return deepcopy(self._audit)


def adaptation_metadata(dataset_id, adapter_id, evaluation_passed):
    if any(type(v) is not str or not v.isascii() or not v.replace("-", "").isalnum() or len(v)>64
           for v in (dataset_id, adapter_id)) or type(evaluation_passed) is not bool:
        raise ValueError("invalid artifact metadata")
    return {"dataset_id": dataset_id, "adapter_id": adapter_id, "evaluation_passed": evaluation_passed,
            "trained": False, "model_artifact_loaded": False}


def demo():
    before = [Span("1", None, "gateway", 0, 200, "error", "upstream_failure"),
              Span("2", "1", "retriever", 5, 180, "error", "timeout")]
    after = [Span("1", None, "gateway", 0, 70),
             Span("2", "1", "retriever", 5, 15),
             Span("3", "1", "model", 16, 68, estimated_tokens=12)]
    replay = compare_replay(before, after)
    life = LocalLifecycle()
    cfg = {"name": "fixture-service", "revision": 1, "environment": "dev",
           "extensions": ["retriever.fixture", "model.fixture"], "max_tokens": 256}
    life.register(spec_from_json(json.dumps(cfg)))
    life.release("dev", cfg["name"], 1, tests_passed=True, reviewed=True)
    life.register({**cfg, "revision": 2})
    denied = life.release("dev", cfg["name"], 2, tests_passed=False, reviewed=True)
    life.release("dev", cfg["name"], 2, tests_passed=True, reviewed=True)
    rolled = life.rollback("dev", cfg["name"], 1)
    return {"synthetic": True, "trace": replay["before"], "logs": [structured_event(s, prompt="omitted") for s in before],
            "anomaly": detect_anomaly([48, 50, 49, 52, 50], 200),
            "slo": slo_alert([replay["before"], replay["after"]], 100, .1), "replay": replay,
            "editor_contract": cfg, "release_blocked": denied, "active_config": rolled,
            "staging_active": life.active("staging", cfg["name"]), "governance_audit": life.audit(),
            "model_adaptation": adaptation_metadata("dataset-demo", "adapter-demo", False)}
