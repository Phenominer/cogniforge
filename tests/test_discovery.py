import argparse
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import gateway
from platform_modules import connections
from platform_modules.connections import connectors


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "gateway.sqlite"
        self.file = Path(tmp.name) / "data.csv"
        self.file.write_text("Email,ID\nPRIVATE_CELL,1\n")
        gateway.register_org(self.path, "Preview")
        self.actor, self.key = gateway.create_key(self.path, "User", False)
        self.configure("add-connection", "Sales", "CSV", str(self.file))
        self.client = TestClient(gateway.create_app(self.path))
        self.client.headers["Authorization"] = "Bearer " + self.key
        self.addCleanup(self.client.close)

    def configure(self, *args):
        parser = argparse.ArgumentParser()
        connections.setup(parser.add_subparsers(dest="cmd"))
        with gateway.connect(self.path) as db:
            connections.configure(db, parser.parse_args(args))

    def run_action(self, action, rev=0, ref="Sales", **extra):
        return self.client.post("/api/data/" + action, json=dict(ref=ref, revision=rev, **extra))

    def source(self):
        return self.client.get("/api/data").json()[0]

    def test_access(self):
        self.assertEqual(self.client.get("/api/data").json(), [])
        self.assertEqual(self.run_action("discover").status_code, 403)
        self.configure("data-access", "Sales", self.actor, "view")
        self.assertNotIn(str(self.file), str(self.source()))
        self.assertEqual(self.run_action("discover").status_code, 403)
        self.assertEqual(self.run_action("approve").status_code, 403)
        self.assertEqual(self.run_action("approve-batch").status_code, 403)
        gateway.revoke_key(self.path, self.actor)
        self.assertEqual(self.client.get("/api/data").status_code, 401)

    def test_bulk_review(self):
        self.configure("data-access", "Sales", self.actor, "view", "discover", "review")
        rows = [("public.transaction_history", f"field_{i}", "text") for i in range(950)]
        rows.append(("public.transaction_history", "password", "text"))
        with patch("platform_modules.connections.vault.discover", return_value=rows):
            self.assertEqual(self.run_action("discover").status_code, 200)
        ids = list(self.source()["fields"])
        def submit(selection, revision=1):
            return self.run_action("approve-batch", revision, selected=selection, label="Internal").status_code
        self.assertEqual(submit(ids), 409)
        self.assertEqual(submit(ids[:-1], 0), 409)
        self.assertEqual(submit(ids[:-2]), 200)
        self.assertEqual(submit([ids[-2], ids[0]]), 409)
        fields = self.source()["fields"]
        self.assertEqual(sum(f["label"] == "Internal" for f in fields.values()), 949)
        self.assertIsNone(fields[ids[-2]]["label"])
        self.assertIsNone(fields[ids[-1]]["label"])

    def test_drift_and_steward(self):
        self.configure("data-access", "Sales", self.actor, "view", "discover", "review")
        self.configure("bind-plan", "Sales", "Daily")
        before = self.file.read_bytes()
        self.assertEqual(self.run_action("discover").status_code, 200)
        self.assertEqual(before, self.file.read_bytes())
        self.assertNotIn("PRIVATE_CELL", str(self.source()))
        self.assertEqual(self.run_action("discover", 1).status_code, 200)
        self.assertEqual(self.source()["revision"], 1)
        self.file.write_text("Email\n")
        self.run_action("discover", 1)
        state = self.source()
        self.assertEqual(state["plans"][0]["paused"], 1)
        self.assertEqual(state["revision"], 2)
        self.assertEqual(self.run_action("resolve", 2).status_code, 409)
        field = next(iter(state["fields"]))
        self.assertEqual(state["fields"][field]["suggested"], "Confidential")
        self.assertEqual(self.run_action("approve", 1, field=field, label="Public").status_code, 409)
        self.run_action("approve", 2, field=field, label="Restricted", meaning="Contact")
        self.run_action("resolve", 2)
        self.assertEqual(self.source()["plans"][0]["paused"], 0)
        self.file.write_text("ID, id \n")
        self.assertEqual(self.run_action("discover", 2).status_code, 422)
        self.assertEqual(self.source()["revision"], 2)

    def test_local_driver_detail(self):
        from platform_modules.connections.diagnostics import local_driver_detail
        detail = local_driver_detail(RuntimeError(
            "connection to db.example (192.0.2.1) failed: invalid response\n"
            "reader mydb a%2Bb a+b C:/sample.crt password=hiddenvalue"),
            dict(host="db.example", user="reader", database="mydb", password="a+b", sslrootcert="C:/sample.crt"))
        self.assertIn("invalid response", detail)
        for value in ("db.example","192.0.2.1","reader","mydb","a+b","a%2Bb","sample.crt","hiddenvalue"):
            self.assertNotIn(value, detail)

    def test_terminal_diagnostics(self):
        from platform_modules.connections.diagnostics import classify
        err = RuntimeError("server rejected request")
        err.sqlstate = "53300"
        self.assertEqual(classify(err)[0], "capacity")
        self.assertEqual(classify(RuntimeError("SSL connection reset by peer"))[0], "disconnected")
        self.assertEqual(classify(RuntimeError("no pg_hba.conf entry, SSL encryption"))[0], "network_policy")
        self.configure("data-access", "Sales", self.actor, "view", "discover")
        with patch.object(connections.api.vault, "discover",
                          side_effect=RuntimeError("certificate verify failed: private-test-value")):
            with self.assertLogs("uvicorn.error", level="WARNING") as logs:
                response = self.run_action("discover")
        self.assertEqual(response.status_code, 422)
        line = logs.output[0]
        self.assertIn("reason=tls_trust", line)
        self.assertIn(response.json()["detail"].split(".")[0], line)
        self.assertNotIn("private-test-value", line + response.text + str(self.source()))

    def test_agent(self):
        self.configure("add-connection", "Private", "SQLite", "@agent")
        self.configure("data-access", "Private", self.actor, "publish", "view")
        data = dict(ref="Private", rows=[["Staff","ID","INTEGER"]])
        self.assertEqual(self.run_action("publish", kind="CSV", **data).status_code, 403)
        self.assertEqual(self.run_action("publish", kind="SQLite", **data).status_code, 200)
        self.assertEqual(self.source()["revision"], 1)

    def test_sqlite_read_only(self):
        path = self.path.with_name("source.db")
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE staff(id INTEGER PRIMARY KEY)")
        db.close()
        before = path.read_bytes()
        self.assertEqual(connectors.read("SQLite", str(path)), [["staff","id","INTEGER PK1"]])
        self.assertEqual(before, path.read_bytes())

    @patch.object(connectors, "remote")
    def test_api_metadata(self, remote):
        url = "https://example.org/schema"
        remote.return_value = {"data":[{"id":"test-model","owner":"private"}]}
        self.assertEqual(connectors.read("AI", url), [["Models","test-model","model"]])
        remote.return_value = {"openapi":"3.1","paths":{"/read":{"get":{}}, "/write":{"post":{}}}}
        self.assertEqual(connectors.read("OpenAPI", url), [["Endpoints","/read","GET"]])
        with self.assertRaises(ValueError):
            connectors.read("AI", "http://example.org")
