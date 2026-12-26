import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import gateway
from platform_modules.identity import store
from platform_modules.orchestration.providers import ADAPTERS


class LocalRelationships(unittest.TestCase):
    def test_selected_keys_only(self):
        from platform_modules.orchestration.entities import build
        fields = [dict(group="public.account_appeals", name="account_id"),
                  dict(group="public.accounts", name="id"),
                  dict(group="other.accounts", name="id")]
        def links(rows):
            return build(rows)["entities"][0]["links"]
        self.assertEqual(links(fields), [dict(target="public.accounts", relation="references via account_id → id")])
        self.assertFalse(links(fields[::2]))
        self.assertFalse(links(fields + [dict(group="public.account", name="id")]))


class Workspace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name)/"test.sqlite"
        gateway.register_org(self.db,"Test")
        self.c = TestClient(gateway.create_app(self.db))
        self.addCleanup(self.c.close)
        with gateway.connect(self.db) as db:
            code = store.bootstrap(db,"owner@example.org")
            db.execute("INSERT INTO connections VALUES('Catalog',(SELECT org_id FROM organization),'CSV','sample',NULL,0,?)",
                       (json.dumps(dict(revision=1,seen=1,fields={
                           "one":dict(group="People",name="Name",meaning="Contact",label="Internal"),
                           "two":dict(group="People",name="Secret",meaning="",label="Restricted")})),))
        self.owner = self.join("owner@example.org", code)

    def post(self,path,**body):
        return self.c.post("/api/"+path,json=body)

    def join(self,email,code):
        res = self.post("team/login",email=email,password="Testing-only-passphrase",code=code)
        self.assertEqual(res.status_code,200,res.text)
        auth = "Bearer "+res.json()["token"]
        self.c.headers["Authorization"]=auth
        return auth

    def test_roles(self):
        role = self.post("team/role",name="Knowledge editors",grants={"Catalog":["view","curate"]}).json()["id"]
        invite = self.post("team/invite",name="member@example.org",roles=[role]).json()
        member = self.join("member@example.org",invite["code"])
        self.assertEqual(self.c.get("/api/team").status_code,403)
        self.assertEqual(self.c.get("/api/data").json()[0]["rights"],["curate","view"])
        self.assertEqual(self.post("data/discover",ref="Catalog").status_code,403)
        self.assertEqual(self.post("team/login",email="member@example.org",password="Testing-only-passphrase",
                                   code=invite["code"]).status_code,401)
        self.c.headers["Authorization"]=self.owner
        self.post("team/role",id=role,name="Administrator",grants={"":["organization-admin"]})
        self.c.headers["Authorization"]=member
        self.assertEqual(self.c.get("/api/team").status_code,200)
        self.c.headers["Authorization"]=self.owner
        self.post("team/role",id=role,name="Revoked",grants={})
        self.c.headers["Authorization"]=member
        self.assertEqual(self.c.get("/api/team").status_code,403)
        self.assertEqual(self.c.get("/api/data").json(),[])
        self.c.headers["Authorization"]=self.owner
        self.post("team/update",id=invite["id"],active=False)
        self.c.headers["Authorization"]=member
        self.assertEqual(self.c.get("/api/data").status_code,401)
        self.c.headers["Authorization"]=self.owner
        self.post("team/logout")
        self.assertEqual(self.c.get("/api/team").status_code,403)

    def test_local(self):
        spec = dict(ref="Catalog",selected=["one"])
        token = self.post("knowledge/preview",**spec).json()["approval"]
        draft = self.post("knowledge/build",**spec,approval=token)
        self.assertEqual(draft.status_code,200,draft.text)
        self.assertEqual(self.post("knowledge/build",**spec,approval=token).status_code,409)
        target = dict(ref="Catalog",id=draft.json()["id"])
        changed = {"entities":[{"name":"Directory","fields":[0],"meaning":"Contacts"}]}
        self.assertEqual(self.post("knowledge/edit",**target,proposal=changed).status_code,200)
        self.assertEqual(self.post("knowledge/publish",**target).status_code,409)
        self.assertEqual(self.post("knowledge/publish",**target,version=1).status_code,200)
        self.assertEqual(self.post("knowledge/edit",**target,proposal=changed,version=1).status_code,409)
        item = self.c.get("/api/knowledge").json()["builds"][0]
        self.assertEqual(item["status"],"published")
        self.assertEqual(item["result"]["entities"][0]["name"],"Directory")
        self.assertNotIn("Secret",str(item))
        with gateway.connect(self.db) as db:
            db.execute("UPDATE connections SET state=json_set(state,'$.revision',2)")
        self.assertFalse(self.c.get("/api/knowledge").json()["builds"])

    def test_inventory_and_consent(self):
        from platform_modules.connections import models
        state = models.snapshot(models.rows({"data":[dict(id="chat",context_window=8192,
            owned_by="Example",private="ignored")]}),{"fields":{"x":{"name":"chat"}},"revision":1})
        self.assertEqual(state["models"],[dict(id="chat",context_window=8192,owned_by="Example")])
        self.assertNotIn("fields",state)
        with gateway.connect(self.db) as db:
            db.execute("""INSERT INTO connections VALUES('Provider',(SELECT org_id FROM organization),
              'AI','https://example.org/v1/models',NULL,0,?)""",(json.dumps(state),))
            db.execute("INSERT INTO connection_credentials VALUES('Provider',1,?)",(b"dummy",))
        self.assertEqual(self.post("knowledge/model",ref="Provider",model="chat",adapter="Chat completions",
                                   prompt="Private instructions",output_limit=256).status_code,200)
        check = dict(ref="Provider",model="chat",credential=1,revision=2,version=1)
        with patch("platform_modules.connections.vault.unlock",return_value="test"), patch.object(
                ADAPTERS["Chat completions"],"generate",side_effect=RuntimeError("private")) as provider:
            self.assertEqual(self.post("knowledge/check",**check,confirm=False).status_code,400)
            self.assertEqual(self.post("knowledge/check",**dict(check,version=2),confirm=True).status_code,409)
            provider.assert_not_called()
            result = self.post("knowledge/check",**check,confirm=True)
            provider.assert_called_once()
            self.assertFalse(result.json()["ok"])
            self.assertNotIn("private",result.text)
            self.assertNotIn("Private instructions",str(provider.call_args))

    def test_provider(self):
        with gateway.connect(self.db) as db:
            db.execute("""INSERT INTO connections VALUES('Provider',(SELECT org_id FROM organization),
              'AI','https://example.org/v1/models',NULL,0,?)""",(json.dumps({"fields":{"x":{"name":"test-model"}}}),))
            db.execute("INSERT INTO connection_credentials VALUES('Provider',1,?)",(b"dummy",))
        config = dict(ref="Provider",model="test-model",adapter="Chat completions",prompt="",output_limit=256)
        self.assertEqual(self.post("knowledge/model",**config).status_code,200)
        spec = dict(ref="Catalog",selected=["one"],provider="Provider")
        self.assertEqual(self.post("knowledge/preview",**spec).status_code,403)
        self.assertEqual(self.post("knowledge/exports",ref="Catalog",selected=["two"]).status_code,400)
        self.post("knowledge/exports",ref="Catalog",selected=["one"])
        token = self.post("knowledge/preview",**spec).json()["approval"]
        self.post("knowledge/model",**config)
        with patch("platform_modules.connections.vault.unlock",return_value="test"), patch.object(
                ADAPTERS[config["adapter"]],"generate",return_value=(
                    '{"entities":[{"name":"Contact","fields":[0]}]}',{"total_tokens":10})) as provider:
            self.assertEqual(self.post("knowledge/build",**spec,approval=token).status_code,409)
            provider.assert_not_called()
            token = self.post("knowledge/preview",**spec).json()["approval"]
            result = self.post("knowledge/build",**spec,approval=token)
            self.assertEqual(result.status_code,200,result.text)
            self.assertNotIn("Secret",str(provider.call_args))
            provider.assert_called_once()
