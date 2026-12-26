import json
import sqlite3
import unittest
from unittest.mock import patch

import gateway
from tests import test_graph_search as graph
from platform_modules.intelligence import planner, postgres as pg, mysql
from platform_modules.orchestration.providers import ADAPTERS


class Plans(unittest.TestCase):
    def test_unrelated_schemas(self):
        for schema, entity, qty in [("orchard", "harvests", "weight"), ("lab", "experiments", "duration")]:
            name = schema + "." + entity
            fields = {
                name + "." + qty: "numeric",
                name + ".recorded_on": "date",
                name + ".category": "text",
            }
            plan = planner.local(f"Average {qty} for {entity} by category", fields)
            self.assertEqual(plan.measure, name + "." + qty)
            follow = planner.local("Break that down by month", fields, plan)
            self.assertEqual(follow.grain, "month")
            self.assertIn("date_trunc", pg.compile_plan(follow, fields, [])[0])
            self.assertIn("DATE_SUB", mysql.compile_plan(follow, fields, [])[0])

    def test_validation(self):
        fields = {"farm.plots.crop": "text", "farm.plots.size": "numeric"}
        with self.assertRaises(pg.Clarify):
            pg.compile_plan(pg.Plan(table="farm.other"), fields, [])
        with self.assertRaises(pg.Clarify):
            pg.compile_plan(pg.Plan(table="farm.plots", dimension="farm.plots.size;"), fields, [])
        plan = pg.Plan(table="farm.plots", filter_field="farm.plots.crop", equals="O'Brien")
        sql, params = pg.compile_plan(plan, fields, [])
        self.assertNotIn(plan.equals, sql)
        self.assertEqual(params, [plan.equals])
        with self.assertRaises(pg.Clarify):
            pg.validate([(1,)] * 101, plan)
        with self.assertRaises(pg.Clarify):
            pg.validate([(float("nan"),)], plan)


class Chat(unittest.TestCase):
    post = graph.GraphSearch.post
    join = graph.GraphSearch.join
    publish = graph.GraphSearch.publish
    save = graph.GraphSearch.save

    def setUp(self):
        graph.identity.Workspace.setUp(self)
        self.fields = {}
        for group, columns in {
            "library.books": {
                "pages": "integer",
                "genre": "text",
                "author_id": "integer",
                "published_at": "date",
                "token_hash": "text",
            },
            "library.authors": {"id": "integer", "region": "text"},
        }.items():
            for name, dtype in columns.items():
                self.fields[name] = dict(group=group, name=name, type=dtype, meaning="", label="Internal")
        self.save()
        self.publish()
        self.calls = []

        def transaction(snapshot, run):
            db = sqlite3.connect(":memory:")
            try:
                db.executescript("""ATTACH ':memory:' AS library;
                    CREATE TABLE library.books(pages integer,genre text,author_id integer);
                    INSERT INTO library.books VALUES(200,'Fiction',1),(250,'Fiction',1),(100,'Art',2);
                    CREATE TABLE library.authors(id integer, region text);
                    INSERT INTO library.authors VALUES(1,'North'),(2,'West');""")
                self.calls.append(True)
                return run(db.cursor())
            finally:
                db.close()

        self.enterContext(patch.object(pg, "transaction", side_effect=transaction))
        self.enterContext(
            patch.object(
                pg,
                "inspect",
                return_value=(["library.authors.id"], [("library.books.author_id", "library.authors.id")]),
            )
        )

    def ask(self, q, code=200, **kwargs):
        r = self.post("intelligence/ask", ref="Catalog", question=q, **kwargs)
        self.assertEqual(r.status_code, code, r.text)
        return r.json()

    def test_end_to_end(self):
        self.assertNotIn("token_hash", str(self.ask("Describe books")))
        self.assertIn("library.authors.id", str(self.ask("Show foreign keys")))
        first = self.ask("How many books?")
        self.assertEqual(first["rows"], [["3"]])
        second = self.ask("Break that down by genre", context=first["context"])
        self.assertEqual(second["rows"], [["Art", "1"], ["Fiction", "2"]])
        self.assertTrue(second["chart"])
        joined = self.ask("Sum pages for books by region")
        self.assertEqual(joined["rows"], [["North", "450"], ["West", "100"]])
        self.ask("Delete books", 422)
        self.ask("How many overdue books?", 422)
        self.ask("Define genre", 422)
        self.ask("How many books?", 409, context="invalid")
        self.publish()
        self.ask("By genre", 409, context=first["context"])

    def test_multiplicity(self):
        with patch.object(pg, "unique_column", return_value=False):
            result = self.ask(
                "Can an author have multiple books? Explain using the schema and verify against actual data."
            )
            self.assertEqual(result["rows"], [["library.books.author_id", "library.authors.id", "1"]])
            self.assertIn("Yes.", result["answer"])
            self.ask("Can a book have multiple authors?", 422)
            with patch.object(
                pg,
                "inspect",
                return_value=(
                    [],
                    [
                        ("library.books.author_id", "library.authors.id"),
                        ("library.books.editor_id", "library.authors.id"),
                    ],
                ),
            ):
                self.ask("Can an author have multiple books?", 422)

    def test_identifier_comparison(self):
        for q in (
            "what is the difference b/w bookId and authorid or uid",
            "library.books and library.authors",
        ):
            result = self.ask(q)
            self.assertIn("library.books.author_id references library.authors.id", result["answer"])
            self.assertNotIn("sql", result)

    def test_access(self):
        role = self.post("team/role", name="Reader", grants={"Catalog": ["view"]}).json()["id"]
        invite = self.post("team/invite", name="reader@example.org", roles=[role]).json()
        self.join("reader@example.org", invite["code"])
        self.ask("Count books", 403)
        self.assertFalse(self.calls)

    def test_remote_consent(self):
        with gateway.connect(self.db) as db:
            db.execute(
                """INSERT INTO connections VALUES('Provider',(SELECT org_id FROM organization),
              'AI','https://example.org/v1/models',NULL,0,?)""",
                (json.dumps({"fields": {"x": {"name": "chat"}}}),),
            )
            db.execute("INSERT INTO connection_credentials VALUES('Provider',1,?)", (b"dummy",))
        self.post(
            "knowledge/model",
            ref="Provider",
            model="chat",
            adapter="Chat completions",
            prompt="",
            output_limit=256,
        )
        self.post("knowledge/exports", ref="Catalog", selected=["genre", "token_hash"])
        with patch("platform_modules.connections.vault.unlock", return_value="dummy"), patch.object(
            ADAPTERS["Chat completions"], "generate", return_value=('{"table":"library.books"}', {})
        ) as send:
            preview = self.ask("Count books", provider="Provider")
            self.assertNotIn("token_hash", str(preview))
            self.assertNotIn("pages", str(preview))
            send.assert_not_called()
            args = dict(provider="Provider", approval=preview["approval"])
            self.assertEqual(self.ask("Count books", **args)["rows"], [["3"]])
            self.ask("Count books", 409, **args)
            send.assert_called_once()
            self.assertEqual(send.call_args.args[2], preview["preview"]["payload"])


