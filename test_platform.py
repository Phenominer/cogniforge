import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from gateway import create_app, create_key
from platform_modules.catalog import manifest

class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=Path(self.tmp.name)/"main.sqlite"
        _,self.key=create_key(self.db,"lab")
        _,self.denied=create_key(self.db,"blocked",False)
        self.client=TestClient(create_app(self.db))
    def tearDown(self):
        self.client.close()
        self.tmp.cleanup()
    def test_manifest(self):
        data=manifest()
        self.assertEqual(len(data),16)
        self.assertEqual(sum(len(m["features"]) for m in data),128)
        self.assertTrue(all(f["status"] in {"working","partial","simulated","planned"} for m in data for f in m["features"]))
        self.assertEqual(self.client.get("/api/blueprint").json()["modules"],data)
    def test_knowledge_demo(self):
        r=self.client.post("/api/demo/knowledge",headers={"Authorization":"Bearer "+self.key})
        self.assertEqual(r.status_code,200)
        result=r.json()["result"]
        self.assertEqual(result["05"]["ungranted_count"],0)
        self.assertTrue(result["05"]["selected"])
        self.assertEqual(result["06"]["context_limit"],512)
    def test_demo_access(self):
        self.assertEqual(self.client.post("/api/demo/knowledge").status_code,401)
        self.assertEqual(self.client.post("/api/demo/knowledge",headers={"Authorization":"Bearer "+self.denied}).status_code,403)
        self.assertEqual(self.client.post("/api/demo/unknown",headers={"Authorization":"Bearer "+self.key}).status_code,404)
    def test_dashboard(self):
        self.assertIn("Connect data",self.client.get("/").text)
        page=self.client.get("/engineering")
        self.assertIn("Master engineering blueprint",page.text)
        self.assertIn("128 tracked capabilities",page.text)

    def test_all_registered_demos(self):
        for group in ("identity","knowledge","prompts","workflow","defense","lifecycle"):
            with self.subTest(group=group):
                r=self.client.post("/api/demo/"+group,headers={"Authorization":"Bearer "+self.key})
                self.assertEqual(r.status_code,200)
                self.assertEqual(r.json()["fixture"],"synthetic")
                self.assertTrue(r.json()["result"])
