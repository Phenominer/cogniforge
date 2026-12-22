import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from gateway import create_app, create_key, connect, MODEL
import knowledge as k

class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.path=self.root/"lab.sqlite"
        self.id,self.key=create_key(self.path,"Allowed")
        self.other_id,self.other_key=create_key(self.path,"Other")
        self.client=TestClient(create_app(self.path))
    def tearDown(self):
        self.client.close()
        self.tmp.cleanup()
    def chat(self,key,prompt,max_tokens=120):
        return self.client.post("/v1/chat/completions",headers={"Authorization":"Bearer "+key},json={
          "model":MODEL,"messages":[{"role":"user","content":prompt}],"max_tokens":max_tokens,"use_knowledge":True})
    def test_csv_cell_not_persisted_and_drift(self):
        path=self.root/"fixture.csv"
        path.write_text("course_id,department\nDEMO_PRIVATE_CELL_1,Computing\n",encoding="utf8")
        with connect(self.path) as db:
            first=k.discover_file(db,"Courses",path)
            self.assertEqual(first["metadata"]["columns"],["course_id","department"])
            self.assertEqual(first["metadata"]["row_count"],1)
            self.assertNotIn("DEMO_PRIVATE_CELL_1",str(first))
            self.assertNotIn("DEMO_PRIVATE_CELL_1",str(db.execute("SELECT schema_json FROM catalogs").fetchone()[0]))
            path.write_text("course_id,department\nCHANGED_CELL,Physics\n",encoding="utf8")
            second=k.discover_file(db,"Courses",path)
            self.assertFalse(second["schema_changed"])
            path.write_text("course_id,department,semester\nA,Computing,5\n",encoding="utf8")
            third=k.discover_file(db,"Courses",path)
            self.assertTrue(third["schema_changed"])
            self.assertEqual(third["revision"],2)
    def test_bad_csv_does_not_create_record(self):
        path=self.root/"bad.csv"
        path.write_text("a,b\na,b,c\n")
        with connect(self.path) as db:
            with self.assertRaises(ValueError):k.discover_file(db,"Bad",path)
            self.assertEqual(db.execute("SELECT count(*) FROM catalogs").fetchone()[0],0)
    def test_document_metadata_without_text(self):
        path=self.root/"policy.md"
        path.write_text("SYNTHETIC_PRIVATE_BODY")
        with connect(self.path) as db:
            result=k.discover_file(db,"Policy",path)
            self.assertEqual(result["metadata"]["format"],"md")
            self.assertNotIn("SYNTHETIC_PRIVATE_BODY",str(result))
    def test_ingestion_history_dedup_and_update(self):
        with connect(self.path) as db:
            first=k.ingest(db,"Policy","Refund window is fourteen days.")
            k.ingest(db,"Policy","Refund window is fourteen days.")
            k.ingest(db,"Policy","Refund window is seven days.","md")
            rows=db.execute("SELECT version,digest,format,chunks FROM ingestion_history ORDER BY version").fetchall()
            self.assertEqual([r["version"] for r in rows],[1,2])
            self.assertNotEqual(rows[0]["digest"],rows[1]["digest"])
            self.assertEqual(rows[1]["format"],"md")
            self.assertEqual(db.execute("SELECT count(*) FROM chunks WHERE source_id=?",(first["source_id"],)).fetchone()[0],1)
    def test_context_limits_are_independent_and_persisted(self):
        with connect(self.path) as db:
            db.execute("INSERT INTO app_limits VALUES(?,256)",(self.id,))
        self.assertEqual(self.chat(self.key,"a"*800,100).status_code,400)
        other=self.chat(self.other_key,"a"*800,100)
        self.assertEqual(other.status_code,200)
        self.assertEqual(other.json()["cogniforge"]["context"]["context_limit"],4096)
        ok=self.chat(self.key,"refund")
        ctx=ok.json()["cogniforge"]["context"]
        self.assertEqual(ctx["context_limit"],256)
        self.assertEqual(ctx["reserved_output"],120)
        self.assertEqual(ctx["remaining_estimate"]+ctx["retrieval_tokens_estimate"]+ctx["prompt_estimate"]+ctx["reserved_output"],256)
    def test_rank_explanations_and_trace_are_authorized_only(self):
        with connect(self.path) as db:
            source=k.ingest(db,"Policy","Refund review period is fourteen days.")["source_id"]
            k.grant(db,self.id,source)
        permitted=self.chat(self.key,"refund period").json()["cogniforge"]
        self.assertEqual(len(permitted["knowledge_sources"]),1)
        item=permitted["knowledge_sources"][0]
        self.assertEqual(item["ranking"]["lexical_overlap"],1)
        self.assertNotIn("content",item)
        self.assertEqual([s["name"] for s in permitted["stages"]],["authorization","retrieval","context","model","audit"])
        denied=self.chat(self.other_key,"refund period").json()["cogniforge"]
        self.assertEqual(denied["knowledge_sources"],[])
        self.assertEqual(denied["stages"][1]["candidates"],0)
        self.assertNotIn(source,str(denied))

if __name__=="__main__":unittest.main()
