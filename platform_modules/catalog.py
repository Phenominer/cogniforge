"""Public blueprint metadata, not organizational records."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def manifest():
    data=json.loads((ROOT/"capabilities.json").read_text(encoding="utf-8"))
    ids=[f["id"] for m in data for f in m["features"]]
    if len(data)!=16 or ids!=[f"{i:03d}" for i in range(1,129)]:
        raise ValueError("Blueprint must contain exactly 16 ordered modules and 128 features")
    return data