class Sharing(unittest.TestCase):
    def test_independent_schema(self):
        from platform_modules.intelligence import workflow

        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            ATTACH ':memory:' AS studio;
            CREATE TABLE studio.artists(code integer);
            CREATE TABLE studio.projects(code integer, creator integer);
            CREATE TABLE studio.grants(target integer, receiver integer, creator integer,
                status text, accepted_at text, revoked_at text);
            INSERT INTO studio.artists VALUES (1),(2),(3);
            INSERT INTO studio.projects VALUES (10,1),(11,1),(21,2),(31,3);
            INSERT INTO studio.grants VALUES
              (10,21,2,'accepted','now',NULL),(11,21,2,'accepted','now',NULL),
              (10,31,3,'accepted','now',NULL),(21,31,3,'revoked','then','now');
        """)
        fields = {
            f"studio.{t}.{c}": dtype
            for t in ("artists", "projects", "grants")
            for _, c, dtype, *_ in db.execute(f"PRAGMA studio.table_info({t})")
        }
        links = [
            ("studio.projects.creator", "studio.artists.code"),
            ("studio.grants.target", "studio.projects.code"),
            ("studio.grants.receiver", "studio.projects.code"),
        ]

        def ask():
            return workflow.run(
                "Investigate artists, projects and grants. How many artists own multiple projects, shared projects or have access to projects they do not own?",
                pg,
                None,
                fields,
                None,
                lambda: None,
                lambda f: ([], []),
            )

        with patch.object(pg, "transaction", side_effect=lambda _, fn: fn(db.cursor())), patch.object(
            pg, "inspect", return_value=([], links)
        ):
            result = ask()
            self.assertTrue(result["chart"])
            self.assertEqual([r[-1] for r in result["rows"]], ["1", "1", "2"])
            db.execute("UPDATE studio.grants SET creator=1 WHERE receiver=21")
            with self.assertRaises(pg.Clarify):
                ask()
