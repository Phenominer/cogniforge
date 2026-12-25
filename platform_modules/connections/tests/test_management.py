import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import gateway
from platform_modules.connections import access, connectors, vault


@unittest.skipUnless(sys.platform == "win32", "Protected credential workflow requires DPAPI")
class ConnectionWorkspace(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.sqlite"
        gateway.register_org(self.path, "Local")
        self.actor, key = gateway.create_key(self.path, "DatabaseAdmin", False)
        self.client = TestClient(gateway.create_app(self.path))
        self.addCleanup(self.client.close)
        self.client.headers["Authorization"] = "Bearer " + key
        self.form = dict(ref="Main", kind="PostgreSQL", host="db.example", port=5432,
                         database="org_data", username="reader", secret="synthetic-private-value")

    def save(self, **changes):
        return self.client.post("/api/data/connections/save", json={**self.form, **changes})

    def test_login(self):
        with gateway.connect(self.path) as db:
            access.grant(db,self.actor,None,True)
        with patch.object(connectors,"relational") as driver:
            self.assertEqual(self.save().status_code,200)
            driver.assert_not_called()
            self.assertIsNone(self.source()["test"])
            self.assertIsNone(self.check()["failure"])
            self.assertTrue(driver.call_args.kwargs["test_only"])
            self.assertNotIn("fields",self.source())
            self.assertEqual(self.save(version=1, host="different.example").status_code,400)
            self.assertEqual(self.save(version=1, secret="replacement").status_code,200)
            self.assertIsNone(self.source()["test"])
            self.assertEqual(self.save(version=1).status_code,409)
        self.assertNotIn(self.form["secret"].encode(),self.path.read_bytes())

    def source(self):
        return self.client.get("/api/data").json()[0]

    def check(self):
        return self.client.post("/api/data/connections/test",json={"ref":"Main"}).json()

    def test_host_change(self):
        with gateway.connect(self.path) as db:
            access.grant(db,self.actor,None,True)
        self.assertEqual(self.save().status_code,200)
        change = dict(version=1,host="replica.example",port=25060,secret="fresh",
                      confirm_destination="replica.example:25060")
        self.assertEqual(self.save(**change).status_code,403)
        with patch.object(connectors,"relational"):
            self.check()
        with gateway.connect(self.path) as db:
            access.grant(db,self.actor,"Main",True,"manage-host")
            db.execute("INSERT INTO dependent_plans VALUES('Main','daily',0)")
        with patch.object(connectors,"relational") as driver:
            self.assertEqual(self.save(**change).status_code,200)
            driver.assert_not_called()
            source = self.source()
            self.assertIsNone(source["test"])
            self.assertEqual(source["plans"][0]["paused"],1)
            self.assertEqual(source["endpoint"],"replica.example:25060")
            self.check()
            self.assertEqual(driver.call_args.args[1]["password"],"fresh")
            self.assertEqual(driver.call_args.args[1]["host"],"replica.example")

    def test_cli_edit(self):
        from platform_modules.connections.cli import edit
        with gateway.connect(self.path) as db:
            access.grant(db,self.actor,None,True)
        self.assertEqual(self.save().status_code,200)
        with gateway.connect(self.path) as db:
            access.grant(db,self.actor,"Main",True,"manage-host")
        with patch("getpass.getpass",side_effect=[self.client.headers["Authorization"][7:],"new-test-password"]), patch(
                "builtins.input",side_effect=["replica.example","25060","sample","reader","SAVE"]), gateway.connect(self.path) as db:
            edit(db,"Main",gateway.digest)
        with patch.object(connectors,"relational") as driver:
            self.assertIsNone(self.check()["failure"])
            self.assertEqual(driver.call_args.args[1]["host"],"replica.example")
            self.assertEqual(driver.call_args.args[1]["password"],"new-test-password")

    def test_permissions(self):
        self.assertEqual(self.save().status_code,403)
        with gateway.connect(self.path) as db:
            access.grant(db,self.actor,None,True)
        self.assertEqual(self.save().status_code,200)
        with gateway.connect(self.path) as db:
            access.grant(db,self.actor,"Main",False)
            db.execute("DELETE FROM permissions WHERE action='discover'")
        self.assertEqual(self.save(version=1).status_code,403)
        with patch.object(vault,"unlock") as unlock:
            self.assertEqual(self.check()["detail"],"Access denied.")
            unlock.assert_not_called()
        self.assertIsNone(self.source()["endpoint"])

    def test_error_resolution(self):
        with gateway.connect(self.path) as db:
            access.grant(db,self.actor,None,True)
        self.assertEqual(self.save().status_code,200)
        with patch.object(connectors,"relational",side_effect=RuntimeError("database does not exist " + self.form["secret"])):
            self.assertEqual(self.check()["failure"]["reason"],"database")
        self.assertNotIn(self.form["secret"], str(self.source()))
        with patch.object(connectors,"relational"):
            self.check()
        self.assertIsNone(self.source()["test"]["failure"])

    def test_page_and_endpoint(self):
        self.assertEqual(self.client.get("/connections").status_code,200)
        with gateway.connect(self.path) as db:
            access.grant(db,self.actor,None,True)
        self.assertEqual(self.save(kind="AI",url="http://example.org").status_code,400)
        self.assertEqual(self.save(kind="AI",url="https://example.org/v1/models").status_code,200)
        with patch.object(connectors,"remote",return_value={"data":[]}) as remote:
            self.assertIsNone(self.check()["failure"])
            remote.assert_called_once()
        self.assertNotIn("fields",self.source())
