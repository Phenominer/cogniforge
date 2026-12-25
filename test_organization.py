import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from gateway import create_app, create_key, register_org, revoke_key, MODEL


class OrganizationTests(unittest.TestCase):
    def test_registration_and_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            a, b = [Path(folder) / name for name in ("a.db", "b.db")]
            kid, key = create_key(a, "one")
            headers = {"Authorization": "Bearer " + key}
            route = "/api/organization"
            with TestClient(create_app(a)) as client:
                self.assertEqual(client.get(route).status_code, 401)
                self.assertEqual(client.get(route, headers=headers).status_code, 404)
            for name in (" ", "a\nb", "x"*101):
                with self.assertRaises(ValueError):
                    register_org(a, name)
            oid = register_org(a, " College ")
            with self.assertRaises(ValueError):
                register_org(a, "Company")
            self.assertNotEqual(register_org(b, "Company"), oid)
            with TestClient(create_app(b)) as other:
                self.assertEqual(other.get(route, headers=headers).status_code, 401)
            with TestClient(create_app(a)) as client:
                second = create_key(a, "two")[1]
                body = {"model": MODEL, "messages": [{"role": "user", "content": "hello"}]}
                for token in (key, second):
                    response = client.post("/v1/chat/completions", json=body,
                                           headers={"Authorization": "Bearer " + token})
                    self.assertEqual(response.status_code, 200)
                self.assertEqual(client.get(route, headers=headers).json(),
                                 {"name": "College", "org_id": oid, "key_runs": 1})
                revoke_key(a, kid)
                self.assertEqual(client.get(route, headers=headers).status_code, 401)
