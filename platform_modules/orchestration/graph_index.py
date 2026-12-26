"""Single-process pilot. SQLite owns visibility, Qdrant owns vectors only."""
import json
import threading
import time
import uuid
from pathlib import Path

from . import catalog
from .embedding import BGE


def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS graph_index(
      singleton INTEGER PRIMARY KEY CHECK(singleton=1), org TEXT, ref TEXT, enabled INTEGER,
      epoch INTEGER DEFAULT 1, ready INTEGER DEFAULT 0, reviewed TEXT DEFAULT '[]',
      updated INTEGER DEFAULT 0, attempts INTEGER DEFAULT 0, due INTEGER DEFAULT 0,
      error TEXT DEFAULT '', model TEXT DEFAULT '', embedded INTEGER DEFAULT 0,
      changed INTEGER DEFAULT 0, lag INTEGER DEFAULT 0);
    CREATE VIRTUAL TABLE IF NOT EXISTS graph_keywords USING fts5(content, point UNINDEXED, doc UNINDEXED);
    CREATE TRIGGER IF NOT EXISTS graph_publish AFTER INSERT ON graph_publications BEGIN
      UPDATE graph_index SET epoch=epoch+1, reviewed='[]', due=0, attempts=0, changed=unixepoch()
      WHERE org=new.org AND ref=new.ref;
    END;
    CREATE TRIGGER IF NOT EXISTS graph_change AFTER UPDATE OF state,kind,org,ref ON connections BEGIN
      UPDATE graph_index SET epoch=epoch+1, due=0, attempts=0, changed=unixepoch()
      WHERE org=old.org AND ref=old.ref;
    END;
    CREATE TRIGGER IF NOT EXISTS graph_remove AFTER DELETE ON connections BEGIN
      UPDATE graph_index SET epoch=epoch+1, enabled=0, due=0, reviewed='[]', changed=unixepoch()
      WHERE org=old.org AND ref=old.ref;
    END;
    CREATE TRIGGER IF NOT EXISTS graph_unpublish AFTER UPDATE OF status,result ON entity_builds
    WHEN old.status='published' BEGIN
      UPDATE graph_index SET epoch=epoch+1, due=0, reviewed='[]', changed=unixepoch() WHERE ref=old.ref;
    END;
    CREATE TRIGGER IF NOT EXISTS graph_delete AFTER DELETE ON entity_builds BEGIN
      UPDATE graph_index SET epoch=epoch+1, due=0, reviewed='[]', changed=unixepoch() WHERE ref=old.ref;
    END;
    """)


def job(db):
    return db.execute("SELECT * FROM graph_index").fetchone()


def scope(row, version):
    return "graph_" + catalog.digest([row["org"], row["ref"], version])


def point(doc):
    return str(uuid.UUID(doc["id"][:32]))


class Worker:
    def __init__(self, path, connect, factory=BGE):
        self.path, self.connect, self.factory = path, connect, factory
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.client = self.model = None

    def run(self):
        while not self.stop.wait(2):
            try:
                self.tick()
            except Exception:
                # Database busy or temporarily unavailable. The durable job remains pending.
                continue

    def close(self):
        self.stop.set()
        with self.lock:
            if self.client:
                self.client.close()
                self.client = None

    def tick(self):
        with self.connect(self.path) as db:
            row = job(db)
            now = int(time.time())
            if not row or row["due"] > now:
                return
            if (row["ready"] == row["epoch"] and row["model"] == self.factory.version
                    and row["updated"] > now - 300 and (self.client or not row["enabled"])):
                return
        with self.lock:
            try:
                self.sync(row)
            except Exception as exc:
                with self.connect(self.path) as db:
                    db.execute("""UPDATE graph_index SET attempts=attempts+1,error=?,due=?
                                  WHERE epoch=?""", (type(exc).__name__, now + min(300, 2 ** min(9, row["attempts"]+1)),
                                                      row["epoch"]))

    def sync(self, row):
        from qdrant_client import QdrantClient, models
        with self.connect(self.path) as db:
            if job(db)["epoch"] != row["epoch"]:
                return
        if not self.client:
            self.client = QdrantClient(path=str(Path(self.path).resolve()) + ".vectors")
        name = scope(row, self.factory.version)
        docs = []
        if row["enabled"]:
            if not self.model:
                self.model = self.factory()
            with self.connect(self.path) as db:
                db.execute("BEGIN")
                docs = catalog.documents(db, row["org"], row["ref"], count_tokens=self.model.count,
                                         limit=self.model.limit, group_limit=min(192, self.model.limit),
                                         reviewed=set(json.loads(row["reviewed"])))
        if not self.client.collection_exists(name):
            self.client.create_collection(name, vectors_config=models.VectorParams(
                size=self.factory.dimension, distance=models.Distance.COSINE))
        config = self.client.get_collection(name).config.params.vectors
        if config.size != self.factory.dimension or config.distance != models.Distance.COSINE:
            raise ValueError("Incompatible vector collection")
        old, offset = {}, None
        while True:
            records, offset = self.client.scroll(name, limit=256, offset=offset, with_vectors=False)
            old.update({r.id: r.payload for r in records})
            if offset is None:
                break
        wanted = {point(d): d for d in docs}
        metadata = {p: {k: d[k] for k in ("digest", "publication", "revision", "version", "entity")}
                    for p,d in wanted.items()}
        changed = [p for p, d in wanted.items() if old.get(p, {}).get("digest") != d["digest"]]
        for start in range(0, len(changed), 16):
            if self.stop.is_set():
                return
            batch = changed[start:start+16]
            vectors = self.model.encode([wanted[p]["text"] for p in batch])
            self.client.upsert(name, [models.PointStruct(id=p, vector=v, payload=metadata[p])
                                      for p, v in zip(batch, vectors, strict=True)])
        for p in (old.keys() & wanted.keys()) - set(changed):
            if old[p] != metadata[p]:
                self.client.set_payload(name, metadata[p], points=[p])
        if stale := list(old.keys() - wanted.keys()):
            self.client.delete(name, points_selector=stale)
        if self.client.count(name).count != len(wanted):
            raise ValueError("Incomplete index")
        with self.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            if job(db)["epoch"] != row["epoch"]:
                return
            previous = {p:(rid,value) for rid,p,value in db.execute("SELECT rowid,point,doc FROM graph_keywords")}
            updated = {p: json.dumps(d) for p,d in wanted.items()}
            db.executemany("DELETE FROM graph_keywords WHERE rowid=?",
                           ((rid,) for p,(rid,value) in previous.items() if updated.get(p) != value))
            db.executemany("INSERT INTO graph_keywords VALUES(?,?,?)",
                           ((wanted[p]["text"], p, value) for p,value in updated.items()
                            if p not in previous or previous[p][1] != value))
            db.execute("""UPDATE graph_index SET ready=epoch,updated=unixepoch(),attempts=0,due=0,
                       error='',model=?,embedded=embedded+?,lag=CASE WHEN ready<>epoch THEN
                       unixepoch()-changed ELSE lag END""", (self.factory.version, len(changed)))
