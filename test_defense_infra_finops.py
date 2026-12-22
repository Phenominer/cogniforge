import json
import unittest

from platform_modules.defense_infra_finops import (
    Budget, allowed, anomaly, credential_metadata, demo, economics,
    estimate_cost, queue_simulation, redact,
)


class DefenseInfraFinOpsTest(unittest.TestCase):
    def test_defensive_controls(self):
        self.assertFalse(allowed("viewer", "review_incident"))
        self.assertFalse(allowed("owner", "run_external"))
        self.assertEqual(redact({"x": "synthetic", "y": "allowed"}, {"x"}),
                         {"x": "[REDACTED]", "y": "allowed"})
        with self.assertRaises(ValueError):
            credential_metadata("invalid reference", "model")

    def test_backlog_drains(self):
        self.assertEqual([s["waiting"] for s in queue_simulation([1, 6, 0], 3)], [0, 3, 0])
        with self.assertRaises(ValueError):
            queue_simulation([1], 0)

    def test_budget_never_overcommits(self):
        b = Budget(100)
        self.assertTrue(b.reserve("a", "p", 70))
        self.assertTrue(b.reserve("b", "q", 30))
        self.assertFalse(b.reconcile("a", 71))
        self.assertTrue(b.reconcile("a", 60))
        self.assertFalse(b.reserve("a", "p", 1))
        self.assertEqual(b.free, 10)
        self.assertEqual(dict(b.spent), {"p": 60})

    def test_pricing_and_forecast(self):
        self.assertNotEqual(estimate_cost(5, 2, "sample-v1"), estimate_cost(5, 2, "sample-v2"))
        self.assertFalse(anomaly([5, 5], 10))
        self.assertTrue(anomaly([5, 5], 11))
        self.assertEqual(economics({"x": (5, .5, 4)})["x"]["total_cost"], 9)

    def test_demo_complete_and_repeatable(self):
        d = demo()
        self.assertEqual(d, demo())
        self.assertTrue({f"{i:03d}" for i in range(89, 113)} <= set(d))
        self.assertEqual(d["real_provider_spend"], 0)
        json.dumps(d, allow_nan=False)
