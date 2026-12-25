"""Provider inventory, including read compatibility with earlier field-based snapshots."""
import json
import time

LIMITS = ("context_window", "max_completion_tokens", "max_output_tokens")


def attributes(model):
    info = {k:model[k] for k in LIMITS if type(model.get(k)) is int and 0 < model[k] < 10**10}
    if type(model.get("active")) is bool:
        info["active"] = model["active"]
    if isinstance(model.get("owned_by"),str):
        info["owned_by"] = model["owned_by"][:128]
    return info


def rows(data):
    result = []
    for model in data["data"]:
        info = attributes(model)
        result.append(["Models",model["id"],json.dumps(info) if info else "model"])
    return result


def inventory(state):
    if "models" in state:
        return state["models"]
    return [{"id":field["name"]} for field in state.get("fields",{}).values()]


def snapshot(entries, old):
    catalog = {}
    for _, name, description in entries:
        if not isinstance(name,str) or not name.strip() or len(name)>512 or name in catalog:
            raise ValueError("Invalid model identifier")
        info = {} if description=="model" else json.loads(description)
        if not isinstance(info,dict) or len(catalog)>=2000:
            raise ValueError("Invalid model data")
        catalog[name] = dict(id=name, **attributes(info))
    previous = {model["id"]:model for model in inventory(old)}
    return dict(models=list(catalog.values()),seen=int(time.time()),
                revision=old.get("revision",0)+int(not old or previous!=catalog),
                removed=sorted(previous.keys()-catalog.keys()),
                added=sorted(catalog.keys()-previous.keys()) if old else [])


def summary(db, row, state, credential):
    result = {key:state[key] for key in ("revision","seen","added","removed") if key in state}
    result["models"] = inventory(state)
    result["activeModel"] = None
    result["inferenceTest"] = None
    profile = db.execute("SELECT model,version FROM model_profiles WHERE ref=?",(row["ref"],)).fetchone()
    if profile:
        result["activeModel"] = profile["model"]
        if credential:
            test = db.execute("""SELECT result FROM inference_checks WHERE ref=? AND profile=?
                AND credential=? AND revision=?""",(row["ref"],profile["version"],credential["version"],
                                                      state.get("revision",0))).fetchone()
            if test:
                result["inferenceTest"] = json.loads(test[0])
    return result
