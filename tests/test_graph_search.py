import json
import os
import unittest
from unittest.mock import patch

import gateway
from tests import test_identity_knowledge as identity
from platform_modules.orchestration.embedding import ROOT
from platform_modules.orchestration.graph_index import job
from fastapi.testclient import TestClient
from platform_modules.orchestration.providers import ADAPTERS


class GraphSearch(unittest.TestCase):
    post = identity.Workspace.post
    join = identity.Workspace.join

    def setUp(self):
        identity.Workspace.setUp(self)
        self.worker = self.c.app.state.graph_worker
        self.addCleanup(lambda: self.worker.close())
        self.fields = {
            "u": dict(group="users", name="id", meaning="Member identifier", label="Public"),
            "o": dict(group="organizations", name="id", meaning="Company identifier", label="Internal"),
            "mu": dict(group="memberships", name="user_id", meaning="", label="Internal"),
            "mo": dict(group="memberships", name="organization_id", meaning="", label="Internal"),
            "x": dict(group="private", name="Secret", meaning="NEVER", label="Restricted"),
        }
        self.save()
        self.publish()
        self.call("enable")
        self.review()

    def save(self):
        with gateway.connect(self.db) as db:
            db.execute("UPDATE connections SET kind='PostgreSQL',state=? WHERE ref='Catalog'",
                       (json.dumps(dict(revision=1, seen=1, fields=self.fields)),))

    def publish(self):
        spec = dict(ref="Catalog", selected=list(self.fields))
        token = self.post("knowledge/preview", **spec).json()["approval"]
        build = self.post("knowledge/build", **spec, approval=token).json()["id"]
        self.assertEqual(self.post("knowledge/publish", ref="Catalog", id=build).status_code, 200)

    def review(self):
        options = self.call("options")
        self.assertNotIn("NEVER", str(options))
        self.call("review", build=options["build"], reviewed=list(options["texts"]))

    def call(self, action, code=200, **kw):
        r = self.post("graph/"+action, ref="Catalog", **kw)
        self.assertEqual(r.status_code, code, r.text)
        return r.json()

    def index(self):
        self.worker.tick()
        status = self.call("status")
        self.assertFalse(status["pending"], status)
        return status["embedded"]

    @unittest.skipUnless((ROOT/"model.onnx").exists(), "Install BGE to run offline integration")
    def test_persistent_incremental_search(self):
        count = self.index()
        self.assertGreater(count, 0)
        overview = self.call("search", question="what is the schema of the db")
        self.assertIn("3 tables and 4 fields", overview["answer"][0]["text"])
        self.assertNotIn("private", str(overview))
        self.assertIn("memberships", overview["evidence"][0]["content"])
        query = "How are users connected to organizations?"
        result = self.call("search", question=query)
        self.assertEqual(len(result["answer"]), 2, result)
        self.assertNotIn("Secret", str(result))
        self.assertIn("organization_id", str(result["answer"]))
        self.assertFalse(self.call("search", question="weather forecasts")["answer"])
        self.worker.close()
        self.c = TestClient(gateway.create_app(self.db))
        self.addCleanup(self.c.close)
        self.c.headers["Authorization"] = self.owner
        self.worker = self.c.app.state.graph_worker
        self.assertEqual(self.index(), count)
        self.fields["u"]["meaning"] = "Subscriber identifier"
        self.save()
        self.call("search", 409, question=query)
        self.publish()
        self.review()
        self.assertEqual(self.index(), count+1)
        self.assertIn("Subscriber identifier", str(self.call("search", question="subscriber")))
        self.fields["u"]["label"] = "Restricted"
        self.save()
        self.call("search", 409, question=query)
        self.index()
        self.assertFalse(self.call("search", question=query)["evidence"])

    def test_revocation_and_backoff(self):
        with patch.object(self.worker, "sync", side_effect=ValueError):
            self.worker.tick()
        self.assertEqual(self.call("status")["error"], "ValueError")
        self.call("retry")
        self.assertFalse(self.call("status")["error"])
        role = self.post("team/role",name="View",grants={"Catalog":["view"]}).json()["id"]
        invite = self.post("team/invite",name="reader@example.org",roles=[role]).json()
        token = self.join("reader@example.org",invite["code"])
        self.call("retry",403)
        self.c.headers["Authorization"] = self.owner
        self.post("team/role",id=role,name="Revoked",grants={})
        self.c.headers["Authorization"] = token
        self.call("search",403,question="users")

    @unittest.skipUnless((ROOT/"model.onnx").exists(), "Install BGE to run offline integration")
    def test_replay_and_dimension_guard(self):
        count = self.index()
        with gateway.connect(self.db) as db:
            stale = job(db)
        self.call("review",build=self.call("options")["build"],reviewed=[])
        self.index()
        with patch.object(self.worker.model, "encode", side_effect=AssertionError):
            self.worker.sync(stale)
        self.assertFalse(self.call("search", question="How are users connected to organizations?")["answer"])
        self.call("retry")
        with patch.object(self.worker.factory, "dimension", 12):
            self.worker.tick()
        self.assertEqual(self.call("status")["error"], "ValueError")
        self.call("search",409,question="users")
        self.assertGreater(count,0)

    @unittest.skipUnless((ROOT/"model.onnx").exists(), "Install BGE to run offline integration")
    def test_scope_switch_and_recheck(self):
        from platform_modules.orchestration.retrieval import retrieve
        self.index()
        with gateway.connect(self.db) as db:
            db.execute("""INSERT INTO connections SELECT 'Other',org,kind,location,token_env,agent,state
                          FROM connections WHERE ref='Catalog'""")
        self.assertEqual(self.post("graph/search",ref="Other",question="users").status_code,409)
        self.assertEqual(self.post("graph/enable",ref="Other").status_code,409)
        def invalidate(*args):
            data = retrieve(*args)
            args[0].execute("UPDATE graph_index SET epoch=epoch+1")
            return data
        with patch("platform_modules.orchestration.graph_api.retrieve",side_effect=invalidate):
            self.call("search",409,question="users")
        self.call("disable")
        self.worker.tick()
        self.assertEqual(self.post("graph/enable",ref="Other").status_code,200)
        self.worker.tick()
        self.assertEqual(self.post("graph/search",ref="Other",question="users").json()["evidence"],[])
        self.call("search",409,question="users")

    @unittest.skipUnless((ROOT/"model.onnx").exists(), "Install BGE to run offline integration")
    @patch.dict(os.environ, COGNIFORGE_GRAPH_ANSWERS="1")
    def test_consent_and_quotes(self):
        self.index()
        with gateway.connect(self.db) as db:
            db.execute("""INSERT INTO connections VALUES('Provider',(SELECT org_id FROM organization),
              'AI','https://example.org/v1/models',NULL,0,?)""",(json.dumps({"fields":{"x":{"name":"chat"}}}),))
            db.execute("INSERT INTO connection_credentials VALUES('Provider',1,?)",(b"dummy",))
        self.post("knowledge/model",ref="Provider",model="chat",adapter="Chat completions",prompt="",output_limit=256)
        args = dict(question="How are users connected to organizations?",provider="Provider")
        self.call("preview",403,**args)
        self.post("knowledge/exports",ref="Catalog",selected=["u","o","mo","mu"])
        self.call("preview",400,question="users password",provider="Provider")
        preview = self.call("preview",**args)
        payload = preview["preview"]
        self.assertNotIn("Secret", str(payload))
        self.assertNotIn("NEVER", str(payload))
        excerpts = json.loads(payload["messages"][1]["content"])["excerpts"]
        key = next(iter(excerpts))
        reply = json.dumps([dict(citation=key,text=excerpts[key])])
        with patch("platform_modules.connections.vault.unlock",return_value="dummy"), patch.object(
                ADAPTERS["Chat completions"],"generate",return_value=(reply,{})) as send:
            self.call("answer",409,**args)
            send.assert_not_called()
            args["approval"] = preview["approval"]
            self.assertEqual(self.call("answer",**args)["answer"], json.loads(reply))
            self.assertEqual(send.call_args.args[2],payload)
            self.call("answer",409,**args)
            send.assert_called_once()
            args["approval"] = self.call("preview",**args)["approval"]
            send.return_value = ('[{"citation":"invalid","text":"made up"}]',{})
            self.assertFalse(self.call("answer",**args)["answer"])
