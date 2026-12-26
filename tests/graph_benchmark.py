"""Reproducible offline pilot. Keep the final twenty cases separate until review."""
import argparse
import json
import platform
import time
from math import ceil

import gateway
from platform_modules.orchestration.graph_index import job
from platform_modules.orchestration.retrieval import retrieve
from tests.test_graph_search import GraphSearch


# table, field, business definition, development paraphrase, reserved paraphrase
SCHEMA = [
    ("users","display_name","Member profile name","member profile","person display name"),
    ("organizations","legal_name","Registered company name","registered company","enterprise title"),
    ("invoices","balance_due","Unpaid customer balance","unpaid balance","outstanding amount"),
    ("payments","settled_at","Settlement timestamp","settlement timestamp","payment cleared date"),
    ("products","sku","Stock keeping unit","stock keeping unit","merchandise code"),
    ("shipments","tracking_number","Parcel carrier reference","parcel reference","delivery tracker"),
    ("employees","department","Staff business unit","staff unit","worker division"),
    ("tickets","priority","Support request urgency","support urgency","issue severity"),
    ("projects","deadline","Planned completion date","completion date","project due date"),
    ("contracts","renewal_date","Agreement extension date","agreement extension","contract anniversary"),
    ("warehouses","region","Distribution center territory","distribution territory","storage area"),
    ("campaigns","audience","Marketing target segment","marketing segment","intended recipients"),
]
ROUTES = [
    ("users", "organizations", "memberships", "user_id", "organization_id"),
    ("invoices", "products", "items", "invoice_id", "product_id"),
    ("employees", "projects", "assignments", "employee_id", "project_id"),
    ("shipments", "warehouses", "dispatches", "shipment_id", "warehouse_id"),
]


def cases(final):
    if not final:
        for table, field, meaning, synonym, _ in SCHEMA:
            for question in (field, synonym, f"What is {table}.{field}?"):
                yield question, [table], [field], []
        for a,b,bridge,left,right in ROUTES:
            yield f"How are {a} connected to {b}?", [a,b,bridge], [left,right], [a,b]
    else:
        for table, field, _, _, synonym in SCHEMA:
            yield synonym, [table], [field], []
        for a,b,bridge,left,right in ROUTES:
            yield f"Show the relationship between {b} and {a}", [a,b,bridge], [left,right], [a,b]
        for q in ("weather forecast","satellite imagery","How are users connected to tickets?",
                  "How are projects related to contracts?"):
            yield q, [], [], []


def prepare(fixture):
    fixture.fields = {}
    def add(table, name, meaning=""):
        fixture.fields[table+"."+name] = dict(group=table,name=name,meaning=meaning,label="Internal")
    for table, field, meaning, *_ in SCHEMA:
        add(table, "id")
        add(table, field, meaning)
    for _,_,bridge,left,right in ROUTES:
        add(bridge,left)
        add(bridge,right)
    fixture.save()
    fixture.publish()
    fixture.review()
    fixture.index()


def run(final=False):
    f = GraphSearch()
    try:
        f.setUp()
        prepare(f)
        with gateway.connect(f.db) as db:
            row = job(db)
            print(platform.processor(), row["model"], len(f.fields), "fields", row["embedded"], "vectors")
            docs = [json.loads(r[0]) for r in db.execute("SELECT doc FROM graph_keywords")]
            names = {d["entity"]:d["text"] for d in docs if d["kind"]=="entity"}
            for mode in ("keyword","vector","hybrid"):
                times, misses = [], []
                found = required = paths = links = fields = total = false = 0
                for i,(q,entities,columns,targets) in enumerate(cases(final)):
                    start = time.perf_counter()
                    evidence, strong = retrieve(db,f.worker,row,q,mode)
                    times.append((time.perf_counter()-start)*1000)
                    actual = {names[d["entity"]] for d in evidence}
                    reached = {names[t] for d in evidence for t in d["targets"]}
                    seen = {r["key"].split(".")[-1] for d in evidence for r in d["fields"]}
                    found += len(actual.intersection(entities))
                    required += len(entities)
                    fields += len(seen.intersection(columns))
                    total += len(columns)
                    if targets:
                        paths += 1
                        links += int(strong and set(targets) <= reached)
                    if not entities and strong:
                        false += 1
                    if set(entities)-actual or set(columns)-seen or set(targets)-reached or (not entities and strong):
                        misses.append(i+1)
                print(mode, len(times), "questions", found, "/", required, "entities",
                      fields, "/", total, "fields", links, "/", paths, "paths", false,
                      "false positives", round(sorted(times)[ceil(.95*len(times))-1],1), "ms p95", "misses", misses)
    finally:
        f.doCleanups()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--final",action="store_true")
    run(parser.parse_args().final)
