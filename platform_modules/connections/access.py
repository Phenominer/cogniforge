"""Local operator controls. Requires filesystem access to the gateway database."""
import argparse
import sqlite3
from contextlib import closing
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

from .registry import init
from .management import audit
from ..identity import store


def grant(db, key_id, ref, enabled, action="manage"):
    actor = db.execute("SELECT 1 FROM app_keys WHERE active AND key_id=?", (key_id,)).fetchone()
    org = db.execute("SELECT org_id FROM organization").fetchone()
    if not actor or not org:
        raise ValueError("Choose an active account in a registered organization.")
    if ref is None:
        if enabled:
            db.execute("INSERT OR IGNORE INTO connection_creators VALUES(?,?)", (key_id, org[0]))
        else:
            db.execute("DELETE FROM connection_creators WHERE actor=?", (key_id,))
        return
    if action not in ("manage","manage-ca","manage-host","curate","publish-knowledge"):
        raise ValueError("Unknown permission.")
    if not db.execute("""SELECT 1 FROM connections c JOIN permissions p ON p.ref=c.ref
            JOIN connection_credentials v ON v.ref=c.ref WHERE p.actor=? AND p.action='view'
            AND c.ref=? AND c.org=?""", (key_id, ref, org[0])).fetchone():
        raise ValueError("This account needs view access to a protected connection first.")
    if enabled:
        db.execute("INSERT OR IGNORE INTO permissions VALUES(?,?,?)", (ref, key_id,action))
    else:
        db.execute("DELETE FROM permissions WHERE ref=? AND actor=? AND action=?", (ref,key_id,action))
    audit(db,ref,"local operator",action + (" enabled" if enabled else " disabled") + " for " + key_id[:8])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db",default="data/gateway.sqlite")
    path = Path(parser.parse_args().db).resolve()
    window = tk.Tk()
    window.title("CogniForge · Connection Access")
    window.resizable(False,False)
    panel = ttk.Frame(window,padding=24)
    panel.grid()
    if not path.is_file():
        messagebox.showerror("Connection Access","Start the gateway and register an organization first.")
        return
    with closing(sqlite3.connect(path)) as db:
        init(db)
        store.init(db)
        keys = db.execute("SELECT key_id,label FROM app_keys WHERE active AND key_id NOT IN (SELECT id FROM members) ORDER BY label").fetchall()
        def add(widget):
            widget.grid(sticky="ew",pady=5)
            return widget
        add(ttk.Label(panel,text="Connection Access",font=("Segoe UI",16,"bold")))
        add(ttk.Label(panel,text=str(path)))
        if not db.execute("SELECT 1 FROM members WHERE owner AND password_hash IS NOT NULL").fetchone():
            from tkinter import simpledialog
            def owner_invite():
                email = simpledialog.askstring("Owner invitation","Owner email address",parent=window)
                if not email:
                    return
                try:
                    with db:
                        code = store.bootstrap(db,email)
                except ValueError as exc:
                    messagebox.showerror("Invitation failed",str(exc))
                    return
                prompt = tk.Toplevel(window)
                prompt.title("One-time owner code")
                ttk.Label(prompt,text="Use Join with invitation in CogniForge. Expires in 24 hours.",padding=12).pack()
                field = ttk.Entry(prompt,width=56)
                field.insert(0,code)
                field.configure(state="readonly")
                field.pack(padx=12,pady=12)
            add(ttk.Button(panel,text="Invite organization owner",command=owner_invite))
        if not keys:
            window.mainloop()
            return
        add(ttk.Label(panel,text="Account · key ID prefix"))
        account = add(ttk.Combobox(panel,state="readonly",width=55,
            values=[f"{label} · {key[:8]}" for key,label in keys]))
        add(ttk.Label(panel,text="Permission"))
        scope = add(ttk.Combobox(panel,state="readonly"))
        status = tk.StringVar()
        add(ttk.Label(panel,textvariable=status))
        refs = []
        def selected():
            return keys[account.current()][0], *refs[scope.current()]
        def refresh(event=None):
            key,ref,action = selected()
            enabled = db.execute("SELECT 1 FROM connection_creators WHERE actor=?", (key,)).fetchone() if ref is None else db.execute(
                "SELECT 1 FROM permissions WHERE actor=? AND ref=? AND action=?",(key,ref,action)).fetchone()
            status.set("Currently allowed" if enabled else "Currently blocked")
        def populate(event=None):
            refs[:] = [(None,"create")]
            options = ["Create new connections"]
            for ref,kind in db.execute("""SELECT ref,kind FROM permissions JOIN connections USING(ref)
                JOIN connection_credentials USING(ref) WHERE actor=? AND action='view' ORDER BY ref""",
                (keys[account.current()][0],)):
                refs.append((ref,"manage"))
                options.append("Edit credentials · " + ref)
                if kind in ("PostgreSQL","MySQL"):
                    refs.append((ref,"manage-host"))
                    options.append("Change host and port · " + ref)
                if kind == "PostgreSQL":
                    refs.append((ref,"manage-ca"))
                    options.append("Manage CA certificates · " + ref)
                if kind != "AI":
                    refs.extend([(ref,"curate"),(ref,"publish-knowledge")])
                    options.extend(["Build and edit entity drafts · " + ref,"Approve and publish entities · " + ref])
            scope["values"] = options
            scope.current(0)
            refresh()
        def apply(enabled):
            key,ref,action = selected()
            verb = "Allow" if enabled else "Revoke"
            if messagebox.askyesno("Confirm permission",f"{verb} for {account.get()}?\n{scope.get()}"):
                try:
                    with db:
                        grant(db,key,ref,enabled,action)
                    refresh()
                except (ValueError,sqlite3.Error) as exc:
                    messagebox.showerror("Update failed",str(exc))
        account.bind("<<ComboboxSelected>>",populate)
        scope.bind("<<ComboboxSelected>>",refresh)
        account.current(0)
        populate()
        add(ttk.Button(panel,text="Allow",command=lambda: apply(True)))
        add(ttk.Button(panel,text="Revoke",command=lambda: apply(False)))
        window.mainloop()


if __name__ == "__main__":
    main()
