import json, os, numpy as np, pandas as pd
BARS = os.environ.get("ALLOC_BARS", os.path.join(os.path.dirname(__file__), "..", "..", "out", "alloc", "bars"))
def load(sym, field="a"):
    f = os.path.join(BARS, sym.replace("=", "_").replace("^", "_") + ".json")
    d = json.load(open(f))
    assert d["answered"] == sym, (sym, d["answered"])
    s = pd.Series({q["d"]: q[field] for q in d["quotes"]}, dtype=float)
    s.index = pd.to_datetime(s.index)
    return s.dropna().sort_index()
