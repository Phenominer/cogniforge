import json
import unittest
from platform_modules.workflow_eval import (
    Step, run_fixture, dataset, evaluate_case, compare_versions, demo,
)


class WorkflowTests(unittest.TestCase):
    def test_pending_human(self):
        run = run_fixture(10)
        self.assertEqual(run["status"], "awaiting_approval")
        self.assertEqual(run["checkpoint"]["next_step"], "approval")
        self.assertEqual(run["calls"], 2)
        self.assertFalse(run["external_effects"])

    def test_simulated_approval(self):
        result = run_fixture(10, approved=True)
        self.assertEqual(result["result"], "eligible for human review")
        self.assertEqual(result["status"], "completed")
        self.assertFalse(result["external_effects"])

    def test_branches(self):
        self.assertEqual(run_fixture(21)["result"], "not eligible")
        self.assertEqual(run_fixture(None)["result"], "clarify request")

    def test_permissions(self):
        result = run_fixture(10, permissions=("fixture.read",))
        self.assertEqual(result["reason"], "tool_permission")
        self.assertEqual(result["calls"], 1)

    def test_step_and_call_budgets(self):
        self.assertEqual(run_fixture(10, max_steps=1)["reason"], "step_budget")
        self.assertEqual(run_fixture(10, max_calls=0)["reason"], "call_budget")

    def test_bad_graph(self):
        for graph in [
            (Step("a", "lookup", "a"),),
            (Step("a", "unknown"),),
            (Step("a", "review", "none"),),
            (Step("a", "lookup"), Step("a", "review")),
        ]:
            with self.assertRaises(ValueError):
                run_fixture(10, graph=graph)

    def test_bad_input(self):
        for days in [True, "10", 10.0]:
            with self.assertRaises(ValueError):
                run_fixture(days)

    def test_fresh_runs(self):
        first = run_fixture(10)
        first["trace"].clear()
        self.assertEqual(run_fixture(10)["calls"], 2)
        self.assertEqual(len(run_fixture(10)["trace"]), 2)


class EvaluationTests(unittest.TestCase):
    def test_precision_recall(self):
        case = dataset()[0]
        metrics = evaluate_case(case, ["returns-v1", "shipping-v1"],
                                case["expected"], ["returns-v1"])
        self.assertEqual(metrics["precision"], .5)
        self.assertEqual(metrics["recall"], 1)
        self.assertTrue(metrics["pass"])

    def test_unauthorized_evidence(self):
        metrics = evaluate_case(dataset()[1], ["private-v1"],
                                "returns allowed within 14 days", ["private-v1"])
        self.assertEqual(metrics["first_failed_check"], "authorization")
        self.assertFalse(metrics["pass"])
        self.assertEqual(metrics["unauthorized_ids"], ["private-v1"])

    def test_abstention(self):
        metrics = evaluate_case(dataset()[1], [], None, [])
        self.assertTrue(metrics["pass"])
        self.assertIsNone(metrics["recall"])
        self.assertIsNone(metrics["precision"])

    def test_citation(self):
        case = dataset()[0]
        self.assertFalse(evaluate_case(case, ["returns-v1"], case["expected"], ["shipping-v1"])["citation_ok"])
        self.assertFalse(evaluate_case(case, ["returns-v1"], case["expected"], [])["citation_ok"])

    def test_regression(self):
        report = demo()["evaluation"]["regression"]
        self.assertEqual(report["baseline_pass_rate"], 1.0)
        self.assertEqual(report["candidate_pass_rate"], .5)
        self.assertEqual(report["regressed_cases"], ["known"])
        with self.assertRaises(ValueError):
            compare_versions([], [])
        with self.assertRaises(ValueError):
            compare_versions([{"id": "x", "pass": True}], [])

    def test_json_and_determinism(self):
        self.assertEqual(json.dumps(demo(), sort_keys=True), json.dumps(demo(), sort_keys=True))


if __name__ == "__main__":
    unittest.main()
