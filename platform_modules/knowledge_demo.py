"""Closed synthetic demonstration of modules 02–06 with temporary persistence."""
import tempfile
from contextlib import closing
import sqlite3
from pathlib import Path
import knowledge
def demo():
    from gateway import connect, create_key, estimate
    with tempfile.TemporaryDirectory() as td:
        root=Path(td)
        dbpath=root/"lab.sqlite"
        key_id,_=create_key(dbpath,"Synthetic lab")
        other_id,_=create_key(dbpath,"Synthetic ungranted")
        fixture=root/"fixture.sqlite"
        with closing(sqlite3.connect(fixture)) as conn, conn:
            conn.execute("CREATE TABLE courses(id INTEGER PRIMARY KEY, department TEXT)")
        csvfile=root/"fixture.csv"
        csvfile.write_text("course_id,department\n1,Computing\n",encoding="utf-8")
        with connect(dbpath) as db:
            schema=knowledge.catalog_snapshot(db,"Courses",fixture)
            discovery=knowledge.discover_file(db,"Courses CSV",csvfile)
            first=knowledge.ingest(db,"Synthetic Policy","The refund period is fourteen days.")
            duplicate=knowledge.ingest(db,"Synthetic Policy","The refund period is fourteen days.")
            knowledge.grant(db,key_id,first["source_id"])
            retrieved=knowledge.retrieve(db,key_id,"refund period")
            unauthorized=knowledge.retrieve(db,other_id,"refund period")
            budget=knowledge.budget(4,120,retrieved,estimate,512)
            refs=[{k:v for k,v in item.items() if k!="content"} for item in budget["selected"]]
            return {"02":{"schema":schema,"file_discovery":discovery},"03":{"ingestion":first,"repeat":duplicate},
                    "04":{"vector_version":knowledge.VECTOR_VERSION,"dimension":len(knowledge.vector("refund period")),"type":"deterministic feature hashing"},
                    "05":{"selected":refs,"ungranted_count":len(unauthorized)},
                    "06":{k:v for k,v in budget.items() if k!="selected"}}
