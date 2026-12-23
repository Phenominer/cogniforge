import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from gateway import init_db, connect
from platform_modules import regression_store
from platform_modules.workflow_eval import dataset
from eval_report import render_report


class EvalReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "test.sqlite"
        init_db(self.db)
        cases = dataset()
        baseline = [{"id":"known","retrieved":["returns-v1"],"answer":cases[0]["expected"],"citations":["returns-v1"]},
                    {"id":"unknown","retrieved":["shipping-v1"],"answer":None,"citations":[]}]
        candidate = [dict(baseline[0], answer="not-supported-private-answer"), baseline[1]]
        with connect(self.db) as db:
            regression_store.register(db, "Returns", cases)
            self.baseline = regression_store.record(db, "Returns", 1, "baseline", baseline)["run_id"]
            self.candidate = regression_store.record(db, "Returns", 1, "candidate", candidate)["run_id"]
            regression_store.register(db, "Other", cases)
            regression_store.record(db, "Other", 1, "other-dataset", baseline)
            regression_store.register(db, "Returns", list(reversed(cases)))
            self.other_version = regression_store.record(db, "Returns", 2, "revision-2", baseline)["run_id"]

    def test_report_is_read_only_and_contains_selected_comparison(self):
        before = hashlib.sha256(self.db.read_bytes()).digest()
        report = render_report(self.db, self.baseline, self.candidate)
        self.assertEqual(before, hashlib.sha256(self.db.read_bytes()).digest())
        for text in ("100%", "50%", "-50 pp", "BLOCKED", "known", "baseline", "candidate", "revision-2"):
            self.assertIn(text, report)
        for text in ("not-supported-private-answer", "returns-v1", "shipping-v1",
                     "returns allowed within 14 days", "other-dataset", "<script"):
            self.assertNotIn(text, report)

    def test_good_and_cross_version(self):
        self.assertIn("ELIGIBLE", render_report(self.db, self.baseline, self.baseline))
        with self.assertRaisesRegex(ValueError, "identical immutable"):
            render_report(self.db, self.baseline, self.other_version)

    def test_cli_export_and_no_overwrite(self):
        output = Path(self.tmp.name) / "report.html"
        args = [sys.executable, "eval_report.py", "--db", str(self.db), self.baseline,
                self.candidate, "--output", str(output)]
        self.assertEqual(subprocess.run(args, capture_output=True).returncode, 0)
        actual = output.read_bytes()
        self.assertIn(b"BLOCKED", actual)
        self.assertEqual(subprocess.run(args, capture_output=True).returncode, 2)
        self.assertEqual(actual, output.read_bytes())
        missing = Path(self.tmp.name) / "missing.sqlite"
        bad = [sys.executable, "eval_report.py", "--db", str(missing), self.baseline,
               self.candidate, "--output", str(output.with_name("missing.html"))]
        self.assertEqual(subprocess.run(bad,capture_output=True).returncode, 2)
        self.assertFalse(missing.exists())
        self.assertFalse(output.with_name("missing.html").exists())
