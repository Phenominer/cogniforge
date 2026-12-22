import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from gateway import create_app,create_key,revoke_key,connect,MODEL

class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.path=Path(self.folder.name)/"test.sqlite"
        self.keyid,self.key=create_key(self.path,"Lab")
        self.denyid,self.deny=create_key(self.path,"Restricted",False)
        self.client=TestClient(create_app(self.path))
    def tearDown(self):
        self.client.close()
        self.folder.cleanup()
    def req(self,key=None,**changes):
        body={"model":MODEL,"messages":[{"role":"user","content":"SECRET_SYNTHETIC_TEST"}],**changes}
        return self.client.post("/v1/chat/completions",json=body,headers={"Authorization":"Bearer "+(key or self.key)})
    def test_simulated_success(self):
        r=self.req()
        self.assertEqual(r.status_code,200)
        self.assertTrue(r.json()["cogniforge"]["usage_is_character_estimate"])
        self.assertEqual(r.json()["cogniforge"]["provider_cost"],0)
        self.assertNotIn("SECRET_SYNTHETIC_TEST",r.text)
    def test_invalid_key(self):
        self.assertEqual(self.req("not-a-key").status_code,401)
    def test_grant(self):
        self.assertEqual(self.req(self.deny).status_code,403)
        self.assertEqual(self.req(model="unknown").status_code,403)
        self.assertEqual(self.client.get("/v1/models",headers={"Authorization":"Bearer "+self.deny}).json()["data"],[])
    def test_revoked_next_request(self):
        self.assertEqual(self.req().status_code,200)
        self.assertTrue(revoke_key(self.path,self.keyid))
        self.assertEqual(self.req().status_code,401)
    def test_budget_and_unsupported(self):
        self.assertEqual(self.req(messages=[{"role":"user","content":"x"*8000}]*3).status_code,400)
        self.assertEqual(self.req(stream=True).status_code,400)
        self.assertEqual(self.req(tools=[]).status_code,400)
    def test_body_limit(self):
        self.assertEqual(self.client.post("/v1/chat/completions",content="x"*40000).status_code,413)
    def test_metadata_only(self):
        self.req()
        with connect(self.path) as db:
            row=dict(db.execute("SELECT * FROM runs").fetchone())
            saved=dict(db.execute("SELECT * FROM app_keys WHERE key_id=?",(self.keyid,)).fetchone())
        self.assertEqual(row["outcome"],"completed")
        self.assertNotIn("SECRET_SYNTHETIC_TEST",str(row))
        self.assertNotIn(self.key,str(saved))
    def test_ui(self):
        self.assertIn("LOCAL SIMULATION",self.client.get("/").text)
        self.assertEqual(self.client.get("/health").json()["outbound_model_calls"],False)

if __name__=="__main__":unittest.main()
