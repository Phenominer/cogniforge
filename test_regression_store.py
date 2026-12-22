import tempfile
import unittest
from pathlib import Path
from gateway import init_db,connect
from platform_modules import regression_store as r
from platform_modules.workflow_eval import dataset
class RegressionStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"lab.sqlite";init_db(self.path)
        self.cases=dataset()
        self.baseline=[{"id":"known","retrieved":["returns-v1"],"answer":self.cases[0]["expected"],"citations":["returns-v1"]},{"id":"unknown","retrieved":["shipping-v1"],"answer":None,"citations":[]}]
        self.candidate=[dict(self.baseline[0],retrieved=["shipping-v1"],answer="Incorrect fixture answer",citations=["shipping-v1"]),self.baseline[1]]
    def tearDown(self):self.tmp.cleanup()
    def test_version_and_reopen(self):
        with connect(self.path) as db:
            first=r.register(db,"test",self.cases);repeat=r.register(db,"test",self.cases)
        with connect(self.path) as db:
            second=r.register(db,"test",list(reversed(self.cases)))
            self.assertEqual(first["version"],1);self.assertFalse(repeat["changed"]);self.assertEqual(second["version"],2)
    def test_persisted_regression(self):
        with connect(self.path) as db:
            r.register(db,"test",self.cases)
            baseline=r.record(db,"test",1,"baseline",self.baseline);candidate=r.record(db,"test",1,"candidate",self.candidate)
        with connect(self.path) as db:
            comparison=r.compare(db,baseline["run_id"],candidate["run_id"])
            self.assertEqual(comparison["baseline_pass_rate"],1.0);self.assertEqual(comparison["candidate_pass_rate"],.5)
            self.assertFalse(comparison["eligible"]);self.assertEqual(comparison["regressed_cases"],["known"])
            self.assertEqual(len(r.history(db,"test")),2)
            self.assertNotIn("Incorrect fixture answer",str(db.execute("SELECT results_json FROM eval_runs").fetchall()[1][0]))
    def test_reject_missing_duplicate_and_cross_version(self):
        with connect(self.path) as db:
            r.register(db,"test",self.cases)
            for outputs in [self.baseline[:1],[self.baseline[0]]*2]:
                with self.assertRaises(ValueError):r.record(db,"test",1,"bad",outputs)
            one=r.record(db,"test",1,"one",self.baseline)
            r.register(db,"test",list(reversed(self.cases)))
            two=r.record(db,"test",2,"two",self.baseline)
            with self.assertRaises(ValueError):r.compare(db,one["run_id"],two["run_id"])
    def test_invalid_scope(self):
        bad=dataset();bad[0]["authorized"]=[]
        with connect(self.path) as db:
            with self.assertRaises(ValueError):r.register(db,"bad",bad)
    def test_clean_candidate_passes(self):
        with connect(self.path) as db:
            r.register(db,"test",self.cases)
            a=r.record(db,"test",1,"a",self.baseline);b=r.record(db,"test",1,"b",self.baseline)
            self.assertTrue(r.compare(db,a["run_id"],b["run_id"])["eligible"])
