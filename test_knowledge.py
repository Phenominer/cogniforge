from contextlib import closing
import sqlite3,tempfile,unittest
from pathlib import Path
from fastapi.testclient import TestClient
from gateway import create_key,create_app,connect,MODEL
import knowledge as k

class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/"lab.sqlite"
        self.id,self.key=create_key(self.path,"Granted")
        self.other_id,self.other_key=create_key(self.path,"Unprivileged")
        self.client=TestClient(create_app(self.path))
    def tearDown(self):
        self.client.close();self.tmp.cleanup()
    def ingest(self,name="Policies",text="The university refund period is fourteen days."):
        with connect(self.path) as db:return k.ingest(db,name,text)
    def grant(self,source):
        with connect(self.path) as db:k.grant(db,self.id,source)
    def chat(self,key,prompt="refund period",max_tokens=100):
        return self.client.post("/v1/chat/completions",headers={"Authorization":"Bearer "+key},json={"model":MODEL,"messages":[{"role":"user","content":prompt}],"use_knowledge":True,"max_tokens":max_tokens})
    def test_catalog_and_drift(self):
        src=Path(self.tmp.name)/"source.sqlite"
        with closing(sqlite3.connect(src)) as db, db:
            db.execute("CREATE TABLE staff(id INTEGER PRIMARY KEY,name TEXT)")
            db.execute("INSERT INTO staff VALUES(1,'SYNTHETIC_SECRET_ROW')")
        with connect(self.path) as db:
            first=k.catalog_snapshot(db,"staffdb",src)
            self.assertNotIn("SYNTHETIC_SECRET_ROW",str(first))
        with closing(sqlite3.connect(src)) as db, db:db.execute("ALTER TABLE staff ADD COLUMN dept TEXT")
        with connect(self.path) as db:
            second=k.catalog_snapshot(db,"staffdb",src)
            self.assertEqual(second["revision"],2);self.assertEqual(second["drift"]["changed_tables"],["staff"])
            self.assertEqual(k.catalog_snapshot(db,"staffdb",src)["revision"],2)
    def test_ingest_dedup_and_version(self):
        first=self.ingest();same=self.ingest(text=" The university refund period is fourteen days.  ")
        self.assertFalse(same["changed"]);self.assertEqual(first["source_id"],same["source_id"])
        updated=self.ingest(text="The university refund period is seven days.")
        self.assertEqual(updated["version"],2)
    def test_chunking_and_vector(self):
        src=self.ingest(text=" ".join("word"+str(i) for i in range(220)))
        self.assertEqual(src["chunks"],3)
        self.assertEqual(k.vector("refund policy"),k.vector("refund policy"))
        self.assertEqual(len(k.vector("refund")),64)
    def test_permission_before_retrieval(self):
        src=self.ingest();self.grant(src["source_id"])
        self.assertEqual(len(self.chat(self.key).json()["cogniforge"]["knowledge_sources"]),1)
        denied=self.chat(self.other_key).json()["cogniforge"]["knowledge_sources"]
        self.assertEqual(denied,[])
        self.assertNotIn("fourteen",self.chat(self.other_key).text)
    def test_update_fails_closed(self):
        src=self.ingest();self.grant(src["source_id"])
        self.ingest(text="Refund period is seven days.")
        self.assertEqual(self.chat(self.key).json()["cogniforge"]["knowledge_sources"],[])
    def test_revoke_source(self):
        src=self.ingest();self.grant(src["source_id"])
        with connect(self.path) as db:k.revoke(db,self.id,src["source_id"])
        self.assertEqual(self.chat(self.key).json()["cogniforge"]["knowledge_sources"],[])
    def test_budget(self):
        src=self.ingest(text=("refund period policy details "*100))
        self.grant(src["source_id"])
        result=self.chat(self.key,"refund "+("x"*8170),1024)
        self.assertEqual(result.status_code,200)
        ctx=result.json()["cogniforge"]["context"]
        self.assertGreaterEqual(ctx["remaining_estimate"],0)
        self.assertEqual(ctx["context_limit"],4096)
        # Use a deterministic policy-budget function to verify that over-budget evidence is skipped.
        packed=k.budget(4000,80,[{"content":"a"*200}],lambda t:(len(t)+3)//4)
        self.assertEqual(packed["selected"],[])
        self.assertEqual(packed["remaining_estimate"],16)
