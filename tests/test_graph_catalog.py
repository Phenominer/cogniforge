import json
import sqlite3
import unittest

from platform_modules.orchestration import api, catalog


class Catalog(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute("CREATE TABLE connections(ref TEXT PRIMARY KEY, org, kind, state)")
        api.init(self.db)
        self.fields = {str(i): dict(group="schema.people", name=f"field_{i}", meaning="",
                                    label="Internal") for i in range(2000)}
        self.fields["0"].update(meaning="Member number", label="Public")
        self.fields["1"].update(meaning="PRIVATE NOTE")
        for i, label in enumerate([None, "Restricted", "Confidential"], 1997):
            self.fields[str(i)].update(label=label, name=f"BLOCKED{i}")
        self.save()

    def save(self, revision=1):
        state = dict(fields=self.fields, seen=1, revision=revision, samples=["RAW"])
        self.db.execute("INSERT OR REPLACE INTO connections VALUES('s','o','PostgreSQL',?)",
                        (json.dumps(state),))

    def publish(self, build, groups, status="published"):
        entities = [dict(name=name, fields=list(indices), meaning="People directory", links=[])
                    for name, indices in groups]
        for target in entities[1:]:
            entities[0]["links"].append(dict(target=target["name"], relation="joins"))
        self.db.execute("INSERT INTO entity_builds(id,ref,status,fields,selected,revision,result) VALUES(?,?,?,?,?,?,?)",
                        (build, "s", status, json.dumps(list(self.fields.values())),
                         json.dumps(list(self.fields)), 1, json.dumps(dict(entities=entities))))
        if status == "published":
            catalog.record(self.db, self.db.execute("SELECT * FROM connections").fetchone(),
                           self.db.execute("SELECT * FROM entity_builds WHERE id=?", (build,)).fetchone(), 2)

    def docs(self, limit=128):
        return catalog.documents(self.db, "o", "s", limit=limit, count_tokens=len,
                                 reviewed={catalog.digest(["a", t]) for t in
                                           ("Member number", "People directory", "joins")})

    def test_export(self):
        groups = [("People", [0]), ("Profiles", range(1, 1997)), ("Hidden", range(1997, 2000))]
        for status in ("draft", "rejected"):
            self.publish(status, groups, status)
            self.assertEqual(self.docs(), [])
        self.publish("a", groups)
        docs = self.docs()
        self.assertEqual(docs, self.docs())
        self.assertEqual([d["text"] for d in docs[:3]], [
            "People — People directory", "People joins Profiles", "People\nschema.people.field_0 — Member number"])
        self.assertEqual([r["key"] for d in docs for r in d["fields"]], list(map(str, range(1997))))
        self.assertTrue(all(len(d["text"]) <= 128 for d in docs))
        self.assertEqual(len({d["id"] for d in docs}), len(docs))
        for forbidden in ("PRIVATE NOTE", "BLOCKED", "Hidden", "RAW"):
            self.assertNotIn(forbidden, json.dumps(docs))
        with self.assertRaises(ValueError):
            self.docs(5)
        self.assertFalse(catalog.documents(self.db, "other", "s", count_tokens=len, limit=128))
        self.fields["0"]["label"] = "Restricted"
        self.save()
        self.assertFalse(self.docs())
        self.fields["0"]["label"] = "Public"
        self.save(2)
        self.assertFalse(self.docs())

    def test_lineage(self):
        self.publish("a", [("People", range(2000))])
        original = self.docs()[0]["entity"]
        self.publish("b", [("Members", range(2000))])
        self.assertEqual(self.docs()[0]["entity"], original)
        self.publish("c", [("Members", [0]), ("Other", range(1, 2000))])
        children = [d for d in self.docs() if d["kind"] == "entity"]
        self.assertEqual(len({original, *(d["entity"] for d in children)}), 3)
        self.assertTrue(all(d["parents"] == [original] for d in children))

    def test_ambiguous_names_rejected(self):
        from platform_modules.orchestration.entities import validate
        with self.assertRaises(ValueError):
            validate(dict(fields=[{}, {}], proposal=dict(entities=[
                dict(name="User", fields=[0]), dict(name=" user ", fields=[1])])))
