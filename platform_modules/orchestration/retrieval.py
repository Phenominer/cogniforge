"""Hybrid ranking and extractive answers over the current single-source snapshot."""
import json
import re
from collections import defaultdict, deque

import knowledge
from .graph_index import scope

STOP = set("a an are and by can do does for from how i in is it of on or show the to what where which who with connected related relationship between me find column field table".split())


def terms(text):
    return set(re.findall(r"[^\W_]+", text.casefold())) - STOP


def path(edges, start, end):
    queue = deque([(start, [])])
    seen = {start}
    while queue:
        node, route = queue.popleft()
        if node == end:
            return route
        if len(route) < 4:
            for neighbor, point in edges[node]:
                if neighbor not in seen:
                    seen.add(neighbor)
                    queue.append((neighbor, route + [point]))
    return []


def schema_overview(db, row, question):
    query = " ".join(re.findall(r"[a-z0-9_]+", question.lower()))
    if not re.fullmatch(
        r"(?:(?:what is|what are|show|show me|list|describe|give me|how many) )?"
        r"(?:(?:the|my|our|this|all|available|current|of) )*"
        r"(?:(?:database|db) )?(?:schemas?|tables|database structure|db structure|database overview|db overview)"
        r"(?: (?:of|in|for|does) (?:the |this |my |our )?(?:db|database)(?: have)?)?", query
    ):
        return None
    source = db.execute("SELECT state FROM connections WHERE org=? AND ref=?",
                        (row["org"], row["ref"])).fetchone()
    fields = json.loads(source[0])["fields"]
    tables = defaultdict(set)
    links = 0
    for (raw,) in db.execute("SELECT doc FROM graph_keywords"):
        doc = json.loads(raw)
        links += doc["kind"] == "link"
        for ref in doc["fields"]:
            key = ref["key"]
            tables[fields[key]["group"]].add(key)
    if not tables:
        return []
    schemas = sorted({t.rpartition(".")[0] or "(unqualified)" for t in tables})
    text = (f"Published catalog for {row['ref']} covers {len(tables)} tables and "
            f"{sum(map(len, tables.values()))} fields across {len(schemas)} schema(s) "
            f"({', '.join(schemas)}). Indexed relationships: {links}.")
    return [dict(id="overview", kind="schema overview", source=row["ref"],
                 publication=doc["publication"], revision=doc["revision"], version=doc["version"],
                 content=text + "\n" + "\n".join(f"{t} · {len(tables[t])} fields" for t in sorted(tables)),
                 fields=[], targets=[], entity="")]


def retrieve(db, worker, row, question, mode="hybrid"):
    words = terms(question)
    if not words:
        return [], False
    docs = {p: json.loads(d) for p, d in db.execute("SELECT point,doc FROM graph_keywords")}
    if not docs:
        return [], False
    scores = defaultdict(float)
    if mode != "vector":
        expression = " OR ".join(f'"{w}"' for w in sorted(words)[:48])
        matches = db.execute("""SELECT point FROM graph_keywords WHERE graph_keywords MATCH ?
                                ORDER BY rank LIMIT 60""", (expression,))
        for rank, (p,) in enumerate(matches):
            scores[p] += 1 / (20 + rank)
            if question.casefold() in docs[p]["text"].casefold():
                scores[p] += .1
    if mode != "keyword":
        vector = worker.model.encode([question], query=True)[0]
        hits = worker.client.query_points(scope(row, worker.model.version), query=vector, limit=40,
                                          with_payload=True, score_threshold=.55).points
        for rank, hit in enumerate(hits):
            if hit.id in docs and hit.payload["digest"] == docs[hit.id]["digest"]:
                scores[hit.id] += 1 / (20 + rank)
    summaries, edges = {}, defaultdict(list)
    for p, d in docs.items():
        if d["kind"] == "entity":
            summaries[d["entity"]] = p
        for target in d["targets"]:
            edges[d["entity"]].append((target, p))
            edges[target].append((d["entity"], p))
    named = [e for e, p in summaries.items()
             if terms(docs[p]["text"].split(" — ")[0].split(".")[-1]) & words]
    named.sort(key=lambda e: -scores.get(summaries[e], 0))
    relational = bool(re.search(r"connect|relat|link|join|between|belong|through", question, re.I))
    route = path(edges, *named[:2]) if relational and len(named) == 2 else []
    ranked = sorted(scores, key=scores.get, reverse=True)
    entities = list(dict.fromkeys((named[:2] if relational else []) +
                                  [docs[p]["entity"] for p in route + ranked]))[:5]
    candidates = list(route)
    bridge_terms = defaultdict(set)
    for p in route:
        edge = docs[p]
        bridge_terms[edge["entity"]].update(terms(edge["text"]))
    for entity in entities:
        candidates.append(summaries[entity])
        matches = [p for p in ranked if docs[p]["entity"] == entity and docs[p]["kind"] != "entity"
                   and (not relational or docs[p]["kind"] == "fields")]
        if entity in bridge_terms:
            matches = sorted((p for p,d in docs.items() if d["entity"] == entity and d["kind"] == "fields"),
                             key=lambda p: -len(terms(docs[p]["text"]) & bridge_terms[entity]))
        candidates.extend(matches[:2])
    evidence = []
    for p in dict.fromkeys(candidates):
        d = docs[p]
        excerpt = d["text"]
        refs = d["fields"]
        if refs and len(excerpt.splitlines()) == len(refs)+1:
            title, *lines = excerpt.splitlines()
            relevant = words | bridge_terms[d["entity"]]
            best = sorted(range(len(lines)), key=lambda i: (
                question.casefold() not in lines[i].casefold(), -len(terms(lines[i]) & relevant)))[:6]
            excerpt = "\n".join([title] + [lines[i] for i in best])
            refs = [refs[i] for i in best]
        evidence.append(dict(id=p, content=excerpt, entity=d["entity"], kind=d["kind"],
                             fields=refs, targets=d["targets"], publication=d["publication"],
                             source=d["source"], revision=d["revision"], version=d["version"]))
    selected = knowledge.budget(len(question), 512, evidence, len)["selected"]
    strong = bool(selected and any(words & terms(d["content"]) for d in selected))
    if relational:
        strong = bool(route and set(route) <= {d["id"] for d in selected})
    elif len(named) > 1:
        strong = False
    return selected, strong


def local_answer(evidence, question):
    links = [d for d in evidence if d["kind"] == "link"]
    if links and evidence[0]["kind"] == "link":
        return [dict(text=d["content"], citation=d["id"]) for d in links[:4]]
    lines = []
    for d in evidence:
        for line in d["content"].splitlines():
            if " — " in line and terms(line) & terms(question):
                lines.append(dict(text=line, citation=d["id"]))
    return lines[:3]
