"""Organization-scoped discovery for the single-organization gateway."""
import json
import re
import time
import unicodedata

LABELS = ("Public", "Internal", "Confidential", "Restricted")
def normalized(value):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value).strip()).casefold()


def suggest(name):
    if re.search("password|secret|token|ssn|credit.?card|api.?key", name):
        return "Restricted"
    if re.search("email|phone|address|salary|birth", name):
        return "Confidential"
    return "Internal"


def compare(rows, old):
    if len(rows) > 2000:
        raise ValueError("Invalid size")
    previous = old.get("fields", {})
    fields = {}
    changes = []
    for group, name, dtype in rows:
        if not all(isinstance(s, str) and s.strip() and len(s) <= 512 for s in (group, name, dtype)):
            raise ValueError("Invalid metadata")
        key = json.dumps([normalized(group), normalized(name)])
        if key in fields:
            raise ValueError("Ambiguous normalized names")
        before = previous.get(key)
        field = dict(group=group, name=name, type=dtype, suggested=suggest(normalized(name)),
                     label=None, meaning="")
        if before:
            field["meaning"] = before["meaning"]
            if all(before[k] == field[k] for k in ("group", "name", "type", "suggested")):
                field["label"] = before["label"]
            else:
                changes.append(f"Changed {group}.{name} ({before['type']} → {dtype})")
        fields[key] = field
    for key in previous.keys() - fields.keys():
        changes.append("Removed " + ".".join(json.loads(key)))
    breaking = bool(changes)
    for key in fields.keys() - previous.keys():
        changes.append("Added " + ".".join(json.loads(key)))
    return dict(fields=fields, revision=old.get("revision", 0) + int(bool(changes) or not old),
                seen=int(time.time()), breaking=breaking or old.get("breaking", False),
                drift=old.get("drift", []) + (changes if old else []))


