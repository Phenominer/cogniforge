import argparse
import re
import certifi
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import gateway
from platform_modules import connections
from platform_modules.connections import connectors, vault


def example_ca(exclude=None):
    from platform_modules.connections.certificates import parse
    for pem in re.findall(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
                          Path(certifi.where()).read_text(encoding="utf-8"), re.S):
        try:
            value = parse(pem)[0]
            if value != exclude:
                return value
        except ValueError:
            continue
    raise AssertionError("Missing CA fixture")


@unittest.skipUnless(sys.platform == "win32", "Requires Windows user DPAPI")
class VaultLifecycle(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.sqlite"
        gateway.register_org(self.path, "Synthetic")
        self.actor, key = gateway.create_key(self.path, "Viewer", False)
        self.client = TestClient(gateway.create_app(self.path))
        self.client.headers["Authorization"] = "Bearer " + key
        self.addCleanup(self.client.close)

    def configure(self, *args):
        parser = argparse.ArgumentParser()
        connections.setup(parser.add_subparsers(dest="cmd"))
        with gateway.connect(self.path) as db:
            connections.configure(db, parser.parse_args(args))

    def discover(self, revision=0):
        return self.client.post("/api/data/discover", json={"ref":"Synthetic","revision":revision})

    def test_protected_api(self):
        token = "synthetic-only-test-value"
        with patch("builtins.input", return_value="https://example.org/v1/models"), patch(
                "getpass.getpass", return_value=token):
            self.configure("secure-connect", "Synthetic", "AI")
        with gateway.connect(self.path) as db:
            row = db.execute("SELECT * FROM connections").fetchone()
            saved = vault.credential(db, "Synthetic")
            self.assertEqual(vault.unlock(row, saved), token)
            for change in ({"org":"other"}, {"location":"https://elsewhere.example/"}):
                with self.assertRaises(ValueError):
                    vault.unlock(dict(row, **change), saved)
        self.configure("data-access", "Synthetic", self.actor, "view")
        with patch.object(vault, "unlock") as unlock:
            self.assertEqual(self.discover().status_code, 403)
            unlock.assert_not_called()
        self.configure("data-access", "Synthetic", self.actor, "view", "discover")
        with patch.object(connectors, "remote", return_value={"data":[{"id":"sample"}]}) as remote:
            self.assertEqual(self.discover().status_code, 200)
            remote.assert_called_once_with("https://example.org/v1/models", token)
        with patch("getpass.getpass", return_value="replacement-test-token"):
            self.configure("rotate-credential", "Synthetic")
        with patch.object(connectors, "remote", side_effect=ValueError(token)) as remote:
            response = self.discover(1)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn(token, response.text)
            remote.assert_called_once_with("https://example.org/v1/models", "replacement-test-token")
        self.configure("disable-credential", "Synthetic")
        self.assertEqual(self.discover(1).status_code, 403)
        inventory = self.client.get("/api/data")
        self.assertEqual(inventory.json()[0]["protection"], "Disabled")
        for secret in (token,"replacement-test-token"):
            self.assertNotIn(secret, inventory.text)
            self.assertNotIn(secret.encode(), self.path.read_bytes())

    def test_ca_upload(self):
        with patch("builtins.input", side_effect=["db.example",""]), patch(
                "getpass.getpass", side_effect=["sample","reader","synthetic"]):
            self.configure("secure-connect", "Synthetic", "PostgreSQL")
        def post(operation, **extra):
            return self.client.post("/api/data/ca/" + operation, json=dict(ref="Synthetic", **extra))
        pem = example_ca()
        self.configure("data-access", "Synthetic", self.actor, "view", "discover")
        fp = post("preview", pem=pem).json()["fingerprint"]
        self.assertEqual(post("submit", pem=pem, fingerprint=fp).status_code, 200)
        self.assertTrue(self.client.get("/api/data").json()[0]["trust"]["own_upload"])
        other = example_ca(pem)
        other_fp = post("preview", pem=other).json()["fingerprint"]
        second, token = gateway.create_key(self.path, "Second", False)
        self.configure("data-access", "Synthetic", second, "view", "discover")
        with patch.dict(self.client.headers, {"Authorization":"Bearer " + token}):
            self.assertEqual(post("submit", pem=other, fingerprint=other_fp, replace_pending=fp).status_code, 400)
        self.assertEqual(post("submit", pem=other, fingerprint=other_fp, replace_pending=fp).status_code, 200)
        self.assertEqual(post("submit", pem=pem, fingerprint=fp, replace_pending=fp).status_code, 400)
        pem, fp = other, other_fp
        self.assertEqual(post("approve", fingerprint=fp).status_code, 403)
        self.assertEqual(post("save", pem=pem, fingerprint=fp).status_code, 403)
        self.configure("data-access", "Synthetic", self.actor, "view", "discover", "manage-ca")
        self.assertEqual(post("inspect", fingerprint=fp).json()["fingerprint"], fp)
        self.assertEqual(post("approve", fingerprint=fp).status_code, 200)
        self.assertEqual(post("reset", previous=fp).status_code, 200)
        self.assertEqual(post("preview", pem=pem + "-----BEGIN PRIVATE KEY-----").status_code, 400)
        fingerprint = post("preview", pem=pem).json()["fingerprint"]
        self.assertEqual(post("save", pem=pem, fingerprint="incorrect").status_code, 400)
        self.assertEqual(post("save", pem=pem, fingerprint=fingerprint).status_code, 200)
        self.assertEqual(post("reset").status_code, 400)
        paths = []
        def inspect(kind, settings):
            path = Path(settings["sslrootcert"])
            self.assertEqual(path.read_bytes(), pem.encode())
            paths.append(path)
            return []
        with patch.object(connectors, "relational", side_effect=inspect):
            self.assertEqual(self.discover().status_code, 200)
        self.assertFalse(paths[0].exists())
        self.assertEqual(post("reset", previous=fingerprint).status_code, 200)
        path = self.path.with_suffix(".crt")
        path.write_text(pem)
        with patch("builtins.input", return_value="TRUST"):
            self.configure("set-ca", "Synthetic", str(path))
        self.assertEqual(self.client.get("/api/data").json()[0]["trust"]["fingerprint"], fingerprint)

    def test_protected_database(self):
        with patch("builtins.input", side_effect=["db.example",""]), patch(
                "getpass.getpass", side_effect=["database-name","db-reader","synthetic-password"]):
            self.configure("secure-connect", "Synthetic", "PostgreSQL")
        self.configure("data-access", "Synthetic", self.actor, "view", "discover")
        with patch.object(sys, "argv", ["gateway.py","--db",str(self.path),"test-connection","Synthetic"]), patch(
                "getpass.getpass", return_value=self.client.headers["Authorization"][7:]), patch(
                "platform_modules.connections.connectors.relational") as probe:
            gateway.main()
            self.assertTrue(probe.call_args.kwargs["test_only"])
            with patch("getpass.getpass",return_value="invalid"), self.assertRaises(SystemExit):
                gateway.main()
            probe.assert_called_once()
        with patch.object(connectors, "relational", return_value=[]) as read:
            self.assertEqual(self.discover().status_code, 200)
            self.assertEqual(read.call_args.args[1]["host"], "db.example")
        for item in ("synthetic-password","db-reader","database-name"):
            self.assertNotIn(item.encode(), self.path.read_bytes())
            self.assertNotIn(item, self.client.get("/api/data").text)


class DatabasePolicy(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows PostgreSQL adapter")
    def test_custom_ca_tls(self):
        import ssl
        with tempfile.TemporaryDirectory() as directory, patch("pg8000.dbapi.connect") as connect:
            root = Path(directory) / "test.crt"
            root.write_text(example_ca())
            settings = dict(host="db.example", port="25060", database="sample", user="reader",
                            password="synthetic", sslrootcert=str(root))
            connectors.relational("PostgreSQL", settings.copy())
            args = connect.call_args.kwargs
            self.assertEqual(args["host"], "db.example")
            self.assertEqual(args["port"], 25060)
            ctx = args["ssl_context"]
            self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(ctx.check_hostname)
            self.assertEqual(len(ctx.get_ca_certs()), 1)
            cursor = connect.return_value.cursor.return_value
            cursor.execute.assert_any_call("START TRANSACTION READ ONLY")
            connect.side_effect = ssl.SSLCertVerificationError("hostname mismatch")
            with self.assertRaises(ssl.SSLCertVerificationError):
                connectors.relational("PostgreSQL", settings.copy())
            self.assertEqual(connect.call_count, 2)

    def test_tls_options(self):
        settings = dict(host="db.example", user="reader", password="test", database="sample")
        for kind, driver in (("PostgreSQL","psycopg"), ("MySQL","pymysql")):
            with self.subTest(kind=kind):
                import types
                from unittest.mock import MagicMock
                connect = MagicMock()
                with patch.dict(sys.modules, {driver:types.SimpleNamespace(connect=connect)}):
                    connectors.relational(kind, settings.copy(), test_only=True)
                    connect.return_value.cursor.return_value.execute.assert_not_called()
                    connect.return_value.close.assert_called_once()
                    connectors.relational(kind, settings.copy())
                options = connect.call_args.kwargs
                if kind == "PostgreSQL":
                    self.assertEqual(options["sslmode"], "verify-full")
                else:
                    self.assertTrue(options["ssl_verify_identity"] and options["ssl_verify_cert"])
                cursor = connect.return_value.cursor.return_value
                self.assertEqual(cursor.execute.call_args_list[0].args[0], "START TRANSACTION READ ONLY")
