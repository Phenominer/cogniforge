"""Create a synthetic catalog fixture. Never modifies an existing nonfixture database."""
import argparse
from contextlib import closing
import sqlite3
from pathlib import Path
p=Path(__file__).resolve().parent/"synthetic-campus.sqlite"
a=argparse.ArgumentParser();a.add_argument("--add-column",action="store_true");args=a.parse_args()
if not p.exists():
    with closing(sqlite3.connect(p)) as db, db:
        db.execute("CREATE TABLE synthetic_students(id INTEGER PRIMARY KEY, department TEXT NOT NULL)")
        db.execute("INSERT INTO synthetic_students VALUES(1,'synthetic-engineering')")
        db.execute("CREATE TABLE fixture_marker(name TEXT PRIMARY KEY)")
        db.execute("INSERT INTO fixture_marker VALUES('cogniforge-synthetic-v1')")
if args.add_column:
    with closing(sqlite3.connect(p)) as db, db:
        if db.execute("SELECT name FROM sqlite_schema WHERE name='fixture_marker'").fetchone() is None:
            raise SystemExit("Not a generated fixture; no changes made")
        if db.execute("SELECT name FROM fixture_marker WHERE name='cogniforge-synthetic-v1'").fetchone() is None:
            raise SystemExit("Not a generated fixture; no changes made")
        if not db.execute("SELECT name FROM pragma_table_info('synthetic_students') WHERE name='year'").fetchone():
            db.execute("ALTER TABLE synthetic_students ADD COLUMN year INTEGER")
print("Synthetic fixture ready:",p.name)
