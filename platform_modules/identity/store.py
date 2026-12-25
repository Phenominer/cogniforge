import hashlib
import secrets
import time
import uuid

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import HTTPException

hasher = PasswordHasher()
SESSION_SECONDS = 8 * 3600
INVITE_SECONDS = 24 * 3600


def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS members(
      id TEXT PRIMARY KEY REFERENCES app_keys, email TEXT UNIQUE NOT NULL,
      owner INTEGER NOT NULL DEFAULT 0, password_hash TEXT, invitation TEXT UNIQUE,
      deadline INTEGER, failures INTEGER DEFAULT 0, retry_at INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS team_roles(
      id TEXT PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE NOT NULL);
    CREATE TABLE IF NOT EXISTS assignments(
      member TEXT REFERENCES members, role TEXT REFERENCES team_roles,
      PRIMARY KEY(member,role));
    CREATE TABLE IF NOT EXISTS team_grants(
      role TEXT REFERENCES team_roles, resource TEXT NOT NULL, action TEXT NOT NULL,
      PRIMARY KEY(role,resource,action));
    CREATE TABLE IF NOT EXISTS team_sessions(
      digest TEXT PRIMARY KEY, member TEXT REFERENCES members, expires INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS team_events(at INTEGER, actor TEXT, event TEXT, target TEXT);
    """)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def audit(db, actor, event, target):
    db.execute("INSERT INTO team_events VALUES(?,?,?,?)",(int(time.time()),actor,event,target))


def invite(db, email, *, owner=False):
    email = email.strip().casefold()
    if not db.execute("SELECT 1 FROM organization").fetchone():
        raise ValueError("Register an organization first.")
    if len(email)>254 or email.count("@")!=1 or not all(email.split("@")) or any(c.isspace() for c in email):
        raise ValueError("Enter a valid email address.")
    if owner and db.execute("SELECT 1 FROM members WHERE owner AND password_hash IS NOT NULL").fetchone():
        raise ValueError("The owner is already registered.")
    if db.execute("SELECT 1 FROM members WHERE email=?", (email,)).fetchone():
        raise ValueError("Email already registered.")
    uid = uuid.uuid4().hex
    # An opaque principal ID preserves existing grant and audit foreign keys.
    db.execute("INSERT INTO app_keys VALUES(?,?,?,0,1)", (uid,email,"member:"+uid))
    db.execute("INSERT INTO members(id,email,owner) VALUES(?,?,?)",(uid,email,owner))
    return uid, issue_code(db,uid)


def issue_code(db, uid):
    code = secrets.token_urlsafe(32)
    db.execute("UPDATE members SET invitation=?,deadline=? WHERE id=?",
               (digest(code),int(time.time())+INVITE_SECONDS,uid))
    return code


def bootstrap(db,email):
    db.execute("BEGIN IMMEDIATE")
    row = db.execute("SELECT * FROM members WHERE owner").fetchone()
    if row:
        if row["password_hash"] or row["email"]!=email.strip().casefold():
            raise ValueError("An owner already exists. Only pending invitations can be reissued to the same email.")
        return issue_code(db,row["id"])
    return invite(db,email,owner=True)[1]


def login(db,email,password,code):
    now = int(time.time())
    row = db.execute("""SELECT m.* FROM members m JOIN app_keys k ON m.id=k.key_id
                     WHERE email=? AND k.active=1""",(email.strip().casefold(),)).fetchone()
    if not row or now < row["retry_at"]:
        return None
    uid = row["id"]
    if not row["password_hash"]:
        if not code or row["deadline"] <= now or not secrets.compare_digest(row["invitation"], digest(code)):
            return None
        if len(password)<15:
            raise HTTPException(400,"Choose a password of at least 15 characters.")
        db.execute("UPDATE members SET password_hash=?,invitation=NULL,deadline=NULL WHERE id=?",
                   (hasher.hash(password),uid))
        audit(db,uid,"Activated account",uid)
    else:
        if code:
            return None
        try:
            hasher.verify(row["password_hash"], password)
        except VerificationError:
            failed = row["failures"] + 1
            db.execute("UPDATE members SET failures=?,retry_at=? WHERE id=?",
                       (failed%5,now+60 if failed>=5 else 0,uid))
            return None
    db.execute("UPDATE members SET failures=0,retry_at=0 WHERE id=?", (uid,))
    db.execute("DELETE FROM team_sessions WHERE expires<=?", (now,))
    token = "session-" + secrets.token_urlsafe(32)
    db.execute("INSERT INTO team_sessions VALUES(?,?,?)",(digest(token),uid,now+SESSION_SECONDS))
    return token


def session(db, token):
    return db.execute("""SELECT k.key_id,k.active,k.model_allowed FROM team_sessions s
        JOIN app_keys k ON s.member=k.key_id WHERE s.digest=? AND s.expires>? AND k.active=1""",
        (digest(token),int(time.time()))).fetchone()


ADMIN = "organization-admin"


def administrator(db,user):
    return bool(db.execute("""SELECT 1 FROM members m JOIN app_keys k ON m.id=k.key_id
        WHERE m.id=? AND k.active=1 AND (m.owner=1 OR EXISTS(
          SELECT 1 FROM assignments a JOIN team_grants g ON g.role=a.role
          WHERE a.member=m.id AND g.resource='' AND g.action=?))""",(user,ADMIN)).fetchone())


def grants(db, user, resource, actions):
    member = db.execute("""SELECT m.owner FROM app_keys k LEFT JOIN members m ON m.id=k.key_id
        WHERE k.key_id=? AND k.active=1""",(user,)).fetchone()
    if not member:
        return set()
    if member["owner"] or (member["owner"] is not None and administrator(db,user)):
        return set(actions)
    return {r[0] for r in db.execute("""SELECT g.action FROM team_grants g
        JOIN assignments a ON a.role=g.role WHERE a.member=? AND g.resource=?""",
        (user,resource))} & set(actions)
