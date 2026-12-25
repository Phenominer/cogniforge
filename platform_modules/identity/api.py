import uuid

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from . import store


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: SecretStr = Field(min_length=1,max_length=512)
    code: SecretStr = SecretStr("")


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = ""
    name: str = Field(default="",max_length=254)
    roles: list[str] = Field(default_factory=list)
    grants: dict[str,list[str]] = Field(default_factory=dict)
    active: bool = True


def private(data):
    return JSONResponse(data,headers={"Cache-Control":"no-store"})


def install(app,path,connect,identify,resource_actions,global_actions):
    def admin(request,db):
        key = identify(request)
        if not key or not store.administrator(db,key["key_id"]):
            raise HTTPException(403,"Organization administrator access required.")
        return key["key_id"]

    @app.post("/api/team/login")
    def login(body: Credentials):
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            token = store.login(db,body.email,body.password.get_secret_value(),body.code.get_secret_value())
        if not token:
            raise HTTPException(401,"Check your sign-in details or invitation. After five failed attempts wait a minute.")
        return private({"token":token})

    @app.post("/api/team/logout")
    def logout(request: Request):
        with connect(path) as db:
            db.execute("DELETE FROM team_sessions WHERE digest=?",
                       (store.digest(request.headers.get("Authorization","").removeprefix("Bearer ")),))
        return {"ok":True}

    def scope(db):
        return {"":[store.ADMIN,*global_actions],**{r["ref"]:list(resource_actions(r["kind"],r["agent"]))
                    for r in db.execute("SELECT ref,kind,agent FROM connections ORDER BY ref")}}

    @app.get("/api/team")
    def team(request: Request):
        with connect(path) as db:
            admin(request,db)
            members = []
            for row in db.execute("""SELECT id,email,owner,active,password_hash IS NOT NULL AS joined
                    FROM members JOIN app_keys ON id=key_id ORDER BY owner DESC,email"""):
                members.append(dict(**dict(row),roles=[r[0] for r in db.execute(
                    "SELECT role FROM assignments WHERE member=?",(row["id"],))]))
            roles = []
            for row in db.execute("SELECT * FROM team_roles ORDER BY name"):
                grants = {}
                for resource,action in db.execute("SELECT resource,action FROM team_grants WHERE role=?",(row["id"],)):
                    grants.setdefault(resource,[]).append(action)
                roles.append(dict(**dict(row),grants=grants))
            events = [dict(r) for r in db.execute("""SELECT t.at,m.email AS actor,t.event,
                    coalesce(u.email,r.name,t.target) AS target FROM team_events t
                    LEFT JOIN members m ON t.actor=m.id LEFT JOIN members u ON t.target=u.id
                    LEFT JOIN team_roles r ON t.target=r.id ORDER BY t.rowid DESC LIMIT 50""")]
            return private(dict(members=members,roles=roles,scope=scope(db),events=events))

    @app.post("/api/team/{operation}")
    def change(operation: str,body: Change,request: Request):
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor = admin(request,db)
            target = body.id
            code = None
            if operation=="role":
                name = body.name.strip()
                if not name or db.execute("SELECT 1 FROM team_roles WHERE name=? AND id<>?",(name,target)).fetchone():
                    raise HTTPException(400,"Choose a unique role name.")
                options = scope(db)
                grants = {(ref,action) for ref,actions in body.grants.items() for action in actions}
                if any(action not in options.get(ref,[]) for ref,action in grants):
                    raise HTTPException(400,"Unknown resource or permission.")
                if target:
                    if not db.execute("UPDATE team_roles SET name=? WHERE id=?",(name,target)).rowcount:
                        raise HTTPException(404,"Unknown role.")
                else:
                    target = uuid.uuid4().hex
                    db.execute("INSERT INTO team_roles VALUES(?,?)",(target,name))
                db.execute("DELETE FROM team_grants WHERE role=?",(target,))
                db.executemany("INSERT INTO team_grants VALUES(?,?,?)",[(target,r,a) for r,a in grants])
            elif operation in ("invite","update","reissue"):
                if operation=="invite":
                    try:
                        target,code = store.invite(db,body.name)
                    except ValueError as exc:
                        raise HTTPException(400,str(exc)) from None
                member = db.execute("SELECT * FROM members WHERE id=? AND owner=0",(target,)).fetchone()
                if not member:
                    raise HTTPException(400,"Choose a non-owner member.")
                if operation=="reissue":
                    if member["password_hash"]:
                        raise HTTPException(400,"Member already joined.")
                    code = store.issue_code(db,target)
                else:
                    if not set(body.roles) <= {r[0] for r in db.execute("SELECT id FROM team_roles")}:
                        raise HTTPException(400,"Unknown role.")
                    db.execute("DELETE FROM assignments WHERE member=?",(target,))
                    db.executemany("INSERT INTO assignments VALUES(?,?)",[(target,r) for r in set(body.roles)])
                    db.execute("UPDATE app_keys SET active=? WHERE key_id=?",(body.active,target))
                    if not body.active:
                        db.execute("DELETE FROM team_sessions WHERE member=?",(target,))
            else:
                raise HTTPException(404)
            store.audit(db,actor,operation,target)
        return private({"code":code,"id":target})
