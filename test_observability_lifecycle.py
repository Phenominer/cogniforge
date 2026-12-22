import json
import unittest

from platform_modules.observability_lifecycle import (
    Span, LocalLifecycle, adaptation_metadata, compare_replay, demo,
    detect_anomaly, slo_alert, spec_from_json, structured_event, summarize_trace,
    validate_spec,
)


class ObservabilityLifecycleTest(unittest.TestCase):
    def config(self):
        return {"name": "demo", "revision": 1, "environment": "dev",
                "extensions": ["model.fixture"], "max_tokens": 256}

    def test_fixture_replay(self):
        result = demo()
        self.assertEqual(result["trace"]["possible_causes"], [
            {"span": "2", "component": "retriever", "code": "timeout"}])
        self.assertTrue(result["replay"]["failure_resolved"])
        self.assertEqual(result["replay"]["latency_delta_ms"], -130)
        self.assertFalse(result["replay"]["automatic_remediation"])
        self.assertTrue(result["anomaly"]["alert"])
        self.assertTrue(result["slo"]["latency_breach"])
        self.assertTrue(result["slo"]["error_breach"])
        self.assertIsNone(result["staging_active"])
        self.assertFalse(result["release_blocked"]["released"])
        self.assertEqual(result["active_config"]["revision"], 1)
        self.assertEqual(json.dumps(result), json.dumps(demo()))

    def test_bad_trace(self):
        for spans in [
            [Span("1", None, "gateway", 0, 10), Span("2", "3", "retriever", 1, 3)],
            [Span("1", None, "gateway", 0, 10), Span("2", "2", "retriever", 1, 3)],
            [Span("1", None, "gateway", 0, 10), Span("2", "1", "model", 1, 30)],
            [Span("1", None, "gateway", float("nan"), 10)],
            [Span("1", None, "gateway", 0, 10), Span("1", "1", "model", 1, 2)],
        ]:
            with self.subTest(spans=spans), self.assertRaises(ValueError):
                summarize_trace(spans)

    def test_no_false_causal_claim(self):
        x = summarize_trace([Span("1", None, "gateway", 0, 100, "error", "upstream_failure")])
        self.assertEqual(x["cause_status"], "unknown")
        self.assertFalse(x["possible_causes"])

    def test_allowlist_log(self):
        log = structured_event(Span("1", None, "gateway", 0, 2),
                               prompt="private text", api_key="secret")
        self.assertNotIn("private text", json.dumps(log))
        self.assertNotIn("secret", json.dumps(log))
        self.assertEqual(log["payload"], "[OMITTED]")
        with self.assertRaises(ValueError):
            structured_event(Span("arbitrary text", None, "gateway", 0, 1))

    def test_slo_boundaries(self):
        s = [{"latency_ms": 100, "failed": False}]
        self.assertFalse(slo_alert(s, 100, 0)["latency_breach"])
        self.assertFalse(detect_anomaly([1, 1, 1, 1, 1], 2)["alert"])
        with self.assertRaises(ValueError):
            detect_anomaly([1], 5)

    def test_strict_contract(self):
        cfg = self.config()
        self.assertEqual(spec_from_json(json.dumps(cfg)), cfg)
        for bad in [{**cfg, "environment": "production"},
                    {**cfg, "extensions": ["custom.py"]}, {**cfg, "max_tokens": True},
                    {**cfg, "extra": "anything"}, {**cfg, "revision": 0}]:
            with self.assertRaises(ValueError):
                validate_spec(bad)
        with self.assertRaises(ValueError):
            spec_from_json('{"name":"one","name":"two"}')

    def test_registry_isolation(self):
        life = LocalLifecycle()
        cfg = self.config()
        life.register(cfg)
        cfg["extensions"].append("policy.rules")
        self.assertFalse(life.release("dev", "demo", 1, tests_passed=1, reviewed=True)["released"])
        self.assertIsNone(life.active("dev", "demo"))
        self.assertTrue(life.release("dev", "demo", 1, tests_passed=True, reviewed=True)["released"])
        self.assertEqual(life.active("dev", "demo")["extensions"], ["model.fixture"])
        with self.assertRaises(ValueError):
            life.release("staging", "demo", 1, tests_passed=True, reviewed=True)
        life.register({**self.config(), "revision": 2})
        with self.assertRaises(ValueError):
            life.rollback("dev", "demo", 2)
        with self.assertRaises(ValueError):
            life.register(self.config())
        audit = life.audit()
        audit.clear()
        self.assertTrue(life.audit())

    def test_metadata_only(self):
        self.assertFalse(adaptation_metadata("demo-dataset", "demo-adapter", True)["trained"])
        with self.assertRaises(ValueError):
            adaptation_metadata("/tmp/artifact", "demo", True)


if __name__ == "__main__":
    unittest.main()
