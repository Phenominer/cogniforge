import json
import unittest
from dataclasses import replace
from platform_modules.identity_policy import fixture, demo, Rule, MASK

class IdentityPolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy, self.record = fixture()

    def test_reader_projection(self):
        result = self.policy.project("campus", "teacher", "data.read", self.record)
        self.assertEqual(result, {"title": "Synthetic course", "feedback": MASK})

    def test_separate_use_permission(self):
        before = self.policy.simulate("campus", "teacher", "data.use", self.record)
        self.assertFalse(before["allowed"])
        self.policy.assign("campus", "admin", "teacher", "reviewer")
        self.assertEqual(self.policy.project("campus", "teacher", "data.use", self.record),
                         {"title": "Synthetic course"})

    def test_relationship_rule(self):
        self.policy.assign("campus", "admin", "student", "reviewer")
        self.assertFalse(self.policy.decide("campus", "student", "data.read", self.record).allowed)

    def test_department_rule(self):
        self.assertFalse(self.policy.decide("campus", "teacher", "data.read",
                                           replace(self.record, department="math")).allowed)

    def test_org_scope(self):
        self.assertFalse(self.policy.decide("other", "admin", "data.read", self.record).allowed)

    def test_admin_assigned_roles(self):
        with self.assertRaises(PermissionError):
            self.policy.assign("campus", "teacher", "teacher", "reviewer")
        self.policy.assign("campus", "admin", "teacher", "reviewer")
        self.assertEqual(self.policy.subjects[("campus", "teacher")].role, "reviewer")

    def test_deny_first(self):
        rules = self.policy.policies["campus"]
        self.policy.policies["campus"] = rules + (Rule("deny", "deny", "data.read", "courses", "reader"),)
        self.assertEqual(self.policy.decide("campus", "teacher", "data.read", self.record).reason,
                         "explicit deny")

    def test_metadata_only_simulation(self):
        info=json.dumps(self.policy.simulate("campus", "teacher", "data.read", self.record))
        self.assertNotIn("Synthetic course", info)
        self.assertNotIn("Synthetic private feedback", info)
        self.assertIn("feedback", info)

    def test_demo_serializable_repeatable(self):
        self.assertEqual(json.dumps(demo(), sort_keys=True), json.dumps(demo(), sort_keys=True))

if __name__ == "__main__":
    unittest.main()
